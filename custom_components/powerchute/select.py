"""Select entity: the OS shutdown time used for the runtime limit (writable option)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PowerChuteConfigEntry
from .const import CONF_ASSUMED_OS_SHUTDOWN, OS_SHUTDOWN_DEVICE, OS_SHUTDOWN_MEASURED
from .controls import OptionControl
from .device import device_info as build_device_info
from .shutdown_recommendation import OS_SHUTDOWN_CHOICES

# Option changes are written one at a time.
PARALLEL_UPDATES = 1

# Same values as the options flow: device, measurement, then the manual choices.
OS_SHUTDOWN_VALUES: list[str] = [
    OS_SHUTDOWN_DEVICE,
    OS_SHUTDOWN_MEASURED,
    *(str(choice) for choice in OS_SHUTDOWN_CHOICES),
]


class AssumedOsShutdownSelect(OptionControl, SelectEntity):
    """Choose the OS shutdown time from the device, a measurement, or a fixed value."""

    _attr_options = OS_SHUTDOWN_VALUES

    @property
    def current_option(self) -> str:
        return str(self._current)

    async def async_select_option(self, option: str) -> None:
        self._store(option)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerChuteConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the select entity of the entry."""
    info: DeviceInfo = build_device_info(entry, entry.runtime_data.data)
    async_add_entities(
        [
            AssumedOsShutdownSelect(
                entry, info, CONF_ASSUMED_OS_SHUTDOWN, "assumed_os_shutdown"
            )
        ]
    )
