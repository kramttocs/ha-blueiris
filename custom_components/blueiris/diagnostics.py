"""Diagnostics support for the Blue Iris integration."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .coordinator import CAMLIST_REFRESH_INTERVAL, BlueIrisDataUpdateCoordinator
from .helpers.const import SCAN_INTERVAL


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment is not None else None


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    # None while the entry was never set up since Home Assistant started.
    coordinator: BlueIrisDataUpdateCoordinator | None = getattr(entry, "runtime_data", None)
    api = coordinator.api if coordinator is not None else None

    # Sanitized runtime snapshot (no credentials, no raw BI payloads)
    snapshot: dict[str, Any] = {}
    if coordinator is not None and coordinator.data is not None:
        snapshot = {
            "counts": {"cameras": len(coordinator.data.cameras), "mqtt_states": len(coordinator.mqtt_states)},
            "last_refresh_success": _iso(coordinator.last_success_time),
            "last_exception": str(coordinator.last_exception or "") or None,
            "poll_interval_seconds": int(SCAN_INTERVAL.total_seconds()),
            "camlist_refresh_interval_seconds": int(CAMLIST_REFRESH_INTERVAL.total_seconds()),
            "last_camlist_refresh": _iso(coordinator.api.last_camlist_update),
        }

    return {
        "entry": {
            "entry_id": entry.entry_id,
            "title": entry.title,
            "domain": entry.domain,
            "version": entry.version,
        },
        "devices": [
            {"id": device.id, "name": device.name, "model": device.model, "manufacturer": device.manufacturer}
            for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        ],
        "api": {
            "base_url": "<redacted>",
            "is_logged_in": api.is_logged_in if api is not None else None,
            "last_status_update": _iso(api.last_status_update if api is not None else None),
            "last_camlist_update": _iso(api.last_camlist_update if api is not None else None),
        },
        "snapshot": snapshot,
    }
