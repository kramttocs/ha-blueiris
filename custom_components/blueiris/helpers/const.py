"""Constants for the Blue Iris integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final, NamedTuple

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.const import Platform

DOMAIN: Final[str] = "blueiris"
DEFAULT_NAME: Final[str] = "BlueIris"
DEFAULT_PORT: Final[int] = 81


CONF_HOLD_PROFILE_CHANGES: Final[str] = "hold_profile_changes"
# The Blue Iris system name this entry was set up with (config entry data), to recognise the same server again.
CONF_SYSTEM_NAME: Final[str] = "system_name"
DEFAULT_HOLD_PROFILE_CHANGES: Final[bool] = True

CONF_ALLOWED_CAMERA: Final[str] = "allowed_camera"
CONF_ALLOWED_PROFILE: Final[str] = "allowed_profile"
CONF_ALLOWED_SCHEDULE: Final[str] = "allowed_schedule"
CONF_ALLOWED_MOTION_SENSOR: Final[str] = "allowed_motion_sensor"
CONF_ALLOWED_AUDIO_SENSOR: Final[str] = "allowed_audio_sensor"
CONF_ALLOWED_CONNECTIVITY_SENSOR: Final[str] = "allowed_connectivity_sensor"
CONF_ALLOWED_DIO_SENSOR: Final[str] = "allowed_dio_sensor"
CONF_ALLOWED_EXTERNAL_SENSOR: Final[str] = "allowed_external_sensor"
# The sensors a camera can have, in the forms' order, and the option that lists the cameras for each.
SENSOR_MOTION_NAME: Final[str] = "Motion"
SENSOR_AUDIO_NAME: Final[str] = "Audio"
SENSOR_CONNECTIVITY_NAME: Final[str] = "Connectivity"
SENSOR_DIO_NAME: Final[str] = "DIO"
SENSOR_EXTERNAL_NAME: Final[str] = "External"
SENSOR_OPTIONS: Final[dict[str, str]] = {
    SENSOR_MOTION_NAME: CONF_ALLOWED_MOTION_SENSOR,
    SENSOR_AUDIO_NAME: CONF_ALLOWED_AUDIO_SENSOR,
    SENSOR_CONNECTIVITY_NAME: CONF_ALLOWED_CONNECTIVITY_SENSOR,
    SENSOR_DIO_NAME: CONF_ALLOWED_DIO_SENSOR,
    SENSOR_EXTERNAL_NAME: CONF_ALLOWED_EXTERNAL_SENSOR,
}
# The options that list cameras.
CAMERA_OPTION_KEYS: Final[tuple[str, ...]] = (CONF_ALLOWED_CAMERA, *SENSOR_OPTIONS.values())
# Options earlier versions saved that nothing reads any more.
RETIRED_OPTIONS: Final[tuple[str, ...]] = ("log_level",)


# The AI labels of each category, normalized to lowercase.
CONF_AI_PERSON_LABELS: Final[str] = "ai_person_labels"
CONF_AI_VEHICLE_LABELS: Final[str] = "ai_vehicle_labels"
CONF_AI_ANIMAL_LABELS: Final[str] = "ai_animal_labels"
DEFAULT_PERSON_LABELS: list[str] = ["person"]
DEFAULT_VEHICLE_LABELS: list[str] = ["bicycle", "car", "motorcycle", "bus", "train", "truck", "boat", "airplane"]
DEFAULT_ANIMAL_LABELS: list[str] = [
    "bird",
    "cat",
    "dog",
    "horse",
    "sheep",
    "cow",
    "elephant",
    "bear",
    "zebra",
    "giraffe",
]


class AiCategory(NamedTuple):
    """What the labels in a motion message's memo can say was seen."""

    word: str
    option: str
    usual_labels: list[str]


# Each category's sensor, which is also its kind of motion event.
AI_CATEGORIES: Final[dict[str, AiCategory]] = {
    "motion_person": AiCategory("Person", CONF_AI_PERSON_LABELS, DEFAULT_PERSON_LABELS),
    "motion_vehicle": AiCategory("Vehicle", CONF_AI_VEHICLE_LABELS, DEFAULT_VEHICLE_LABELS),
    "motion_animal": AiCategory("Animal", CONF_AI_ANIMAL_LABELS, DEFAULT_ANIMAL_LABELS),
}
AI_LABELS_HELP = (
    "Map Blue Iris AI memo labels into the Person/Vehicle/Animal motion sensors.\n\n"
    "Enter one or more labels per category. Matching is case-insensitive but not wildcard."
)

CONF_SUPPORT_STREAM: Final[str] = "support_stream"

# NOTE: This key uses a hyphen in your current codebase/config entries.
# Keep as-is unless you also migrate existing stored options + translations.
CONF_STREAM_TYPE: Final[str] = "stream-type"
STREAM_TYPE_H264: Final[str] = "H264"
STREAM_TYPE_H264_TS: Final[str] = "H264 TS"
STREAM_TYPE_H264_RAW: Final[str] = "H264 Raw"
STREAM_TYPE_MJPG: Final[str] = "MJPEG"

DEFAULT_STREAM_TYPE: Final[str] = STREAM_TYPE_H264

STREAM_VIDEO: Final[dict[str, dict[str, str]]] = {
    STREAM_TYPE_H264: {"file_name": "temp.m3u8", "stream_name": "h264"},
    STREAM_TYPE_H264_TS: {"file_name": "temp.ts", "stream_name": "h264"},
    STREAM_TYPE_H264_RAW: {"file_name": "temp.h264", "stream_name": "h264"},
    STREAM_TYPE_MJPG: {"file_name": "video.mjpg", "stream_name": "mjpg"},
}

DOMAIN_STREAM: Final[str] = "stream"

DEFAULT_CONTENT_TYPE: Final[str] = "image/jpeg"
DEFAULT_QOS: Final[int] = 0

SCAN_INTERVAL = timedelta(seconds=25)


SERVICE_TRIGGER_CAMERA: Final[str] = "trigger_camera"
SERVICE_MOVE_TO_PRESET: Final[str] = "move_to_preset"
SERVICE_LATEST_MOTION_EVENT_SNAPSHOT: Final[str] = "latest_motion_event_snapshot"
SERVICE_CURRENT_CAMERA_SNAPSHOT: Final[str] = "current_camera_snapshot"
SERVICE_SNAPSHOT_FILENAME: Final[str] = "filename"
SERVICE_CREATE_PUBLIC_COPY: Final[str] = "create_public_copy"


# Blue Iris's view of all cameras. Its cycles are views too: their IDs begin with "@".
ALL_CAMERAS_ID: Final[str] = "index"

# Blue Iris API attribute keys
BI_ATTR_NAME: Final[str] = "optionDisplay"
BI_ATTR_ID: Final[str] = "optionValue"
BI_ATTR_AUDIO: Final[str] = "audio"
BI_ATTR_PTZ: Final[str] = "ptz"
BI_ATTR_IS_ONLINE: Final[str] = "isOnline"
BI_ATTR_IS_ENABLED: Final[str] = "isEnabled"
BI_ATTR_GROUP: Final[str] = "group"
BI_ATTR_TYPE: Final[str] = "type"
BI_ATTR_SYSTEM_NAME: Final[str] = "system name"
BI_ATTR_NEW_VERSION: Final[str] = "newversion"

# Camera type ids
# Blue Iris's camlist `type` (0, 2, 4, 5), and the integration's own markers for what has no type of its own (< 0).
BI_CAMERA_TYPE_GENERIC: Final[int] = -3
BI_CAMERA_TYPE_SYSTEM: Final[int] = -2
BI_CAMERA_TYPE_GROUP: Final[int] = -1
CAMERA_TYPE_MAPPING: Final[dict[int, str]] = {
    BI_CAMERA_TYPE_GENERIC: "Generic",
    BI_CAMERA_TYPE_SYSTEM: "System",
    BI_CAMERA_TYPE_GROUP: "Group",
    0: "Screen Capture",
    2: "USB/Firewire/Analog Camera",
    4: "Network IP Camera",
    5: "Broadcast Camera",
}

CAMERA_SENSORS: Final[dict[str, BinarySensorDeviceClass]] = {
    SENSOR_MOTION_NAME: BinarySensorDeviceClass.MOTION,
    **dict.fromkeys(AI_CATEGORIES, BinarySensorDeviceClass.MOTION),
    SENSOR_CONNECTIVITY_NAME: BinarySensorDeviceClass.CONNECTIVITY,
    SENSOR_EXTERNAL_NAME: BinarySensorDeviceClass.PRESENCE,
    SENSOR_DIO_NAME: BinarySensorDeviceClass.PLUG,
    SENSOR_AUDIO_NAME: BinarySensorDeviceClass.SOUND,
}

# Blue Iris's MQTT topics: BlueIris/<system name>/<camera ID, or System>/Status.
MQTT_ROOT: Final[str] = "BlueIris"
MQTT_STATUS: Final[str] = "Status"
MQTT_SYSTEM: Final[str] = "System"

PLATFORMS: Final[tuple[Platform, ...]] = (
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.EVENT,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
)
