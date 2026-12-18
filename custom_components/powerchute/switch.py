"""Switch entities: writable boolean options of the PowerChute entry."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PowerChuteConfigEntry
from .const import (
    CONF_AUTO_APPLY_SHUTDOWN_SETTINGS,
    CONF_ENABLE_SCHEDULED_SELFTEST,
    CONF_TURN_OFF_UPS,
)
from .controls import OptionSwitch
from .device import device_info as build_device_info

# Option changes are written one at a time.
PARALLEL_UPDATES = 1


class TurnOffUpsSwitch(OptionSwitch):
    """Switch off the UPS after the OS shutdown, as on the PowerChute page."""


class AutoApplyShutdownSettingsSwitch(OptionSwitch):
    """Write calculated shutdown settings automatically when the device differs."""


class EnableScheduledSelftestSwitch(OptionSwitch):
    """Run the battery self test automatically on the configured interval."""


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerChuteConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the switch entities of the entry."""
    info: DeviceInfo = build_device_info(entry, entry.runtime_data.data)
    async_add_entities(
        [
            AutoApplyShutdownSettingsSwitch(
                entry,
                info,
                CONF_AUTO_APPLY_SHUTDOWN_SETTINGS,
                "auto_apply_shutdown_settings",
            ),
            EnableScheduledSelftestSwitch(
                entry,
                info,
                CONF_ENABLE_SCHEDULED_SELFTEST,
                "enable_scheduled_selftest",
            ),
            TurnOffUpsSwitch(entry, info, CONF_TURN_OFF_UPS, "turn_off_ups"),
        ]
    )
