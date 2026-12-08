"""PowerChute UPS sensors (read from the status page values)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    CONF_HOST,
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import PowerChuteConfigEntry
from .client import parse_number
from .const import (
    options_with_defaults,
)
from .coordinator import PowerChuteCoordinator
from .desired_settings import desired_runtime_limit
from .device import device_info as build_device_info

# Updates come from the coordinator only, so the entities never poll on their own.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PCSensorDescription(SensorEntityDescription):
    """Sensor description; `key` is the id suffix of the value on the status page."""

    numeric: bool = True
    # Factor from the unit shown on the status page to the unit of the sensor.
    scale: float = 1.0
    # Calculated value from coordinator data and options; replaces `key` lookups when set.
    value_fn: Callable[[dict[str, Any], dict[str, Any]], Any] | None = None
    # Battery values are unavailable while no battery is detected.
    requires_battery: bool = False


# Below this voltage with 0 % charge the UPS has no usable battery (a 12 V battery
# rests around 12-13 V). Without a battery the status page reports 0,0 % and about 3,5 VDC.
BATTERY_MIN_VOLTAGE = 10.0


def battery_present(data: dict[str, Any]) -> bool:
    """False when the UPS reports 0 % charge and a voltage below the battery minimum."""
    charge = parse_number(data.get("BatteryCharge"))
    voltage = parse_number(data.get("VoltageDC"))
    if charge is None or voltage is None:
        return True
    return not (charge == 0 and voltage < BATTERY_MIN_VOLTAGE)


def _selftest_last_test(
    data: dict[str, Any], options: dict[str, Any]
) -> datetime | None:
    """Time of the last confirmed battery self test."""
    value = data.get("selftest_last_test")
    return None if value is None else dt_util.parse_datetime(value)


def _selftest_runtime(data: dict[str, Any], options: dict[str, Any]) -> int | None:
    """Battery runtime (seconds) that PowerChute showed right after the last self test."""
    value = data.get("selftest_runtime_seconds")
    return None if value is None else int(value)


def _recommended_runtime_limit(
    data: dict[str, Any], options: dict[str, Any]
) -> int | None:
    """Runtime limit that covers the application delay, OS shutdown and safety margin."""
    try:
        return desired_runtime_limit(data, options)
    except ValueError:
        # Not calculable yet (or the options cannot be written to PowerChute); the value
        # stays unknown and the service or the log reports the exact reason.
        return None


def _command_file_test_result(
    data: dict[str, Any], options: dict[str, Any]
) -> str | None:
    value = data.get("last_command_file_test_result")
    return value if isinstance(value, str) and value else None


def _measured_os_shutdown(
    data: dict[str, Any], options: dict[str, Any]
) -> int | None:
    value = data.get("measured_os_shutdown_seconds")
    return None if value is None else int(value)


def _command_file_test_time(
    data: dict[str, Any], options: dict[str, Any]
) -> datetime | None:
    value = data.get("last_command_file_test")
    return None if value is None else dt_util.parse_datetime(value)


SENSORS: tuple[PCSensorDescription, ...] = (
    PCSensorDescription(
        key="DeviceStatus",
        translation_key="ups_state",
        numeric=False,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="InputVoltage",
        translation_key="input_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="RealPowerPct",
        translation_key="output_load",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="BatteryCharge",
        translation_key="battery_capacity",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        requires_battery=True,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="VoltageDC",
        translation_key="battery_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        requires_battery=True,
        entity_registry_enabled_default=False,
    ),
    PCSensorDescription(
        key="RuntimeRemaining",
        translation_key="battery_runtime",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        # The status page shows minutes; the sensor reports seconds like PowerMaster+.
        scale=60,
        requires_battery=True,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="recommended_runtime_limit",
        translation_key="recommended_runtime_limit",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_recommended_runtime_limit,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="selftest_last_test",
        translation_key="battery_selftest_last_test",
        device_class=SensorDeviceClass.TIMESTAMP,
        numeric=False,
        value_fn=_selftest_last_test,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="selftest_runtime_seconds",
        translation_key="battery_selftest_runtime",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        requires_battery=True,
        value_fn=_selftest_runtime,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="last_command_file_test",
        translation_key="last_command_file_test",
        device_class=SensorDeviceClass.TIMESTAMP,
        numeric=False,
        value_fn=_command_file_test_time,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="last_command_file_test_result",
        translation_key="last_command_file_test_result",
        numeric=False,
        value_fn=_command_file_test_result,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="measured_os_shutdown_seconds",
        translation_key="measured_os_shutdown_seconds",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_measured_os_shutdown,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=True,
    ),
)


# Battery, settings and manufacture values (/helpabout and the other pages). Read-only; the
# integration never writes these values back.
SETTINGS_SENSORS: tuple[PCSensorDescription, ...] = (
    # Model, firmware and serial number are device information (see device.py); the
    # manufacture date has no field there, so it stays a normal sensor.
    PCSensorDescription(
        key="manufacture_date",
        translation_key="manufacture_date",
        numeric=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    PCSensorDescription(
        key="battery_install_date",
        translation_key="battery_install_date",
        numeric=False,
        requires_battery=True,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    PCSensorDescription(
        key="battery_status",
        translation_key="battery_status",
        numeric=False,
        requires_battery=True,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="last_test_status",
        translation_key="last_test_status",
        numeric=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="sensitivity",
        translation_key="sensitivity",
        numeric=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    PCSensorDescription(
        key="audible_alarm",
        translation_key="audible_alarm",
        numeric=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    PCSensorDescription(
        key="high_transfer_voltage",
        translation_key="high_transfer_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    PCSensorDescription(
        key="low_transfer_voltage",
        translation_key="low_transfer_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    PCSensorDescription(
        key="output_load_threshold",
        translation_key="output_load_threshold",
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    PCSensorDescription(
        key="low_runtime_threshold",
        translation_key="low_runtime_threshold",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="time_on_battery_threshold",
        translation_key="time_on_battery_threshold",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=True,
    ),
    PCSensorDescription(
        key="os_shutdown_countdown",
        translation_key="os_shutdown_countdown",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerChuteConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create one sensor per value and drop entities that are no longer offered."""
    coordinator = entry.runtime_data
    host = entry.data[CONF_HOST]
    descriptions = (*SENSORS, *SETTINGS_SENSORS)
    valid_ids = {f"powerchute_{host}_{description.key}" for description in descriptions}
    registry = er.async_get(hass)
    for registry_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (
            registry_entry.domain == "sensor"
            and registry_entry.unique_id not in valid_ids
        ):
            registry.async_remove(registry_entry.entity_id)

    device_info = build_device_info(entry, coordinator.data)
    options = options_with_defaults(entry.options)
    async_add_entities(
        PowerChuteSensor(coordinator, description, host, device_info, options)
        for description in descriptions
    )


class PowerChuteSensor(CoordinatorEntity[PowerChuteCoordinator], SensorEntity):
    """One PowerChute status value."""

    entity_description: PCSensorDescription

    def __init__(
        self,
        coordinator: PowerChuteCoordinator,
        description: PCSensorDescription,
        host: str,
        device_info: DeviceInfo,
        options: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._options = options
        self._attr_has_entity_name = True
        self._attr_unique_id = f"powerchute_{host}_{description.key}"
        # The default is set per description; see SENSORS and SETTINGS_SENSORS.
        self._attr_entity_registry_enabled_default = (
            description.entity_registry_enabled_default
        )
        self._attr_device_info = device_info

    @property
    def available(self) -> bool:
        """Battery values are unavailable while the UPS reports no battery."""
        if not super().available:
            return False
        if self.entity_description.requires_battery:
            return battery_present(self.coordinator.data)
        return True

    @property
    def native_value(self) -> Any:
        """Return the value; numeric values are parsed from German or English format."""
        if self.entity_description.value_fn is not None:
            return self.entity_description.value_fn(
                self.coordinator.data, self._options
            )
        raw = self.coordinator.data.get(self.entity_description.key)
        if self.entity_description.numeric:
            value = parse_number(raw)
            return None if value is None else value * self.entity_description.scale
        return raw
