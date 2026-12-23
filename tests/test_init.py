"""Smoke tests for loading and unloading a config entry."""

from datetime import timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.blueiris.helpers.const import (
    CONF_ALLOWED_MOTION_SENSOR,
    CONF_ALLOWED_PROFILE,
    CONF_ALLOWED_SCHEDULE,
    DOMAIN,
    SCAN_INTERVAL,
)

from .conftest import CAMERA_ID


async def test_entry_loads_every_platform(
    hass: HomeAssistant, blue_iris, create_entry
) -> None:
    """Every platform adds its entities and the chosen camera is available."""
    entry = create_entry(
        {
            CONF_ALLOWED_MOTION_SENSOR: [CAMERA_ID],
            CONF_ALLOWED_PROFILE: ["1"],
            CONF_ALLOWED_SCHEDULE: ["0"],
        }
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry_id = entry.entry_id
    bs_prefix = f"blueiris-{entry_id}-bs-{CAMERA_ID}"
    entities = {
        (entity.domain, entity.unique_id): entity.entity_id
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry_id)
    }
    assert set(entities) == {
        ("binary_sensor", f"blueiris-{entry_id}-bs-main-alerts"),
        ("binary_sensor", f"{bs_prefix}-Motion"),
        ("binary_sensor", f"{bs_prefix}-motion_person"),
        ("binary_sensor", f"{bs_prefix}-motion_vehicle"),
        ("binary_sensor", f"{bs_prefix}-motion_animal"),
        ("camera", f"blueiris-{entry_id}-camera-{CAMERA_ID}"),
        ("select", f"blueiris-{entry_id}-profile"),
        ("select", f"blueiris-{entry_id}-schedule"),
        ("sensor", f"{entry_id}_connection_health"),
        ("sensor", f"{entry_id}_uptime"),
        ("sensor", f"{entry_id}_{CAMERA_ID}_last_motion_event"),
        ("switch", f"blueiris-{entry_id}-hold-profile-changes"),
        ("update", f"{entry_id}_server_update"),
    }

    camera = hass.states.get(entities["camera", f"blueiris-{entry_id}-camera-{CAMERA_ID}"])
    assert camera.state == "idle"
    health = hass.states.get(entities["sensor", f"{entry_id}_connection_health"])
    assert health.state == "connected"


async def test_entry_unloads_and_stops_polling(
    hass: HomeAssistant, aioclient_mock, blue_iris, create_entry
) -> None:
    """Unloading removes the services and ends the requests to the server."""
    entry = create_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    async def pass_polling_interval() -> int:
        """Move time past the next poll and return how many requests it caused."""
        before = aioclient_mock.call_count
        async_fire_time_changed(hass, dt_util.utcnow() + SCAN_INTERVAL + timedelta(seconds=1))
        await hass.async_block_till_done(wait_background_tasks=True)
        return aioclient_mock.call_count - before

    assert await pass_polling_interval() > 0

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED
    assert not hass.services.async_services_for_domain(DOMAIN)
    assert await pass_polling_interval() == 0
