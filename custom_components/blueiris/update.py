"""Update entity platform for Blue Iris."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import BlueIrisDataUpdateCoordinator
from .entity import BlueIrisServerEntity
from .errors import BlueIrisCommandUncertain, translated

# Commands to Blue Iris go one at a time.
PARALLEL_UPDATES = 1

# How long an accepted install is shown as in progress at most, waiting for Blue Iris to report the new version.
INSTALL_WINDOW = timedelta(minutes=30)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the server update entity for the config entry."""
    async_add_entities([BlueIrisServerUpdateEntity(entry.runtime_data)])


class BlueIrisServerUpdateEntity(BlueIrisServerEntity, UpdateEntity):
    """Exposes update availability for the Blue Iris server."""

    _attr_translation_key = "software_update"

    def __init__(self, coordinator: BlueIrisDataUpdateCoordinator) -> None:
        """Initialize the Blue Iris server update entity."""
        super().__init__(coordinator, f"{coordinator.entry.entry_id}_server_update")
        # Set while an install Blue Iris accepted has not yet changed the installed version.
        self._installing_from: str | None = None
        self._install_started: datetime | None = None

    @property
    def supported_features(self) -> UpdateEntityFeature:
        """Offer Install only when Blue Iris reports the user as an admin (installing needs it).

        PROGRESS makes Home Assistant show this entity's own in_progress, which lasts until Blue Iris reports the new
        version, not only while the install command is being sent.
        """
        if self.coordinator.is_admin:
            return UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
        return UpdateEntityFeature(0)

    @property
    def in_progress(self) -> bool:
        """True from the install request until the installed version changes, for at most INSTALL_WINDOW."""
        if self._installing_from is None or self._install_started is None:
            return False
        if self.installed_version != self._installing_from or dt_util.utcnow() - self._install_started > INSTALL_WINDOW:
            self._installing_from = self._install_started = None
            return False
        return True

    @property
    def installed_version(self) -> str | None:
        """Return the currently installed Blue Iris version."""
        return self.coordinator.data.server_version

    @property
    def latest_version(self) -> str | None:
        """Return the newest version Blue Iris reports: the installed one unless it offers another."""
        return self.coordinator.data.new_version or self.installed_version

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        """Install the available Blue Iris update."""
        target_version = version or self.latest_version
        if not target_version:
            raise translated(HomeAssistantError, "no_version_to_install")

        self._installing_from = self.installed_version
        self._install_started = dt_util.utcnow()
        self.async_write_ha_state()
        try:
            await self.coordinator.api.install_update(target_version)
        except BlueIrisCommandUncertain:
            raise  # Blue Iris may be installing: stay in progress, so Install is not sent again
        except Exception:
            self._installing_from = self._install_started = None
            self.async_write_ha_state()
            raise
        self.coordinator.async_schedule_refresh()
