"""The integration's actions: trigger a camera, move it to a preset, and save a picture of it or of its latest alert."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from decimal import Decimal, InvalidOperation
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote
from uuid import uuid4

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized, UnknownUser
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_platform
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids
from homeassistant.helpers.translation import async_get_exception_message
from homeassistant.util import dt as dt_util

from .coordinator import BlueIrisDataUpdateCoordinator
from .errors import translated
from .helpers.const import (
    DOMAIN,
    SERVICE_CREATE_PUBLIC_COPY,
    SERVICE_CURRENT_CAMERA_SNAPSHOT,
    SERVICE_LATEST_MOTION_EVENT_SNAPSHOT,
    SERVICE_MOVE_TO_PRESET,
    SERVICE_SNAPSHOT_FILENAME,
    SERVICE_TRIGGER_CAMERA,
)
from .helpers.entity import camera_unique_id
from .helpers.validation import vol
from .models.ids import CameraId

_LOGGER = logging.getLogger(__name__)


class Target(NamedTuple):
    """An entity an action targets, and the camera it stands for."""

    entity_id: str
    coordinator: BlueIrisDataUpdateCoordinator
    camera_id: CameraId


# The cameras an action commands, each once, with the coordinator of its server.
type Commanded = dict[tuple[str, CameraId], BlueIrisDataUpdateCoordinator]


def _preset(value: Any) -> int:
    """Read a preset, a whole number from 1 to 40, also as the text or the 2.0 a template gives; never round a fraction.

    Blue Iris's preset buttons are 100 + preset (0 would send the undocumented button 100).
    """
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation as err:
        raise vol.Invalid("expected a whole number from 1 to 40") from err
    if not number.is_finite() or not 1 <= number <= 40 or number != number.to_integral_value():
        raise vol.Invalid("expected a whole number from 1 to 40")
    return int(number)


# The actions take Home Assistant targets: entities, devices, areas, floors or labels.
TRIGGER_SCHEMA = cv.make_entity_service_schema({})
PRESET_SCHEMA = cv.make_entity_service_schema({vol.Required("preset"): _preset})
SNAPSHOT_SCHEMA = cv.make_entity_service_schema(
    {
        vol.Optional(SERVICE_SNAPSHOT_FILENAME): cv.string,
        vol.Optional(SERVICE_CREATE_PUBLIC_COPY, default=False): cv.boolean,
    }
)


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the actions once, for every entry: each finds the loaded entry of the camera it is given."""
    for name, handler, schema in (
        (SERVICE_TRIGGER_CAMERA, _async_handle_trigger_camera, TRIGGER_SCHEMA),
        (SERVICE_MOVE_TO_PRESET, _async_handle_move_to_preset, PRESET_SCHEMA),
    ):
        hass.services.async_register(DOMAIN, name, partial(handler, hass), schema=schema)
    for name, snapshot in (
        (SERVICE_LATEST_MOTION_EVENT_SNAPSHOT, _async_handle_latest_motion_event_snapshot),
        (SERVICE_CURRENT_CAMERA_SNAPSHOT, _async_handle_current_camera_snapshot),
    ):
        hass.services.async_register(
            DOMAIN,
            name,
            partial(snapshot, hass),
            schema=SNAPSHOT_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )


# --- the cameras of a target ---


def _target(hass: HomeAssistant, entity_id: str) -> Target:
    """Resolve a Blue Iris entity to the coordinator of its own config entry and its camera.

    The entity registry names the entity's config entry, so two Blue Iris servers with the same camera id never mix.
    """
    registry_entry = er.async_get(hass).async_get(entity_id)
    if registry_entry is None or registry_entry.platform != DOMAIN or registry_entry.config_entry_id is None:
        raise translated(ServiceValidationError, "not_integration_entity", entity_id=entity_id)
    config_entry = hass.config_entries.async_get_entry(registry_entry.config_entry_id)
    if config_entry is None or config_entry.state is not ConfigEntryState.LOADED:
        raise translated(ServiceValidationError, "server_not_loaded", entity_id=entity_id)

    # The entity object holds its camera id, also while the entity is unavailable (its state has no attributes then).
    entities = (platform.entities.get(entity_id) for platform in entity_platform.async_get_platforms(hass, DOMAIN))
    camera_id = next((found for entity in entities if (found := getattr(entity, "camera_id", None))), None)
    if camera_id is None:
        raise translated(ServiceValidationError, "not_a_camera", entity_id=entity_id)
    coordinator: BlueIrisDataUpdateCoordinator = config_entry.runtime_data
    if coordinator.camera(camera_id) is None:
        raise translated(ServiceValidationError, "camera_not_reported", entity_id=entity_id)
    return Target(entity_id, coordinator, camera_id)


def _named_entity_ids(call: ServiceCall) -> list[str]:
    """Return the entities an action names directly ("none" names none; "all" is refused as too broad)."""
    named = call.data.get("entity_id") or []
    if named == "all":
        raise translated(ServiceValidationError, "target_all")
    return [] if named == "none" else [str(entity_id) for entity_id in named]


def _targets_from_call(hass: HomeAssistant, call: ServiceCall) -> list[Target]:
    """Return each Blue Iris camera an action targets.

    An entity named directly that is not a usable Blue Iris camera refuses the call, naming it. Cameras reached through
    a device, area, floor or label are used when they are live and left out otherwise (a camera deselected in Options,
    disabled, or on a server not loaded; another integration's), as Home Assistant's own actions skip what a target only
    reaches. A target with no usable camera is refused.
    """
    named = _named_entity_ids(call)
    selected = async_extract_referenced_entity_ids(hass, TargetSelection(call.data))
    registry = er.async_get(hass)
    reached = sorted(
        entity_id
        for entity_id in selected.indirectly_referenced
        if entity_id not in named and (entry := registry.async_get(entity_id)) is not None and entry.domain == "camera"
    )

    targets: list[Target] = []
    invalid: list[str] = []
    for entity_id in [*named, *reached]:
        try:
            targets.append(_target(hass, entity_id))
        except ServiceValidationError as err:
            if entity_id in named:
                invalid.append(str(err))
            else:
                _LOGGER.debug("Leaving out %s, reached through the action's target: %s", entity_id, err)
    if invalid:
        raise translated(ServiceValidationError, "invalid_targets", details="; ".join(invalid))
    if not targets:
        raise translated(ServiceValidationError, "no_camera_in_target")
    return targets


def _members(coordinator: BlueIrisDataUpdateCoordinator, camera_id: CameraId) -> list[CameraId]:
    """Return a group's cameras, or the camera itself."""
    camera = coordinator.camera(camera_id)
    return camera.group_cameras if camera and camera.group_cameras else [camera_id]


def _lacks_ptz(coordinator: BlueIrisDataUpdateCoordinator, camera_id: CameraId) -> bool:
    """Whether Blue Iris says this camera has no PTZ (a group, or a camera Blue Iris says nothing about, may have)."""
    camera = coordinator.camera(camera_id)
    return camera is not None and camera.group_cameras is None and camera.has_ptz is False


# --- whether the user may ---


def _camera_entity_id(coordinator: BlueIrisDataUpdateCoordinator, camera_id: CameraId) -> str | None:
    """Return a camera's own entity, or None when Options don't show it."""
    unique_id = camera_unique_id(coordinator.entry.entry_id, camera_id)
    return er.async_get(coordinator.hass).async_get_entity_id("camera", DOMAIN, unique_id)


async def _async_check_control(hass: HomeAssistant, call: ServiceCall, entity_ids: set[str]) -> None:
    """Refuse a user Home Assistant doesn't let control these cameras, as its own actions do; automations have no user."""
    if call.context.user_id is None:
        return
    user = await hass.auth.async_get_user(call.context.user_id)
    if user is None:
        raise UnknownUser(context=call.context, permission=POLICY_CONTROL, user_id=call.context.user_id)
    for entity_id in sorted(entity_ids):
        if not user.permissions.check_entity(entity_id, POLICY_CONTROL):
            raise Unauthorized(context=call.context, entity_id=entity_id, permission=POLICY_CONTROL)


# --- commands ---


def _shown_message(err: Exception) -> str:
    """The message an error shows, which is not always its own text: that may be meant for the log."""
    if isinstance(err, HomeAssistantError) and err.translation_domain and err.translation_key:
        return async_get_exception_message(err.translation_domain, err.translation_key, err.translation_placeholders)
    return str(err)


async def _async_command_cameras(
    hass: HomeAssistant,
    call: ServiceCall,
    targets: list[Target],
    commanded: Commanded,
    send: Callable[[BlueIrisDataUpdateCoordinator, CameraId], Awaitable[None]],
    action: str,
) -> None:
    """Send a command once to every camera, if the user may control them all, then fail naming each failure.

    Asked is the right on each camera commanded, and on the groups it is reached through. The targets were all checked
    before, so a refused one sent nothing. Every camera is tried even when one fails.
    """
    entities = {_camera_entity_id(coordinator, camera_id) for (_, camera_id), coordinator in commanded.items()}
    for entity_id, coordinator, camera_id in targets:
        if any((coordinator.entry.entry_id, member) in commanded for member in _members(coordinator, camera_id)):
            entities.add(_camera_entity_id(coordinator, camera_id) or entity_id)
    await _async_check_control(hass, call, {entity_id for entity_id in entities if entity_id is not None})

    results = await asyncio.gather(
        *(send(coordinator, camera_id) for (_, camera_id), coordinator in commanded.items()), return_exceptions=True
    )
    for coordinator in {entry_id: c for (entry_id, _), c in commanded.items()}.values():
        coordinator.async_schedule_refresh()
    failures = [
        f"{coordinator.camera_name(camera_id)}: {_shown_message(result)}"
        for ((_, camera_id), coordinator), result in zip(commanded.items(), results, strict=True)
        if isinstance(result, Exception)
    ]
    if failures:
        raise translated(HomeAssistantError, "action_failed", action=action, details="; ".join(failures))


def _each_once(targets: list[Target], *, ptz: bool = False) -> Commanded:
    """Return each camera the targets stand for (a group's cameras) once, also when a group and one of them are named.

    `ptz`: without the cameras Blue Iris says have none.
    """
    return {
        (target.coordinator.entry.entry_id, member): target.coordinator
        for target in targets
        for member in _members(target.coordinator, target.camera_id)
        if not (ptz and _lacks_ptz(target.coordinator, member))
    }


async def _async_handle_trigger_camera(hass: HomeAssistant, call: ServiceCall) -> None:
    """Trigger every camera of the target."""
    targets = _targets_from_call(hass, call)
    await _async_command_cameras(
        hass, call, targets, _each_once(targets), lambda c, camera_id: c.api.trigger_camera(camera_id), "trigger"
    )


async def _async_handle_move_to_preset(hass: HomeAssistant, call: ServiceCall) -> None:
    """Move every PTZ camera of the target to a preset."""
    targets = _targets_from_call(hass, call)
    preset: int = call.data["preset"]

    # A camera named directly is refused; one a group or an area only reaches is left out (`_each_once`).
    named = _named_entity_ids(call)
    if not_ptz := [t.entity_id for t in targets if t.entity_id in named and _lacks_ptz(t.coordinator, t.camera_id)]:
        raise translated(ServiceValidationError, "camera_not_ptz", cameras=", ".join(not_ptz))
    commanded = _each_once(targets, ptz=True)
    if not commanded:
        raise translated(ServiceValidationError, "no_ptz_camera_in_target")

    await _async_command_cameras(
        hass,
        call,
        targets,
        commanded,
        lambda c, camera_id: c.api.move_to_preset(camera_id, preset),
        f"move to preset {preset}",
    )


# --- pictures ---


async def _async_single_target(hass: HomeAssistant, call: ServiceCall) -> Target:
    """Return the one camera a snapshot action targets."""
    targets = _targets_from_call(hass, call)
    if len(targets) != 1:
        raise translated(ServiceValidationError, "snapshot_needs_one_camera", count=str(len(targets)))
    entity_id, coordinator, camera_id = targets[0]
    await _async_check_control(hass, call, {_camera_entity_id(coordinator, camera_id) or entity_id})
    return targets[0]


def _snapshot_filename(camera_id: CameraId, filename: str | None, suffix: str) -> str:
    """Return a snapshot's file name, the given one or the camera's own: always a name alone, so it stays in its folder."""
    wanted = filename or f"{camera_id.lower()}_{suffix}.jpg"
    name = Path(wanted).name
    if name in ("", ".", "..") or "\0" in name:
        raise translated(ServiceValidationError, "not_a_file_name", filename=wanted)
    return name


async def _save_snapshot(hass: HomeAssistant, image: bytes, filename: str, *, public_copy: bool) -> dict[str, Any]:
    """Save a picture under local media/blueiris and, when asked, www/blueiris; return where, for the action's response."""
    path = Path(hass.config.media_dirs.get("local") or "/media") / "blueiris" / filename
    public_path = Path(hass.config.path("www", "blueiris")) / filename
    saving = hass.async_add_executor_job(_write_image, [path, public_path] if public_copy else [path], image)
    try:
        await asyncio.shield(saving)
    except asyncio.CancelledError:
        with suppress(HomeAssistantError):
            await saving  # it goes on although its action was cancelled, and the camera's next picture waits for it
        raise

    local_url = f"/media/local/blueiris/{quote(filename)}"
    saved = {
        "saved_filename": filename,
        "saved_path": str(path),
        "local_snapshot_url": local_url,
        "snapshot_url": local_url,
    }
    if public_copy:
        saved["public_saved_path"] = str(public_path)
        saved["public_snapshot_url"] = f"/local/blueiris/{quote(filename)}"
    return saved


def _write_image(paths: list[Path], image: bytes) -> None:
    """Save an image whole in every place: when it can't be written in one, the pictures that were there stay in all.

    It is written beside each picture, and only then takes their places, in their order; one refused only then leaves the
    earlier places new. The files' rights are their folder's usual ones: a disk that lets nobody change them would refuse
    Home Assistant's own file helper.
    """
    written: list[tuple[Path, Path]] = []
    try:
        try:
            for path in paths:
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.is_dir():
                    raise IsADirectoryError("a folder has that name")
                beside = path.with_name(f".{uuid4().hex}.part")
                written.append((beside, path))
                beside.write_bytes(image)
            for beside, path in written:
                beside.replace(path)
        finally:
            for beside, _ in written:
                beside.unlink(missing_ok=True)
    except OSError as err:
        raise translated(HomeAssistantError, "snapshot_not_saved", path=str(path), error=str(err)) from err


async def _async_handle_latest_motion_event_snapshot(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """Return latest motion event metadata and save the associated alert image."""
    entity_id, coordinator, camera_id = await _async_single_target(hass, call)
    filename = _snapshot_filename(camera_id, call.data.get(SERVICE_SNAPSHOT_FILENAME), "latest_motion")

    # The event this picture is for: a newer one may arrive while this waits its turn, or while Blue Iris is asked.
    event = coordinator.get_last_motion_event(camera_id)

    async with coordinator.snapshot_locks[camera_id]:
        alert = await coordinator.api.fetch_latest_alert_record(camera_id)
        if alert is None:
            raise translated(HomeAssistantError, "no_alerts", entity_id=entity_id)
        try:
            found = await coordinator.api.fetch_image_of_alert(alert)
        except HomeAssistantError as err:
            reason = _shown_message(err)
            raise translated(HomeAssistantError, "alert_image_failed", entity_id=entity_id, reason=reason) from err
        if found is None:
            raise translated(HomeAssistantError, "alert_without_image", entity_id=entity_id)
        image, alert_ref = found

        saved = await _save_snapshot(hass, image, filename, public_copy=call.data[SERVICE_CREATE_PUBLIC_COPY])
        if event is not None:
            event.stored_path = saved["saved_path"]  # shown while the event is still the camera's latest
            coordinator.async_update_listeners()

    _LOGGER.debug("Saved the latest alert's picture of %s to %s (%s)", entity_id, saved["saved_path"], alert_ref)
    return {
        "camera_id": camera_id,
        "camera_name": coordinator.camera_name(camera_id),
        "event": event.state if event is not None else None,
        "event_type": event.event_type if event is not None else None,
        "event_time": event.last_detection if event is not None else None,
        "memo": event.memo if event is not None else None,
        "labels": event.labels if event is not None else None,
        "matched_labels": event.matched_labels if event is not None else None,
        "generated_at": dt_util.utcnow().isoformat(),
        **saved,
        "snapshot_source": "alert",
        "stored_path": saved["saved_path"],
        "alert_ref": alert_ref,
        "alert_record": alert,
        **{f"alert_{key}": alert.get(key) for key in ("memo", "date", "file", "clip", "offset", "msec", "res")},
    }


async def _async_handle_current_camera_snapshot(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """Save a current live still image for a Blue Iris camera."""
    entity_id, coordinator, camera_id = await _async_single_target(hass, call)
    filename = _snapshot_filename(camera_id, call.data.get(SERVICE_SNAPSHOT_FILENAME), "current")

    async with coordinator.snapshot_locks[camera_id]:
        try:
            image = await coordinator.api.fetch_camera_image(camera_id)
        except HomeAssistantError as err:
            reason = _shown_message(err)
            raise translated(HomeAssistantError, "snapshot_failed", entity_id=entity_id, reason=reason) from err
        saved = await _save_snapshot(hass, image, filename, public_copy=call.data[SERVICE_CREATE_PUBLIC_COPY])

    _LOGGER.debug("Saved a current picture of %s to %s", entity_id, saved["saved_path"])
    return {
        "camera_id": camera_id,
        "camera_name": coordinator.camera_name(camera_id),
        "snapshot_source": "current",
        **saved,
        "generated_at": dt_util.utcnow().isoformat(),
    }
