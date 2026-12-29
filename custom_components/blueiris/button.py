"""Button platform for Blue Iris: resume the schedule (admin only)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BlueIrisDataUpdateCoordinator
from .entity import BlueIrisAdminEntity
from .helpers.const import DOMAIN

# Commands to Blue Iris go one at a time.
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the Resume Schedule button when the integration's Blue Iris user is an admin."""
    coordinator: BlueIrisDataUpdateCoordinator = entry.runtime_data
    if coordinator.is_admin:
        async_add_entities([BlueIrisResumeScheduleButton(coordinator)])


class BlueIrisResumeScheduleButton(BlueIrisAdminEntity, ButtonEntity):
    """Hands profile changes back to Blue Iris's schedule after a held or temporary profile."""

    _attr_translation_key = "resume_schedule"

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator) -> None:
        """Initialize the button."""
        super().__init__(coordinator, f"{DOMAIN}-{coordinator.entry.entry_id}-resume-schedule")

    async def async_press(self) -> None:
        """Resume the schedule; nothing is sent when it already runs."""
        await self.coordinator.async_write_and_refresh(self.coordinator.api.resume_schedule)
