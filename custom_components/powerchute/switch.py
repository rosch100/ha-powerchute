"""Switch entity: switch off the UPS after the OS shutdown (writable option)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PowerChuteConfigEntry
from .const import CONF_TURN_OFF_UPS
from .controls import PowerChuteOptionControl
from .device import device_info as build_device_info

# Option changes are written one at a time.
PARALLEL_UPDATES = 1


class TurnOffUpsSwitch(PowerChuteOptionControl, SwitchEntity):
    """Switch off the UPS after the OS shutdown, as on the PowerChute page."""

    @property
    def is_on(self) -> bool:
        return bool(self._current)

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._store(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._store(False)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerChuteConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the switch entity of the entry."""
    info: DeviceInfo = build_device_info(entry, entry.runtime_data.data)
    async_add_entities(
        [TurnOffUpsSwitch(entry, info, CONF_TURN_OFF_UPS, "turn_off_ups")]
    )
