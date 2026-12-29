"""What the integration's entities have in common: the device they belong to, and when they are available."""

from __future__ import annotations

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import BlueIrisDataUpdateCoordinator
from .helpers.device import camera_device, server_device
from .models.ids import CameraId


class BlueIrisServerEntity(CoordinatorEntity[BlueIrisDataUpdateCoordinator]):
    """An entity of the Blue Iris server."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator, unique_id: str) -> None:
        """Belong to the server's device."""
        super().__init__(coordinator)
        self._attr_unique_id = unique_id
        self._attr_device_info = server_device(coordinator)


class BlueIrisAdminEntity(BlueIrisServerEntity):
    """An entity that changes something in Blue Iris, which only an administrator may."""

    @property
    def available(self) -> bool:
        """Offered only while Blue Iris lets this user control it."""
        return super().available and self.coordinator.is_admin


class BlueIrisCameraEntity(CoordinatorEntity[BlueIrisDataUpdateCoordinator]):
    """An entity of a camera; it says how its state gets here in `available`."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator, camera_id: CameraId, unique_id: str) -> None:
        """Belong to the camera's device."""
        super().__init__(coordinator)
        self.camera_id = camera_id
        self._attr_unique_id = unique_id
        self._attr_device_info = camera_device(coordinator, camera_id)


class BlueIrisCameraEventEntity(BlueIrisCameraEntity):
    """An entity of a camera whose state comes by MQTT."""

    @property
    def available(self) -> bool:
        """Available also while polls fail, once a message has come; not when Blue Iris no longer lists the camera."""
        return self.coordinator.mqtt_entities_available and self.coordinator.camera(self.camera_id) is not None
