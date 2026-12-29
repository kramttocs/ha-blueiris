"""Switch platform for Blue Iris: hold profile changes, and the global Shield (admin only)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api.blue_iris_api import SHIELD_ARMING, SHIELD_OFF, SHIELD_ON, as_int
from .coordinator import BlueIrisDataUpdateCoordinator
from .entity import BlueIrisAdminEntity
from .helpers.const import CONF_HOLD_PROFILE_CHANGES, DOMAIN

# Commands to Blue Iris go one at a time.
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Create server-level Blue Iris config switches for this entry."""
    coordinator: BlueIrisDataUpdateCoordinator = entry.runtime_data
    if coordinator.is_admin:
        async_add_entities([BlueIrisHoldProfileChangesSwitch(coordinator), BlueIrisShieldSwitch(coordinator)])


class BlueIrisHoldProfileChangesSwitch(BlueIrisAdminEntity, SwitchEntity):
    """Whether the integration holds the profiles it changes to: a saved option, not Blue Iris's own state."""

    _attr_translation_key = "hold_profile_changes"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator) -> None:
        """Initialize the hold-profile-changes config switch."""
        super().__init__(coordinator, f"{DOMAIN}-{coordinator.entry.entry_id}-hold-profile-changes")

    @property
    def is_on(self) -> bool:
        """Return the saved integration setting, not the live BI lock state."""
        return self.coordinator.api.config.hold_profile_changes

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the saved 'hold profile changes' integration option."""
        self._save(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the saved 'hold profile changes' integration option."""
        self._save(False)

    def _save(self, enabled: bool) -> None:
        """Save the option, without calling Blue Iris: only the Options form reloads the entry, so it is used at once."""
        if enabled == self.is_on:
            return
        entry = self.coordinator.entry
        self.hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_HOLD_PROFILE_CHANGES: enabled}
        )
        self.coordinator.update_entry(entry)
        self.async_write_ha_state()


class BlueIrisShieldSwitch(BlueIrisAdminEntity, SwitchEntity):
    """Blue Iris's global Shield: on arms alerts, off disarms them (Blue Iris shows "Disarmed"); arming shows as on."""

    _attr_translation_key = "shield"

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator) -> None:
        """Initialize the Shield switch."""
        super().__init__(coordinator, f"{DOMAIN}-{coordinator.entry.entry_id}-shield")

    @property
    def is_on(self) -> bool | None:
        """Return the Shield as Blue Iris last reported it: on while armed or arming; unknown for any other value."""
        signal = as_int(self.coordinator.data.status.get("signal"))
        return {SHIELD_ON: True, SHIELD_ARMING: True, SHIELD_OFF: False}.get(signal) if signal is not None else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the Shield on."""
        await self.coordinator.async_write_and_refresh(self.coordinator.api.set_shield, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the Shield off."""
        await self.coordinator.async_write_and_refresh(self.coordinator.api.set_shield, False)
