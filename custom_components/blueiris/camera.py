"""Camera platform for Blue Iris."""

from __future__ import annotations

import logging
from typing import Any, Final
from urllib.parse import urlencode

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BlueIrisDataUpdateCoordinator
from .entity import BlueIrisCameraEntity
from .helpers.const import (
    BI_CAMERA_TYPE_GROUP,
    DEFAULT_CONTENT_TYPE,
    DEFAULT_STREAM_TYPE,
    DOMAIN_STREAM,
    SENSOR_CONNECTIVITY_NAME,
    STREAM_TYPE_H264,
    STREAM_TYPE_H264_TS,
    STREAM_VIDEO,
)
from .helpers.entity import camera_unique_id, is_allowed
from .models.ids import CameraId

# Reads come from the coordinator: no limit.
PARALLEL_UPDATES = 0

_LOGGER = logging.getLogger(__name__)
ALLOWED_COMPLEX_KEYS: Final[set[str]] = {"group", "rects"}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Create camera entities for the cameras allowed by the current options."""
    coordinator: BlueIrisDataUpdateCoordinator = entry.runtime_data
    allowed = coordinator.api.config.allowed_camera
    async_add_entities(
        BlueIrisCamera(coordinator, camera_id)
        for camera_id in coordinator.data.cameras
        if is_allowed(allowed, camera_id)
    )


# The integration's own attributes: a field of Blue Iris's by one of these names is left out.
OWN_ATTRIBUTES: Final[set[str]] = {
    "camera_id",
    "last_motion_event",
    "last_motion_event_memo",
    "last_motion_event_time",
    "last_motion_event_type",
    "last_motion_labels",
    "last_motion_matched_labels",
    "last_snapshot_path",
}


class BlueIrisCamera(BlueIrisCameraEntity, Camera):
    """Blue Iris camera entity backed by the coordinator."""

    _attr_content_type = DEFAULT_CONTENT_TYPE
    # Named by its device alone.
    _attr_name = None

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator, camera_id: CameraId) -> None:
        """Initialize the camera entity and its authentication/feature state."""
        Camera.__init__(self)
        BlueIrisCameraEntity.__init__(
            self, coordinator, camera_id, camera_unique_id(coordinator.entry.entry_id, camera_id)
        )
        self._attr_extra_state_attributes = self._camera_attributes()
        # Supported features
        self._attr_supported_features = (
            CameraEntityFeature.STREAM
            if coordinator.api.config.support_stream and DOMAIN_STREAM in coordinator.hass.data
            else CameraEntityFeature(0)
        )

    @property
    def available(self) -> bool:
        """Return True when the camera is known, connected, and coordinator updates succeed.

        A camera follows Blue Iris's latest word on its connection (an MQTT message between camera list reads); a group
        or a camera Blue Iris said nothing about follows the camera list.
        """
        camera = self.coordinator.camera(self.camera_id)
        if camera is None or not self.coordinator.last_update_success:
            return False
        connected = self.coordinator.mqtt_state(self.camera_id, SENSOR_CONNECTIVITY_NAME)
        if connected is None or camera.is_system or camera.type == BI_CAMERA_TYPE_GROUP:
            return camera.is_online
        return connected.value

    def _stream_source_url(self) -> str | None:
        """Build the current Blue Iris stream URL; None while there is no session to put in it."""
        api = self.coordinator.api
        if not api.session_id:
            return None
        params = {"session": api.session_id}
        camera = self.coordinator.camera(self.camera_id)
        if (
            camera is not None
            and camera.has_audio
            and api.config.stream_type in (STREAM_TYPE_H264, STREAM_TYPE_H264_TS)
        ):
            params["audio"] = "1"
        stream = STREAM_VIDEO.get(api.config.stream_type, STREAM_VIDEO[DEFAULT_STREAM_TYPE])
        return f"{api.base_url}/{stream['stream_name']}/{self.camera_id}/{stream['file_name']}?{urlencode(params)}"

    def _camera_attributes(self) -> dict[str, Any]:
        """The camera's attributes as they are now: its camera-list fields and last motion event."""
        camera = self.coordinator.camera(self.camera_id)
        attrs: dict[str, Any] = {
            key: value
            for key, value in (camera.data if camera is not None else {}).items()
            if key not in OWN_ATTRIBUTES
            and (value is None or isinstance(value, (str, int, float, bool)) or key in ALLOWED_COMPLEX_KEYS)
        }
        attrs["camera_id"] = self.camera_id
        event = self.coordinator.get_last_motion_event(self.camera_id)
        if event is not None:
            its_own = {
                "last_motion_event": event.state,
                "last_motion_event_type": event.event_type,
                "last_motion_event_time": event.last_detection,
                "last_motion_event_memo": event.memo,
                "last_motion_labels": event.labels,
                "last_motion_matched_labels": event.matched_labels,
                "last_snapshot_path": event.stored_path,
            }
            attrs |= {name: value for name, value in its_own.items() if value is not None}
        return attrs

    @callback
    def _handle_coordinator_update(self) -> None:
        """Refresh extra state attributes and the stream source from the latest coordinator snapshot."""
        new_source = self._stream_source_url()
        if self.stream is not None and new_source is not None and self.stream.source != new_source:
            _LOGGER.debug("The stream address of %s has changed", self.camera_id)
            self.stream.update_source(new_source)
        self._attr_extra_state_attributes = self._camera_attributes()
        super()._handle_coordinator_update()

    async def stream_source(self) -> str | None:
        """Return the current Blue Iris stream URL."""
        return self._stream_source_url()

    async def async_camera_image(
        self,
        width: int | None = None,
        height: int | None = None,
    ) -> bytes | None:
        """Return a still image response, or None when Blue Iris gives none."""
        try:
            return await self.coordinator.api.fetch_camera_image(self.camera_id)
        except HomeAssistantError as err:
            _LOGGER.debug("No image for %s: %s", self.camera_id, err)
            return None
