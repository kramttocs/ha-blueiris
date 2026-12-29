"""Sensor platform for Blue Iris."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api.blue_iris_api import uptime_seconds
from .coordinator import BlueIrisDataUpdateCoordinator
from .entity import BlueIrisCameraEventEntity, BlueIrisServerEntity
from .errors import BlueIrisError
from .helpers.entity import cameras_with_motion
from .models.ids import CameraId

# Reads come from the coordinator: no limit.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create server-level and per-camera sensors for the config entry."""
    coordinator: BlueIrisDataUpdateCoordinator = entry.runtime_data
    async_add_entities(
        [
            BlueIrisConnectionHealthSensor(coordinator),
            BlueIrisServerUptimeSensor(coordinator),
            BlueIrisServerPercentageSensor(coordinator, "cpu", "cpu"),
            BlueIrisServerPercentageSensor(coordinator, "memory_usage", "memload"),
            *(BlueIrisCameraLastMotionEventSensor(coordinator, camera) for camera in cameras_with_motion(coordinator)),
        ]
    )


def percentage(value: object) -> float | int | None:
    """Read a percentage Blue Iris sends as a number or as text such as '47%'; None for anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value.strip().removesuffix("%") if isinstance(value, str) else value)
    except ValueError, OverflowError:
        return None
    if not 0 <= number <= 100:
        return None
    return int(number) if number.is_integer() else number


class BlueIrisConnectionHealthSensor(BlueIrisServerEntity, SensorEntity):
    """Reports connection / update health for the integration."""

    _attr_translation_key = "connection_health"
    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator) -> None:
        """Initialize the connection health sensor with a stable unique id."""
        super().__init__(coordinator, f"{coordinator.entry.entry_id}_connection_health")
        self._attr_options = ["connected", "unhealthy"]

    @property
    def available(self) -> bool:
        """Always available: this sensor reports the connection, including when it fails."""
        return True

    @property
    def native_value(self) -> str:
        """Return whether the last update worked; the attributes say why it did not."""
        return "connected" if self.coordinator.last_update_success else "unhealthy"

    def _why_unhealthy(self) -> dict[str, str]:
        """The reason the last update failed, and what was answered or missing; empty when it worked."""
        if self.coordinator.last_update_success:
            return {}
        failure = self.coordinator.failure
        if failure is None:
            return {"reason": "reconnecting"}  # interrupted before Blue Iris answered; the next update settles it
        reason = failure.health if isinstance(failure, BlueIrisError) else BlueIrisError.health
        return {"reason": reason, "last_error": str(failure)}

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Helpful attributes for dashboards and troubleshooting."""
        coordinator, data = self.coordinator, self.coordinator.data
        worked = coordinator.last_success_time
        return {
            **self._why_unhealthy(),
            "last_update_success": coordinator.last_update_success,
            "last_success_time": worked.isoformat() if worked else None,
            "consecutive_failures": coordinator.consecutive_failures,
            "auth_failures": coordinator.auth_failures,
            "base_url": coordinator.api.base_url,
            "system_name": data.system_name,
            "bi_version": data.server_version,
            "bi_new_version": data.new_version,
            "profile": data.status.get("profile"),
            "schedule": data.status.get("schedule"),
        }


class BlueIrisServerUptimeSensor(BlueIrisServerEntity, SensorEntity):
    """Reports when Blue Iris last started."""

    _attr_translation_key = "uptime"
    _attr_device_class = SensorDeviceClass.UPTIME
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator) -> None:
        """Initialize the Blue Iris uptime sensor."""
        super().__init__(coordinator, f"{coordinator.entry.entry_id}_uptime")

    @property
    def native_value(self) -> datetime | None:
        """Return when Blue Iris started, from the uptime it reports (Home Assistant keeps it steady between polls)."""
        seconds = uptime_seconds(self.coordinator.data.status.get("uptime"))
        return dt_util.utcnow() - timedelta(seconds=seconds) if seconds is not None else None


class BlueIrisServerPercentageSensor(BlueIrisServerEntity, SensorEntity):
    """How busy the processor, or how full the memory, of Blue Iris's computer is, as Blue Iris reports it."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator, key: str, field: str) -> None:
        """Read this field of Blue Iris's status."""
        super().__init__(coordinator, f"{coordinator.entry.entry_id}_{key}")
        self._attr_translation_key = key
        self._field = field

    @property
    def native_value(self) -> float | int | None:
        """Return the percentage from the last status read, or None when Blue Iris sent none."""
        return percentage(self.coordinator.data.status.get(self._field))


class BlueIrisCameraLastMotionEventSensor(BlueIrisCameraEventEntity, SensorEntity):
    """High-level per-camera latest motion event sensor."""

    _attr_translation_key = "last_motion_event"

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator, camera_id: CameraId) -> None:
        """Initialize the camera's last motion event sensor."""
        super().__init__(coordinator, camera_id, f"{coordinator.entry.entry_id}_{camera_id}_last_motion_event")

    @property
    def native_value(self) -> str | None:
        """Return what was seen last."""
        event = self.coordinator.get_last_motion_event(self.camera_id)
        return event.state if event is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the event's details."""
        event = self.coordinator.get_last_motion_event(self.camera_id)
        if event is None:
            return {"camera_id": self.camera_id, "last_detection": None}
        return {
            "camera_id": self.camera_id,
            "event_type": event.event_type,
            "last_detection": event.last_detection,
            "memo": event.memo,
            "labels": event.labels,
            "matched_labels": event.matched_labels,
            "stored_path": event.stored_path,
        }
