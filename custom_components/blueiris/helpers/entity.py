"""What is allowed, labels, and the allowed schedules of older entries: rules the platforms and the forms share."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry

from ..models.camera_data import CameraData
from ..models.ids import CameraId
from .const import DOMAIN, SENSOR_AUDIO_NAME, SENSOR_MOTION_NAME

if TYPE_CHECKING:
    from ..coordinator import BlueIrisDataUpdateCoordinator


def is_allowed(allowed: Iterable[str] | None, item_id: str) -> bool:
    """Return True if an item is allowed by a user option list.

    - None means "allow all" (preserves existing behavior).
    """
    return allowed is None or item_id in allowed


def camera_unique_id(entry_id: str, camera_id: CameraId) -> str:
    """What a camera's own entity is registered by."""
    return f"{DOMAIN}-{entry_id}-camera-{camera_id}"


def can_have(camera: CameraData, sensor: str) -> bool:
    """Whether a camera can have this sensor: Blue Iris's own views have none, a camera without audio no Audio."""
    return not camera.is_system and (camera.has_audio or sensor != SENSOR_AUDIO_NAME)


def cameras_with_motion(coordinator: BlueIrisDataUpdateCoordinator) -> list[CameraId]:
    """The cameras motion is sensed for: their Motion sensor is chosen in the Options."""
    allowed = coordinator.api.config.allowed_sensors.get(SENSOR_MOTION_NAME)
    cameras = coordinator.data.cameras.items()
    return [
        camera_id
        for camera_id, camera in cameras
        if can_have(camera, SENSOR_MOTION_NAME) and is_allowed(allowed, camera_id)
    ]


def normalize_label(value: str | None) -> str:
    """An AI label as it is compared: lowercase, runs of spaces as one, no space at either end."""
    return " ".join((value or "").lower().split())


def normalize_label_list(values: list[str] | None) -> list[str]:
    """Normalize labels (normalize_label), drop empty ones and repeats, keep the order."""
    out: list[str] = []
    for value in values or []:
        label = normalize_label(value)
        if label and label not in out:
            out.append(label)
    return out


def unique_labels(names: dict[int, str]) -> dict[int, str]:
    """Return a label for each number: its name, with the number in front when another one would read the same."""
    labels = {number: name.strip() or str(number) for number, name in names.items()}
    while clashing := {label for label, count in Counter(labels.values()).items() if count > 1}:
        labels = {number: f"{number} - {label}" if label in clashing else label for number, label in labels.items()}
    return labels


def schedules_by_position(entry: ConfigEntry) -> bool:
    """Whether the allowed schedules are still saved by position (before minor version 2), waiting to become names."""
    return entry.minor_version < 2


def schedule_names(saved: list[str], schedules: object) -> tuple[list[str], list[str]] | None:
    """Turn allowed schedules saved by position into their names, by the list Blue Iris reports now.

    Returns the names and the positions no schedule has, or None while there is no list: the positions are then kept.
    """
    if not saved:
        return [], []
    if not isinstance(schedules, list) or not schedules:
        return None
    positions = {str(position): name for position, name in enumerate(schedules)}
    if any(positions.get(position) == "" for position in saved):
        return None  # a name that can't be read now
    return [positions[p] for p in saved if p in positions], [p for p in saved if p not in positions]
