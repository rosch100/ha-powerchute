"""Text entity: the command file that PowerChute runs before the OS shutdown (writable option)."""

from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PowerChuteConfigEntry
from .const import CONF_COMMAND_FILE, CONF_PING_TARGET
from .controls import OptionControl
from .device import device_info as build_device_info
from .os_shutdown_measurement import is_valid_ping_target

# Option changes are written one at a time.
PARALLEL_UPDATES = 1


class CommandFileText(OptionControl, TextEntity):
    """Name of the command file; it must not be empty."""

    _attr_native_min = 1

    @property
    def native_value(self) -> str:
        return str(self._current)

    async def async_set_value(self, value: str) -> None:
        self._store(value)


class PingTargetText(OptionControl, TextEntity):
    """Optional host to ping for an external OS shutdown measurement."""

    _attr_native_min = 0
    _attr_entity_registry_enabled_default = False

    @property
    def native_value(self) -> str:
        return str(self._current)

    async def async_set_value(self, value: str) -> None:
        cleaned = value.strip()
        if cleaned and not is_valid_ping_target(cleaned):
            raise ServiceValidationError(
                f"Invalid ping target for OS shutdown measurement: {cleaned}"
            )
        self._store(cleaned)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerChuteConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the text entities of the entry."""
    info: DeviceInfo = build_device_info(entry, entry.runtime_data.data)
    async_add_entities(
        [
            CommandFileText(entry, info, CONF_COMMAND_FILE, "command_file"),
            PingTargetText(entry, info, CONF_PING_TARGET, "os_shutdown_ping_target"),
        ]
    )
