"""Blue Iris's MQTT messages: their topics, and what a message says about a camera."""

from __future__ import annotations

from typing import Any

from ..models.ids import CameraId
from .const import (
    MQTT_ROOT,
    MQTT_STATUS,
    SENSOR_AUDIO_NAME,
    SENSOR_CONNECTIVITY_NAME,
    SENSOR_DIO_NAME,
    SENSOR_EXTERNAL_NAME,
    SENSOR_MOTION_NAME,
)

_SENSORS = {
    "audio": SENSOR_AUDIO_NAME,
    "connectivity": SENSOR_CONNECTIVITY_NAME,
    "dio": SENSOR_DIO_NAME,
    "external": SENSOR_EXTERNAL_NAME,
}
# Motion by another name: the camera's own detection, and Blue Iris's object tracker.
_SEEN_BY_THE_CAMERA = ("onvif", "ai")
# The sensors of what can trigger a camera.
_TRIGGERED = (SENSOR_MOTION_NAME, *(sensor for sensor in _SENSORS.values() if sensor != SENSOR_CONNECTIVITY_NAME))


def subscription_topic(system_name: str) -> str:
    """The topic of every camera of a server, and of the server itself."""
    return f"{MQTT_ROOT}/{system_name}/+/{MQTT_STATUS}"


def camera_of_topic(topic: str) -> CameraId:
    """The camera's ID in the topic of a message the subscription let through."""
    return CameraId(topic.split("/")[-2])


def sensor_change(payload: dict[str, Any]) -> tuple[list[str], bool] | None:
    """Which sensors a message turns on or off, or None when it changes none.

    `type` is Blue Iris's &TYPE: what has triggered the camera, with commas in between, such as "External" or
    "External,Motion,Zone A". The manual's own form for motion in a zone is "MOTION_A".

    OFF comes once, when nothing triggers the camera any more, and may name the latest alert's source alone. So it ends
    them all. Only Connectivity has an OFF of its own.
    """
    kinds = [kind.strip().lower() for kind in str(payload.get("type")).split(",")]
    sensors = [sensor for kind, sensor in _SENSORS.items() if kind in kinds]
    if any(kind.startswith("motion") or kind in _SEEN_BY_THE_CAMERA for kind in kinds):
        sensors.append(SENSOR_MOTION_NAME)
    trigger = str(payload.get("trigger")).strip().upper()
    if trigger == "OFF":
        return (sensors if sensors == [SENSOR_CONNECTIVITY_NAME] else list(_TRIGGERED)), False
    return (sensors, True) if sensors and trigger == "ON" else None
