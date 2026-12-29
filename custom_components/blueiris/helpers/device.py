"""The devices the integration's entities belong to: the Blue Iris server, and each camera, linked to it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.helpers.device_registry import DeviceEntry, DeviceInfo

from ..models.ids import CameraId
from .const import CAMERA_TYPE_MAPPING, DEFAULT_NAME, DOMAIN

if TYPE_CHECKING:
    from ..coordinator import BlueIrisDataUpdateCoordinator


def base_name(coordinator: BlueIrisDataUpdateCoordinator) -> str:
    """The name every device's name begins with: Blue Iris's system name, or the entry's."""
    data = coordinator.data
    return (data.system_name if data is not None else None) or coordinator.entry.title or DEFAULT_NAME


def server_identifier(entry_id: str) -> tuple[str, str]:
    """What the server's device is registered by."""
    return DOMAIN, f"{entry_id}_server"


def camera_identifier(entry_id: str, camera_id: CameraId) -> tuple[str, str]:
    """What a camera's device is registered by."""
    return DOMAIN, f"{entry_id}_cam_{camera_id}"


def camera_of_device(entry_id: str, device: DeviceEntry) -> CameraId | None:
    """The camera whose device this is; None for the server's."""
    prefix = camera_identifier(entry_id, CameraId(""))[1]
    found = (key for domain, key in device.identifiers if domain == DOMAIN and key.startswith(prefix))
    return next((CameraId(key.removeprefix(prefix)) for key in found), None)


def camera_model(camera_type: int) -> str:
    """A camera's kind, as the model of its device."""
    return CAMERA_TYPE_MAPPING.get(camera_type, "Camera")


def server_device(coordinator: BlueIrisDataUpdateCoordinator) -> DeviceInfo:
    """The Blue Iris server's device."""
    data = coordinator.data
    return DeviceInfo(
        identifiers={server_identifier(coordinator.entry.entry_id)},
        name=f"{base_name(coordinator)} Server",
        manufacturer="Blue Iris",
        model="Server",
        sw_version=data.server_version if data is not None else None,
    )


def camera_device(coordinator: BlueIrisDataUpdateCoordinator, camera_id: CameraId) -> DeviceInfo:
    """A camera's device."""
    camera = coordinator.camera(camera_id)
    return DeviceInfo(
        identifiers={camera_identifier(coordinator.entry.entry_id, camera_id)},
        name=f"{base_name(coordinator)} {coordinator.camera_name(camera_id)}",
        manufacturer="Blue Iris",
        model=camera_model(camera.type) if camera is not None else "Camera",
        via_device_id=coordinator.server_device_id,
    )
