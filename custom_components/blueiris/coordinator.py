"""Blue Iris data update coordinator."""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components import mqtt
from homeassistant.components.mqtt import ReceiveMessage
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api.blue_iris_api import BlueIrisApi, BlueIrisConfig, optional_bool, uptime_seconds
from .errors import BlueIrisAuthError, BlueIrisError
from .helpers import issues
from .helpers.const import (
    AI_CATEGORIES,
    BI_ATTR_IS_ONLINE,
    BI_ATTR_NEW_VERSION,
    DEFAULT_QOS,
    DOMAIN,
    MQTT_SYSTEM,
    SCAN_INTERVAL,
    SENSOR_CONNECTIVITY_NAME,
    SENSOR_MOTION_NAME,
)
from .helpers.mqtt import camera_of_topic, sensor_change, subscription_topic
from .models.camera_data import CameraData
from .models.ids import CameraId
from .motion import CameraLastMotionEvent, match_categories, motion_event, parse_memo_labels

_LOGGER = logging.getLogger(__name__)

# The login data (installed and newest Blue Iris versions) is read again this often.
LOGIN_REFRESH_INTERVAL = timedelta(hours=6)
# Camera lists rarely change; refresh less frequently than status.
CAMLIST_REFRESH_INTERVAL = timedelta(minutes=10)
# What the log calls these two.
LOGIN_DATA = "login data"
CAMERA_LIST = "camera list"
# Coalesce bursts of MQTT messages into a single HA state update.
MQTT_DEBOUNCE_SECONDS = 0.3
# Blue Iris is read again this long after the last of a run of changes, so that it shows them.
SETTLE_SECONDS = 0.75


@dataclass(slots=True)
class MqttEventState:
    """What Blue Iris's MQTT messages last said for one sensor of a camera."""

    value: bool
    memo: str | None = None
    labels: list[str] | None = None
    matched_labels: list[str] | None = None
    last_detection: str | None = None


def _camera_key(camera_id: CameraId) -> str:
    """The key of what is kept for a camera: a topic may write its ID in other letters than the camera list."""
    return camera_id.lower()


def _state_key(camera_id: CameraId, sensor: str) -> tuple[str, str]:
    """The key of a sensor's MQTT state."""
    return _camera_key(camera_id), sensor


@dataclass(slots=True)
class BlueIrisData:
    """What the last reads of Blue Iris gave; what MQTT brings in between is the coordinator's own."""

    status: dict[str, Any]
    data: dict[str, Any]
    system_name: str | None
    cameras: dict[CameraId, CameraData]

    @property
    def server_version(self) -> str | None:
        """The installed Blue Iris version."""
        return self.data.get("version")

    @property
    def new_version(self) -> str | None:
        """The newer version Blue Iris offers, if any."""
        return self.data.get(BI_ATTR_NEW_VERSION)


class BlueIrisDataUpdateCoordinator(DataUpdateCoordinator[BlueIrisData]):
    """Coordinator that is the single source of truth for this integration."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self._config = BlueIrisConfig.from_entry(entry.data, entry.options)
        self.api = BlueIrisApi(hass, self._config, on_new_session=self.async_update_listeners)
        # Commands go one at a time.
        self._write_lock = asyncio.Lock()
        # One snapshot at a time for each camera: a slower, older picture never takes the place of a newer one.
        self.snapshot_locks: defaultdict[CameraId, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.server_device_id: str  # set before any entity is made

        # What MQTT said, by camera and sensor, and each camera's latest motion event.
        self.mqtt_states: dict[tuple[str, str], MqttEventState] = {}
        self._last_motion_events: dict[str, CameraLastMotionEvent] = {}
        self._mqtt_unsub: Callable[[], None] | None = None
        self._mqtt_sub_topic: str | None = None

        self.consecutive_failures: int = 0
        self.auth_failures: int = 0
        # What failed the last update; None when it worked.
        self.failure: Exception | None = None
        self.last_success_time: datetime | None = None

        # An MQTT message has arrived since the last failed poll: MQTT still brings Blue Iris's events.
        self._heard_since_failure = False
        # Set at unload: nothing is subscribed or reported after.
        self._closed = False
        self._last_login_refresh = dt_util.utcnow()
        # What didn't come when it was last to be read again: the log has said so.
        self._not_reread: set[str] = set()
        # Blue Iris's uptime at the last status read: a lower one means it restarted.
        self._last_uptime: int | None = None

        # Ensure we refresh camlist on the very first update.
        self._last_camlist_refresh = dt_util.utcnow() - CAMLIST_REFRESH_INTERVAL - timedelta(seconds=1)

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}:{entry.entry_id}",
            update_interval=SCAN_INTERVAL,
        )

        self._mqtt_debouncer = Debouncer(
            hass, _LOGGER, cooldown=MQTT_DEBOUNCE_SECONDS, immediate=False, function=self._async_push_mqtt_update
        )
        self._refresh_debouncer = Debouncer(
            hass, _LOGGER, cooldown=SETTLE_SECONDS, immediate=False, function=self.async_request_refresh
        )

    @callback
    def async_publish(self, **changes: Any) -> None:
        """Show what was learnt outside a poll: the answer to a command, or the status before slower reads.

        Home Assistant's `async_set_updated_data` is for data just polled: it starts the wait for the next poll again and
        marks the server as reached, which none of these shows.
        """
        if self.data is not None:
            self.data = replace(self.data, **changes)
            self.async_update_listeners()

    @property
    def mqtt_entities_available(self) -> bool:
        """Whether the entities fed by MQTT are available: the last poll worked, or a message has arrived since it failed.

        Motion then still gets through while Blue Iris's web server doesn't answer.
        """
        return self.last_update_success or self._heard_since_failure

    def camera(self, camera_id: CameraId) -> CameraData | None:
        """The camera as Blue Iris listed it last, or None when it doesn't list it."""
        return self.data.cameras.get(camera_id) if self.data is not None else None

    def camera_name(self, camera_id: CameraId) -> str:
        """The camera's name in Blue Iris; its ID when it isn't listed."""
        camera = self.camera(camera_id)
        return camera.name if camera is not None else camera_id

    def mqtt_state(self, camera_id: CameraId, sensor: str) -> MqttEventState | None:
        """What MQTT, or the camera list for Connectivity, last said for a camera's sensor; None when nothing yet."""
        return self.mqtt_states.get(_state_key(camera_id, sensor))

    def get_last_motion_event(self, camera_id: CameraId) -> CameraLastMotionEvent | None:
        """The camera's latest motion event, if any."""
        return self._last_motion_events.get(_camera_key(camera_id))

    @property
    def is_admin(self) -> bool:
        """Whether Blue Iris lets this user control it, by the latest login data."""
        return self.data is not None and self.data.data.get("admin") is True

    def update_entry(self, entry: ConfigEntry) -> None:
        """Update config when options change."""
        self.entry = entry
        self._config = BlueIrisConfig.from_entry(entry.data, entry.options)
        self.api.update_config(self._config)

    async def async_write_and_refresh[*Ts](self, command: Callable[[*Ts], Awaitable[object]], *args: *Ts) -> None:
        """Send a command, one at a time; then show what Blue Iris last said, and read it again shortly after.

        Also when the command failed or was not confirmed: part of it may have been carried out.
        """
        async with self._write_lock:
            try:
                await command(*args)
            finally:
                self.async_publish(status=dict(self.api.status))
                self.async_schedule_refresh()

    @callback
    def async_schedule_refresh(self) -> None:
        """Read Blue Iris again shortly after the last of a run of changes."""
        self._refresh_debouncer.async_cancel()
        self._refresh_debouncer.async_schedule_call()

    async def async_shutdown(self) -> None:
        """Unsubscribe MQTT and close API resources during integration unload; nothing is polled or scheduled after."""
        self._closed = True
        await super().async_shutdown()
        self._mqtt_debouncer.async_shutdown()
        self._refresh_debouncer.async_shutdown()
        self._unsubscribe_mqtt()
        await self.api.async_close()

    @callback
    def _unsubscribe_mqtt(self) -> None:
        if self._mqtt_unsub is not None:
            self._mqtt_unsub()
        self._mqtt_unsub = self._mqtt_sub_topic = None

    async def _ensure_mqtt_subscription(self) -> None:
        """Create the MQTT subscription when MQTT support is available and configured (not after an unload)."""
        if self._closed:
            return
        if "mqtt" not in self.hass.config.components:
            if any(selected is None or selected for selected in self._config.allowed_sensors.values()):
                issues.show(self.hass, self.entry, issues.MQTT_MISSING)
            else:
                issues.clear(self.hass, self.entry, issues.MQTT_MISSING)
            return
        issues.clear(self.hass, self.entry, issues.MQTT_MISSING)

        topic = subscription_topic(self.api.system_name) if self.api.system_name else None
        if topic is None or topic == self._mqtt_sub_topic:
            return
        self._unsubscribe_mqtt()
        try:
            self._mqtt_unsub = await mqtt.async_subscribe(self.hass, topic, self.process_mqtt_message, DEFAULT_QOS)
        except HomeAssistantError as err:
            _LOGGER.log(
                logging.DEBUG if issues.is_shown(self.hass, self.entry, issues.MQTT_FAILED) else logging.WARNING,
                "Blue Iris MQTT subscription failed (%s); motion, audio, connectivity, DIO and external sensors "
                "will not update until it succeeds. Retrying at each poll.",
                type(err).__name__,
            )
            issues.show(self.hass, self.entry, issues.MQTT_FAILED)
            return
        self._mqtt_sub_topic = topic
        _LOGGER.debug("Subscribed to MQTT topic %s", topic)
        issues.clear(self.hass, self.entry, issues.MQTT_FAILED)

    @callback
    def process_mqtt_message(self, message: ReceiveMessage) -> None:
        """Take in a message Blue Iris sent for a camera, or for itself (the "System" topic)."""
        try:
            payload = json.loads(message.payload)
        except (ValueError, RecursionError) as err:
            _LOGGER.debug("Ignoring an MQTT message on %s that is no JSON: %s", message.topic, type(err).__name__)
            return
        if not isinstance(payload, dict):
            _LOGGER.debug("Ignoring an MQTT message on %s that is none of Blue Iris's", message.topic)
            return
        camera_id = camera_of_topic(message.topic)
        is_system = camera_id.strip().lower() == MQTT_SYSTEM.lower()
        # Blue Iris has changed its profile or schedule. Such a message may hold nothing else.
        changed = is_system and ("profile" in payload or "schedule" in payload)
        if changed and "type" not in payload and "trigger" not in payload:
            self.async_schedule_refresh()
            return

        change = sensor_change(payload)
        said = payload.get("type"), payload.get("trigger")
        if change is None:
            _LOGGER.debug("Ignoring a message on %s that changes no sensor: type=%r trigger=%r", message.topic, *said)
            return
        sensors, on = change
        _LOGGER.debug("BI MQTT: topic=%s type=%r trigger=%r sensors=%s", message.topic, *said, sensors)
        for sensor in sensors:
            self._set(camera_id, sensor, on)
        if changed:
            self.async_schedule_refresh()
        if SENSOR_MOTION_NAME in sensors:
            self._take_in_motion(camera_id, on, str(payload.get("memo") or "").strip())
            if on:
                self._async_push_mqtt_update()  # at once, so each detection is an event of its own
                return
        self._mqtt_debouncer.async_schedule_call()

    def _set(self, camera_id: CameraId, sensor: str, on: bool) -> None:
        """Turn a sensor on or off; the rest of what is known stays."""
        state = self.mqtt_states.setdefault(_state_key(camera_id, sensor), MqttEventState(value=on))
        state.value = on

    def _take_in_motion(self, camera_id: CameraId, on: bool, memo: str) -> None:
        """Set the Person, Vehicle and Animal sensors, and record the motion event. The end of motion keeps the memos."""
        for category in AI_CATEGORIES:
            # Also when motion goes on: the memo may name another category than the message before.
            self._set(camera_id, category, False)
        if not on:
            return
        labels = sorted(parse_memo_labels(memo))
        matched = match_categories(set(labels), self._config.ai_labels)
        event = motion_event(memo, labels, matched, dt_util.utcnow().isoformat())
        _LOGGER.debug("BI MQTT: motion on %s: memo=%r labels=%s matched=%s", camera_id, memo, labels, matched)
        for sensor, its_labels in {SENSOR_MOTION_NAME: event.matched_labels or [], **matched}.items():
            self.mqtt_states[_state_key(camera_id, sensor)] = MqttEventState(
                value=True, memo=memo, labels=labels, matched_labels=its_labels, last_detection=event.last_detection
            )
        self._last_motion_events[_camera_key(camera_id)] = event

    @callback
    def _async_push_mqtt_update(self) -> None:
        """Show what MQTT said, without polling."""
        self._heard_since_failure = not self.last_update_success
        self.async_update_listeners()

    async def _async_reread[T](self, what: str, read: Callable[[], Awaitable[T]], known: T) -> T:
        """Read something again that changes rarely. When it doesn't come, what is known stays until a later update.

        The first load knows nothing yet, so it fails.
        """
        try:
            fresh = await read()
        except BlueIrisError as err:
            if self.data is None or self._closed or isinstance(err, BlueIrisAuthError):
                raise
            _LOGGER.log(
                logging.DEBUG if what in self._not_reread else logging.WARNING,
                "Blue Iris didn't give its %s, so the last one stays; it is asked again at each update: %s",
                what,
                err,
            )
            self._not_reread.add(what)
            return known
        self._not_reread.discard(what)
        return fresh

    async def _async_read_login_data(self) -> None:
        """Read the installed and newest versions, the user's rights and the lists of profiles and schedules."""
        await self.api.refresh_login_data()
        self._last_login_refresh = dt_util.utcnow()

    async def _async_read_cameras(self) -> dict[CameraId, CameraData]:
        """Read the camera list. A camera it no longer holds is gone, and what was known about it with it."""
        cameras = {camera.id: camera for camera in await self.api.fetch_camlist()}
        self._last_camlist_refresh = dt_util.utcnow()
        for camera in cameras.values():
            # The list says whether a camera is connected; MQTT updates it in between. Without a word it stays as it was.
            online = optional_bool(camera.data.get(BI_ATTR_IS_ONLINE))
            if online is not None:
                self.mqtt_states[_state_key(camera.id, SENSOR_CONNECTIVITY_NAME)] = MqttEventState(value=online)
        for camera_id in (self.data.cameras if self.data is not None else {}).keys() - cameras.keys():
            for key in [key for key in self.mqtt_states if key[0] == _camera_key(camera_id)]:
                del self.mqtt_states[key]
            self._last_motion_events.pop(_camera_key(camera_id), None)
        return cameras

    async def _async_update_data(self) -> BlueIrisData:
        """Fetch data from Blue Iris."""
        try:
            # The client already retries a read once; a second retry here would stack.
            status = await self.api.fetch_status()

            uptime = uptime_seconds(status.get("uptime"))
            # A lower uptime: Blue Iris restarted (for example to install an update), maybe as a new version.
            restarted = uptime is not None and self._last_uptime is not None and uptime < self._last_uptime
            if uptime is not None:
                self._last_uptime = uptime

            now = dt_util.utcnow()
            if restarted:
                self._last_login_refresh = now - LOGIN_REFRESH_INTERVAL
            login_data_due = now - self._last_login_refresh >= LOGIN_REFRESH_INTERVAL
            camlist_due = (
                self.data is None
                or not self.data.cameras
                or now - self._last_camlist_refresh > CAMLIST_REFRESH_INTERVAL
            )
            if login_data_due or camlist_due:
                self.async_publish(status=status)  # shown now: the reads that follow may be slow
            if login_data_due:
                await self._async_reread(LOGIN_DATA, self._async_read_login_data, None)

            await self._ensure_mqtt_subscription()

            cameras = self.data.cameras if self.data is not None else {}
            if camlist_due:
                cameras = await self._async_reread(CAMERA_LIST, self._async_read_cameras, cameras)

            self.consecutive_failures = 0
            self.auth_failures = 0
            self.failure = None
            self.last_success_time = dt_util.utcnow()
            data = BlueIrisData(
                status=self.api.status,  # as it is now: a command may have been answered during the reads
                data=self.api.data,
                system_name=self.api.system_name,
                cameras=cameras,
            )
            if self.data is not None and not self._closed:
                # Its entities described the server's device once, when they were made; an update of Blue Iris comes later.
                dr.async_get(self.hass).async_update_device(self.server_device_id, sw_version=data.server_version)
            return data

        except Exception as err:
            if self._closed and self.data is not None:
                return self.data  # unloaded meanwhile: nothing more to read, to report or to ask for
            self.consecutive_failures += 1
            self.failure = err
            if isinstance(err, BlueIrisAuthError):
                # Only a fresh login that Blue Iris refused: stop polling and ask for new credentials.
                self.auth_failures += 1
                raise ConfigEntryAuthFailed(str(err)) from err
            raise UpdateFailed(str(err)) from err

    @callback
    def _async_refresh_finished(self) -> None:
        """Show every update that failed; the entities fed by MQTT then wait for a new message.

        Home Assistant tells the entities of the first failure in a row only: that one twice then, with the same states.
        """
        self._heard_since_failure = False
        if not self.last_update_success:
            self.async_update_listeners()
