"""Buttons: start the battery self test and the command file test (the same as the services)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PowerChuteConfigEntry
from .controls import PowerChuteControl
from .device import device_info as build_device_info
from .services import run_battery_selftest, run_command_file_test

# Each press starts a test on the device; they run one at a time.
PARALLEL_UPDATES = 1


class RunBatterySelftestButton(PowerChuteControl, ButtonEntity):
    """Starts the battery self test now; the UPS switches to battery briefly."""

    async def async_press(self) -> None:
        await run_battery_selftest(self._entry.runtime_data)


class RunCommandFileTestButton(PowerChuteControl, ButtonEntity):
    """Runs the command file test now; a host shutdown in that file shuts the host down."""

    async def async_press(self) -> None:
        await run_command_file_test(self._entry.runtime_data)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerChuteConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the buttons of the entry."""
    info: DeviceInfo = build_device_info(entry, entry.runtime_data.data)
    async_add_entities(
        [
            RunBatterySelftestButton(
                entry, info, "button_run_battery_selftest", "run_battery_selftest"
            ),
            RunCommandFileTestButton(
                entry, info, "button_run_command_file_test", "run_command_file_test"
            ),
        ]
    )
