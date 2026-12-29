"""The repair notices of an entry: shown, cleared and removed here alone."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN

# Sensors are chosen that need MQTT, and Home Assistant's MQTT integration isn't set up; subscribing to it failed.
MQTT_MISSING = "mqtt_not_set_up"
MQTT_FAILED = "mqtt_subscription_failed"
# Allowed schedules saved by position wait for Blue Iris's list, or some matched none and are gone.
SCHEDULES = "schedule_selection_review"


def _issue_id(entry: ConfigEntry, notice: str) -> str:
    return f"{notice}_{entry.entry_id}"


def is_shown(hass: HomeAssistant, entry: ConfigEntry, notice: str) -> bool:
    """Whether a notice is there already."""
    return ir.async_get(hass).async_get_issue(DOMAIN, _issue_id(entry, notice)) is not None


@callback
def show(
    hass: HomeAssistant, entry: ConfigEntry, notice: str, *, text: str | None = None, persistent: bool = False
) -> None:
    """Show a notice, by its own text or another one; a persistent one outlives a restart."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        _issue_id(entry, notice),
        is_fixable=False,
        is_persistent=persistent,
        severity=ir.IssueSeverity.WARNING,
        translation_key=text or notice,
        translation_placeholders={"title": entry.title},
    )


@callback
def clear(hass: HomeAssistant, entry: ConfigEntry, *notices: str) -> None:
    """Take notices away; one that isn't shown is no error."""
    for notice in notices:
        ir.async_delete_issue(hass, DOMAIN, _issue_id(entry, notice))
