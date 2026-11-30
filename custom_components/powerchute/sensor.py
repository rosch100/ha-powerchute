"""PowerChute UPS sensors (read from the status page values)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_PORT,
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PowerChuteConfigEntry
from .client import base_url, parse_number
from .const import DOMAIN
from .coordinator import PowerChuteCoordinator

# Updates come from the coordinator only, so the entities never poll on their own.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PCSensorDescription(SensorEntityDescription):
    """Sensor description; `key` is the id suffix of the value on the status page."""

    numeric: bool = True
    # Factor from the unit shown on the status page to the unit of the sensor.
    scale: float = 1.0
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


SENSORS: tuple[PCSensorDescription, ...] = (
    PCSensorDescription(
        key="DeviceStatus",
        translation_key="ups_state",
        numeric=False,
    ),
    PCSensorDescription(
        key="InputVoltage",
        translation_key="input_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PCSensorDescription(
        key="RealPowerPct",
        translation_key="output_load",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PCSensorDescription(
        key="BatteryCharge",
        translation_key="battery_capacity",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        requires_battery=True,
    ),
    PCSensorDescription(
        key="VoltageDC",
        translation_key="battery_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        requires_battery=True,
    ),
    PCSensorDescription(
        key="RuntimeRemaining",
        translation_key="battery_runtime",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        # The status page shows minutes; the sensor reports seconds like PowerMaster+.
        scale=60,
        entity_registry_enabled_default=False,
        requires_battery=True,
    ),
)


_DIAGNOSTIC = EntityCategory.DIAGNOSTIC

# Device information (/helpabout), battery and settings values. Read-only; the
# integration never writes these values back.
SETTINGS_SENSORS: tuple[PCSensorDescription, ...] = (
    PCSensorDescription(
        key="ups_model",
        translation_key="ups_model",
        numeric=False,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="firmware",
        translation_key="firmware",
        numeric=False,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="serial",
        translation_key="serial",
        numeric=False,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="manufacture_date",
        translation_key="manufacture_date",
        numeric=False,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="battery_install_date",
        translation_key="battery_install_date",
        numeric=False,
        entity_category=_DIAGNOSTIC,
        requires_battery=True,
    ),
    PCSensorDescription(
        key="battery_status",
        translation_key="battery_status",
        numeric=False,
        requires_battery=True,
    ),
    PCSensorDescription(
        key="last_test_status",
        translation_key="last_test_status",
        numeric=False,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="sensitivity",
        translation_key="sensitivity",
        numeric=False,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="audible_alarm",
        translation_key="audible_alarm",
        numeric=False,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="high_transfer_voltage",
        translation_key="high_transfer_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="low_transfer_voltage",
        translation_key="low_transfer_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="output_load_threshold",
        translation_key="output_load_threshold",
        native_unit_of_measurement=PERCENTAGE,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="low_runtime_threshold",
        translation_key="low_runtime_threshold",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="time_on_battery_threshold",
        translation_key="time_on_battery_threshold",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        entity_category=_DIAGNOSTIC,
    ),
    PCSensorDescription(
        key="os_shutdown_countdown",
        translation_key="os_shutdown_countdown",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        entity_category=_DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerChuteConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create one sensor per value."""
    coordinator = entry.runtime_data
    host = entry.data[CONF_HOST]
    device_info = _device_info(entry, coordinator.data)
    async_add_entities(
        PowerChuteSensor(coordinator, description, host, device_info)
        for description in (*SENSORS, *SETTINGS_SENSORS)
    )


def _text_or_none(value: Any) -> str | None:
    """Return the text value; placeholders such as '---' or empty strings become None."""
    if value is None:
        return None
    text = str(value).strip()
    return text if text and text != "---" else None


def _device_info(entry: PowerChuteConfigEntry, data: dict[str, Any]) -> DeviceInfo:
    """Device page information from the UPS model reported by PowerChute."""
    host = entry.data[CONF_HOST]
    model = _text_or_none(data.get("ups_model"))
    return DeviceInfo(
        identifiers={(DOMAIN, host)},
        manufacturer="APC",
        # Same pattern as PowerMaster+: product name followed by the UPS model.
        name=f"PowerChute {model}" if model else "PowerChute",
        model=model,
        configuration_url=base_url(host, entry.data[CONF_PORT]),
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
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_has_entity_name = True
        self._attr_unique_id = f"powerchute_{host}_{description.key}"
        # Diagnostic values are disabled by default, as in the PowerMaster+ integration.
        self._attr_entity_registry_enabled_default = (
            description.entity_registry_enabled_default
            and description.entity_category is None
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
        raw = self.coordinator.data.get(self.entity_description.key)
        if self.entity_description.numeric:
            value = parse_number(raw)
            return None if value is None else value * self.entity_description.scale
        return raw
