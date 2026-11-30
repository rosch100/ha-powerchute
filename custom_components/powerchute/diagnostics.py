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
    """Return the entry configuration and the last data read from PowerChute."""
    return {
        "entry": async_redact_data(dict(entry.data), ENTRY_TO_REDACT),
        "data": async_redact_data(entry.runtime_data.data, DATA_TO_REDACT),
    }
