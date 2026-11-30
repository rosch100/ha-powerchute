"""Diagnostics download for a PowerChute config entry (sensitive values redacted)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from . import PowerChuteConfigEntry

# Login data and the device identity (host address, serial number) are never shared.
ENTRY_TO_REDACT = {CONF_HOST, CONF_USERNAME, CONF_PASSWORD}
DATA_TO_REDACT = {"serial"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: PowerChuteConfigEntry
) -> dict[str, Any]:
    """Return the entry settings and the last values read from PowerChute."""
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(entry.data, ENTRY_TO_REDACT),
        "last_update_success": coordinator.last_update_success,
        "values": async_redact_data(coordinator.data, DATA_TO_REDACT),
    }
