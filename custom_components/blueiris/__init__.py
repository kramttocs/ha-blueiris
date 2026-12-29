"""The Blue Iris integration: setting an entry up, and what an entry leaves behind."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.typing import ConfigType

from . import services
from .coordinator import BlueIrisDataUpdateCoordinator
from .helpers import issues
from .helpers.const import (
    CONF_ALLOWED_CAMERA,
    CONF_ALLOWED_SCHEDULE,
    CONF_SYSTEM_NAME,
    DEFAULT_NAME,
    DOMAIN,
    PLATFORMS,
    RETIRED_OPTIONS,
    SENSOR_OPTIONS,
)
from .helpers.device import camera_of_device, server_identifier
from .helpers.entity import can_have, schedule_names, schedules_by_position

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    """Register the integration's actions."""
    services.async_register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Blue Iris from a config entry."""
    coordinator = BlueIrisDataUpdateCoordinator(hass, entry)
    entry.runtime_data = coordinator

    # Ensure coordinator has data before platforms/entities are created.
    await coordinator.async_config_entry_first_refresh()

    if entry.options.keys() & set(RETIRED_OPTIONS):
        options = {key: value for key, value in entry.options.items() if key not in RETIRED_OPTIONS}
        hass.config_entries.async_update_entry(entry, options=options)
    _convert_saved_schedule_positions(hass, entry, coordinator)

    if system_name := coordinator.data.system_name:
        # The entry is named after the server, unless the user has named it.
        title = system_name if entry.title == DEFAULT_NAME else entry.title
        data = {**entry.data, CONF_SYSTEM_NAME: system_name}
        hass.config_entries.async_update_entry(entry, title=title, data=data)

    coordinator.server_device_id = _ensure_server_device(hass, entry)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _ensure_server_device(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """Create the server's device before any entity: the cameras' devices are linked to it. Its entities describe it."""
    identifiers = {server_identifier(entry.entry_id)}
    return dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers=identifiers).id


def _convert_saved_schedule_positions(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: BlueIrisDataUpdateCoordinator
) -> None:
    """Turn the allowed schedules saved by position (entries before minor version 2) into the schedules' names.

    Uses the schedule list Blue Iris reports now. A position that matches no schedule is dropped, never widened to
    every schedule, and the user is asked to review the selection. Without a schedule list nothing is converted, so the
    old positions match no schedule name and nothing is offered until a later start converts them.
    """
    if not schedules_by_position(entry):
        return
    converted = schedule_names(entry.options.get(CONF_ALLOWED_SCHEDULE) or [], coordinator.data.data.get("schedules"))
    if converted is None:
        _LOGGER.warning("Blue Iris sent no schedule list, so the saved schedule selection could not be converted yet")
        issues.show(hass, entry, issues.SCHEDULES, text="schedule_selection_waiting", persistent=True)
        return
    names, unmatched = converted

    # Only an Options form the user saves reloads the entry; this conversion updates the running coordinator.
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_ALLOWED_SCHEDULE: names}, minor_version=2
    )
    coordinator.update_entry(entry)

    # From a start that found no list; gone first, because a notice made again under its ID stays ignored if it was.
    issues.clear(hass, entry, issues.SCHEDULES)
    if unmatched:
        _LOGGER.warning(
            "%s saved schedule choice(s) matched no Blue Iris schedule and were removed; review the schedules in Options",
            len(unmatched),
        )
        # Persistent: nothing else tells of a choice that is gone.
        issues.show(hass, entry, issues.SCHEDULES, persistent=True)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry; Home Assistant then shuts its coordinator down."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The entry is deleted: its repair notices go with it."""
    issues.clear(hass, entry, issues.MQTT_FAILED, issues.MQTT_MISSING, issues.SCHEDULES)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Allow a camera's device to be deleted that Blue Iris no longer lists, or that no option gives anything any more."""
    camera_id = camera_of_device(entry.entry_id, device_entry)
    if camera_id is None:
        return False  # the server's
    coordinator: BlueIrisDataUpdateCoordinator | None = getattr(entry, "runtime_data", None)
    camera = None
    if coordinator is not None and coordinator.data is not None:
        camera = coordinator.camera(camera_id)
        if camera is None:
            return True
    # Audio chosen for a camera without audio gives it nothing, and the Options don't show it.
    options = [option for sensor, option in SENSOR_OPTIONS.items() if camera is None or can_have(camera, sensor)]
    return not any(camera_id in (entry.options.get(option) or []) for option in (CONF_ALLOWED_CAMERA, *options))
