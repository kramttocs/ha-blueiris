"""Select platform for Blue Iris profile and schedule selection."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api.blue_iris_api import as_int
from .coordinator import BlueIrisDataUpdateCoordinator
from .entity import BlueIrisAdminEntity
from .helpers.const import DOMAIN
from .helpers.entity import is_allowed, schedules_by_position, unique_labels
from .models.ids import ProfileNumber, ScheduleName

# Commands to Blue Iris go one at a time.
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create admin-only profile and schedule select entities for this entry."""
    coordinator: BlueIrisDataUpdateCoordinator = entry.runtime_data
    if not coordinator.is_admin:
        return

    entities = (BlueIrisProfileSelect(coordinator), BlueIrisScheduleSelect(coordinator))
    async_add_entities(entity for entity in entities if entity.options)


class _BlueIrisSelect(BlueIrisAdminEntity, SelectEntity):
    """One of Blue Iris's lists to choose from: what is allowed of it, as Blue Iris has it now.

    The two below say what can be chosen, what is active and how to change it.
    """

    _attr_translation_key: str

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator) -> None:
        """Take the unique ID from the name the list has."""
        super().__init__(coordinator, f"{DOMAIN}-{coordinator.entry.entry_id}-{self._attr_translation_key}")

    def _choices(self) -> dict[str, Any]:
        """What can be chosen, by its label."""
        raise NotImplementedError

    def _active(self) -> object:
        """What Blue Iris says is active."""
        raise NotImplementedError

    async def _set(self, choice: Any) -> None:
        """Send the choice."""
        raise NotImplementedError

    def _names(self, key: str) -> dict[int, str]:
        """Return the profiles or schedules Blue Iris has now, by their position in its list."""
        return {number: str(name) for number, name in enumerate(self.coordinator.data.data.get(key) or [])}

    def _status(self, key: str) -> Any:
        return self.coordinator.data.status.get(key)

    @property
    def options(self) -> list[str]:
        """Return the labels to choose from."""
        return list(self._choices())

    @property
    def current_option(self) -> str | None:
        """Return the active one's label; None when it isn't allowed or Blue Iris doesn't say."""
        active = self._active()
        return next((label for label, choice in self._choices().items() if choice == active), None)

    async def async_select_option(self, option: str) -> None:
        """Change to the one with this label; Home Assistant has just refused any that isn't among the options."""
        await self.coordinator.async_write_and_refresh(self._set, self._choices()[option])


class BlueIrisProfileSelect(_BlueIrisSelect):
    """Select entity for the active Blue Iris profile."""

    _attr_translation_key = "profile"

    def _choices(self) -> dict[str, ProfileNumber]:
        allowed = self.coordinator.api.config.allowed_profile
        names = {number: name for number, name in self._names("profiles").items() if is_allowed(allowed, str(number))}
        return {label: ProfileNumber(number) for number, label in unique_labels(names).items()}

    def _active(self) -> int | None:
        return as_int(self._status("profile"))

    async def _set(self, choice: ProfileNumber) -> None:
        await self.coordinator.api.set_profile(choice)


class BlueIrisScheduleSelect(_BlueIrisSelect):
    """Select entity for the active Blue Iris schedule."""

    _attr_translation_key = "schedule"

    def _choices(self) -> dict[str, ScheduleName]:
        if schedules_by_position(self.coordinator.entry):
            return {}  # a saved position could read like another schedule's name
        allowed = self.coordinator.api.config.allowed_schedule
        # One without a name can't be set.
        names = {
            number: name for number, name in self._names("schedules").items() if name and is_allowed(allowed, name)
        }
        return {label: ScheduleName(names[number]) for number, label in unique_labels(names).items()}

    def _active(self) -> object:
        return self._status("schedule")

    async def _set(self, choice: ScheduleName) -> None:
        await self.coordinator.api.set_schedule(choice)
