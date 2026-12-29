"""Event platform for Blue Iris: a Motion Event entity per camera with motion sensing."""

from __future__ import annotations

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BlueIrisDataUpdateCoordinator
from .entity import BlueIrisCameraEventEntity
from .helpers.const import AI_CATEGORIES, DOMAIN
from .helpers.entity import cameras_with_motion
from .models.ids import CameraId

# Reads come from the coordinator: no limit.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create a Motion Event entity for each camera with motion sensing."""
    coordinator: BlueIrisDataUpdateCoordinator = entry.runtime_data
    async_add_entities(BlueIrisMotionEvent(coordinator, camera_id) for camera_id in cameras_with_motion(coordinator))


class BlueIrisMotionEvent(BlueIrisCameraEventEntity, EventEntity):
    """Fires an event each time Blue Iris reports motion on the camera."""

    _attr_translation_key = "motion_event"
    _attr_device_class = EventDeviceClass.MOTION

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator, camera_id: CameraId) -> None:
        """Start from the detection already known, so only a new one fires."""
        super().__init__(coordinator, camera_id, f"{DOMAIN}-{coordinator.entry.entry_id}-event-{camera_id}-motion")
        # The event types match the Last Motion Event sensor's `event_type` attribute.
        self._attr_event_types = ["motion", *AI_CATEGORIES, "motion_multi"]
        self._fired = coordinator.get_last_motion_event(camera_id)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fire for a detection not fired yet; any other update only refreshes availability."""
        event = self.coordinator.get_last_motion_event(self.camera_id)
        if event is not None and event is not self._fired:
            self._fired = event
            self._trigger_event(
                event.event_type,
                {"labels": event.labels or [], "matched_labels": event.matched_labels or [], "memo": event.memo},
            )
        super()._handle_coordinator_update()
