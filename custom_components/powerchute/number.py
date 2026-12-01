"""Number entities: safety margin and battery self test interval (writable options)."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PowerChuteConfigEntry
from .config_flow import MAX_SAFETY_MARGIN, MIN_SAFETY_MARGIN
from .const import (
    CONF_SAFETY_MARGIN,
    CONF_SELFTEST_INTERVAL_DAYS,
    MAX_SELFTEST_INTERVAL_DAYS,
    MIN_SELFTEST_INTERVAL_DAYS,
)
from .controls import PowerChuteOptionControl
from .device import device_info as build_device_info

# Option changes are written one at a time.
PARALLEL_UPDATES = 1


class PowerChuteNumber(PowerChuteOptionControl, NumberEntity):
    """A number option of the entry."""

    _attr_mode = NumberMode.BOX
    _attr_native_step = 1

    @property
    def native_value(self) -> float:
        return float(self._current)

    async def async_set_native_value(self, value: float) -> None:
        self._store(int(value))


class SafetyMarginNumber(PowerChuteNumber):
    """Seconds added to the OS shutdown time for the runtime limit."""

    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_native_min_value = MIN_SAFETY_MARGIN
    _attr_native_max_value = MAX_SAFETY_MARGIN


class SelfTestIntervalNumber(PowerChuteNumber):
    """Days between two scheduled battery self tests."""

    _attr_native_unit_of_measurement = UnitOfTime.DAYS
    _attr_native_min_value = MIN_SELFTEST_INTERVAL_DAYS
    _attr_native_max_value = MAX_SELFTEST_INTERVAL_DAYS


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerChuteConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the number entities of the entry."""
    info: DeviceInfo = build_device_info(entry, entry.runtime_data.data)
    async_add_entities(
        [
            SafetyMarginNumber(entry, info, CONF_SAFETY_MARGIN, "safety_margin"),
            SelfTestIntervalNumber(
                entry, info, CONF_SELFTEST_INTERVAL_DAYS, "selftest_interval"
            ),
        ]
    )
