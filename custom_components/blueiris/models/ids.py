"""Distinct types for the keys Blue Iris identifies things by, so the type checker catches one passed for another."""

from __future__ import annotations

from typing import NewType

# A camera's or group's short name in Blue Iris (camlist `optionValue`), not its display name.
CameraId = NewType("CameraId", str)
# A profile's number, 0-7, as Blue Iris's `status` command takes it; not its name.
ProfileNumber = NewType("ProfileNumber", int)
# A schedule's name, as Blue Iris's `status` command takes it; not its position in the list.
ScheduleName = NewType("ScheduleName", str)
