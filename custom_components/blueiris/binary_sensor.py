"""Binary sensor platform for Blue Iris (MQTT driven)."""

from __future__ import annotations

from typing import Any, Final

from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BlueIrisDataUpdateCoordinator
from .entity import BlueIrisCameraEventEntity, BlueIrisServerEntity
from .helpers.const import (
    AI_CATEGORIES,
    CAMERA_SENSORS,
    DOMAIN,
    SENSOR_CONNECTIVITY_NAME,
    SENSOR_DIO_NAME,
    SENSOR_EXTERNAL_NAME,
    SENSOR_MOTION_NAME,
)
from .helpers.device import base_name
from .helpers.entity import can_have, is_allowed
from .models.camera_data import CameraData
from .models.ids import CameraId

# Reads come from the coordinator: no limit.
PARALLEL_UPDATES = 0

CAMERA_SENSOR_DESCRIPTIONS: Final = tuple(
    BinarySensorEntityDescription(key=sensor, translation_key=sensor.lower(), device_class=device_class)
    for sensor, device_class in CAMERA_SENSORS.items()
)


def _is_on(coordinator: BlueIrisDataUpdateCoordinator, camera_id: CameraId, sensor: str) -> bool | None:
    """What Blue Iris last said; before it has said anything, unknown for Connectivity and "no event yet" for the others."""
    state = coordinator.mqtt_state(camera_id, sensor)
    if state is None:
        return None if sensor == SENSOR_CONNECTIVITY_NAME else False
    return state.value


def _is_allowed_sensor(coordinator: BlueIrisDataUpdateCoordinator, camera: CameraData, sensor: str) -> bool:
    """Whether the Options ask for this sensor, and the camera has it. Those of the AI categories go with Motion."""
    if not can_have(camera, sensor):
        return False
    allowed = coordinator.api.config.allowed_sensors.get(SENSOR_MOTION_NAME if sensor in AI_CATEGORIES else sensor)
    if allowed is None and sensor in (SENSOR_DIO_NAME, SENSOR_EXTERNAL_NAME):
        return False  # only when chosen
    return is_allowed(allowed, camera.id)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Create camera binary sensors and the aggregate alerts sensor for this entry."""
    coordinator: BlueIrisDataUpdateCoordinator = entry.runtime_data
    sensors = [
        BlueIrisCameraBinarySensor(coordinator, camera_id, description)
        for camera_id, camera in coordinator.data.cameras.items()
        for description in CAMERA_SENSOR_DESCRIPTIONS
        if _is_allowed_sensor(coordinator, camera, description.key)
    ]
    if sensors:
        async_add_entities([BlueIrisAlertsBinarySensor(coordinator), *sensors])


class BlueIrisCameraBinarySensor(BlueIrisCameraEventEntity, BinarySensorEntity):
    """Per-camera MQTT-driven binary sensor."""

    def __init__(
        self,
        coordinator: BlueIrisDataUpdateCoordinator,
        camera_id: CameraId,
        description: BinarySensorEntityDescription,
    ) -> None:
        """Initialize a per-camera binary sensor for the supplied event type."""
        super().__init__(
            coordinator, camera_id, f"{DOMAIN}-{coordinator.entry.entry_id}-bs-{camera_id}-{description.key}"
        )
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the current MQTT-derived state for this camera sensor (None when unknown)."""
        return _is_on(self.coordinator, self.camera_id, self.entity_description.key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the memo and its labels on Motion and the sensors of the AI categories; for the others none is kept."""
        state = self.coordinator.mqtt_state(self.camera_id, self.entity_description.key)
        if state is None or not state.memo:
            return {}
        return {
            "memo": state.memo,
            "labels": state.labels,
            "matched_labels": state.matched_labels,
            "last_detection": state.last_detection,
        }


class BlueIrisAlertsBinarySensor(BlueIrisServerEntity, BinarySensorEntity):
    """On while any camera's sensor reports something; its attributes name the cameras, by sensor."""

    _attr_translation_key = "alerts"

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator) -> None:
        """Initialize the aggregate alerts sensor."""
        super().__init__(coordinator, f"{DOMAIN}-{coordinator.entry.entry_id}-bs-main-alerts")

    @property
    def available(self) -> bool:
        """Its sensors are fed by MQTT, so a message makes it available also while polls fail."""
        return self.coordinator.mqtt_entities_available

    @property
    def is_on(self) -> bool:
        """Return True when any alert attribute is currently populated."""
        return bool(self.extra_state_attributes)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the reporting cameras of each sensor; for Connectivity, those Blue Iris says are disconnected."""
        alerts: dict[str, list[str]] = {}
        for camera_id, camera in self.coordinator.data.cameras.items():
            for sensor in CAMERA_SENSORS:
                alarming = sensor != SENSOR_CONNECTIVITY_NAME  # for this one, off: the connection is lost
                if _is_on(self.coordinator, camera_id, sensor) is alarming and _is_allowed_sensor(
                    self.coordinator, camera, sensor
                ):
                    alerts.setdefault(sensor, []).append(f"{base_name(self.coordinator)} {camera.name} {sensor}")
        return {sensor: ", ".join(names) for sensor, names in alerts.items()}
