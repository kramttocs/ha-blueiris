"""Smoke test for the setup form."""

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.blueiris.helpers.const import CONF_ALLOWED_CAMERA, DOMAIN

from .conftest import CAMERA_ID, CONNECTION


async def test_setup_form_creates_loaded_entry(hass: HomeAssistant, blue_iris) -> None:
    """Submitting connection details and a camera creates an entry that loads."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CONNECTION)
    assert result["step_id"] == "select"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ALLOWED_CAMERA: [CAMERA_ID]}
    )
    # Setup renames the entry to the server's name, which reloads it.
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    [entry] = hass.config_entries.async_entries(DOMAIN)
    assert entry.data == CONNECTION
    assert entry.options[CONF_ALLOWED_CAMERA] == [CAMERA_ID]
    assert entry.state is ConfigEntryState.LOADED
