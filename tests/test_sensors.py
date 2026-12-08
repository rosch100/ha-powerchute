"""Sensor descriptions and value mapping for PowerChute."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from custom_components.powerchute.const import DOMAIN, options_with_defaults
from custom_components.powerchute.device import device_info as _device_info
from custom_components.powerchute.sensor import (
    SENSORS,
    SETTINGS_SENSORS,
    PowerChuteSensor,
    battery_present,
)
from homeassistant.const import CONF_HOST, CONF_PORT, EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo

COMPONENT = Path(__file__).parent.parent / "custom_components" / "powerchute"
DEVICE = DeviceInfo(identifiers={(DOMAIN, "pc.example")}, name="PowerChute")
ALL_SENSORS = (*SENSORS, *SETTINGS_SENSORS)


def _sensor(key: str, data: dict[str, str]) -> PowerChuteSensor:
    description = next(d for d in ALL_SENSORS if d.key == key)
    coordinator = MagicMock()
    coordinator.data = data
    return PowerChuteSensor(
        coordinator, description, "pc.example", DEVICE, options_with_defaults({})
    )


def test_numeric_value_is_parsed_from_german_format() -> None:
    assert _sensor("InputVoltage", {"InputVoltage": "228,0"}).native_value == 228.0


def test_text_value_is_returned_unchanged() -> None:
    sensor = _sensor("DeviceStatus", {"DeviceStatus": "Unbekannt, Überlastet"})

    assert sensor.native_value == "Unbekannt, Überlastet"


def test_empty_text_value_is_kept_as_read() -> None:
    assert _sensor("battery_status", {"battery_status": ""}).native_value == ""


def test_missing_value_is_none() -> None:
    assert _sensor("InputVoltage", {}).native_value is None


def test_diagnostic_sensors_are_disabled_by_default() -> None:
    diagnostic = [
        d
        for d in SETTINGS_SENSORS
        if d.entity_category is EntityCategory.DIAGNOSTIC
        and d.key not in ENABLED_BY_DEFAULT
    ]
    assert diagnostic
    for description in diagnostic:
        sensor = _sensor(description.key, {})
        assert sensor._attr_entity_registry_enabled_default is False


def test_battery_runtime_is_reported_in_seconds() -> None:
    sensor = _sensor("RuntimeRemaining", {"RuntimeRemaining": "2"})

    assert sensor.native_value == 120.0
    assert sensor.entity_description.native_unit_of_measurement == "s"


# Enabled by default: the values that matter for shutdown decisions and battery checks.
# All other sensors are disabled by default.
ENABLED_BY_DEFAULT = {
    "DeviceStatus",
    "InputVoltage",
    "RealPowerPct",
    "BatteryCharge",
    "RuntimeRemaining",
    "battery_status",
    "selftest_last_test",
    "selftest_runtime_seconds",
    "last_command_file_test",
    "last_command_file_test_result",
    "last_test_status",
    "recommended_runtime_limit",
    "low_runtime_threshold",
    "os_shutdown_countdown",
    "time_on_battery_threshold",
    "measured_os_shutdown_seconds",
}


def test_only_the_listed_sensors_are_enabled_by_default() -> None:
    for description in (*SENSORS, *SETTINGS_SENSORS):
        enabled = _sensor(description.key, {})._attr_entity_registry_enabled_default
        assert enabled is (description.key in ENABLED_BY_DEFAULT), description.key


@pytest.mark.parametrize(
    ("model", "name", "expected_model"),
    [
        ("Back-UPS XS 700U", "PowerChute Back-UPS XS 700U", "Back-UPS XS 700U"),
        ("---", "PowerChute", None),
        ("", "PowerChute", None),
    ],
)
def test_device_name_uses_model_and_ignores_placeholders(
    model: str, name: str, expected_model: str | None
) -> None:
    entry = MagicMock()
    entry.data = {CONF_HOST: "pc.example", CONF_PORT: 6547}

    device = _device_info(entry, {"ups_model": model})

    assert device.name == name
    assert device.model == expected_model


@pytest.mark.parametrize(
    ("firmware", "serial", "expected_sw", "expected_serial"),
    [
        (
            "924.Z3 .I / 01.01a",
            "EXAMPLE0000001",
            "924.Z3 .I / 01.01a",
            "EXAMPLE0000001",
        ),
        ("---", "", None, None),
        (None, None, None, None),
    ],
)
def test_firmware_and_serial_are_device_information(
    firmware: str | None,
    serial: str | None,
    expected_sw: str | None,
    expected_serial: str | None,
) -> None:
    entry = MagicMock()
    entry.data = {CONF_HOST: "pc.example", CONF_PORT: 6547}

    device = _device_info(entry, {"firmware": firmware, "serial": serial})

    assert device.sw_version == expected_sw
    assert device.serial_number == expected_serial


def test_firmware_serial_and_model_are_not_sensors() -> None:
    keys = {description.key for description in ALL_SENSORS}
    for removed in ("ups_model", "firmware", "serial"):
        assert removed not in keys
    assert "manufacture_date" in keys


def test_sensor_keys_are_unique() -> None:
    keys = [d.key for d in ALL_SENSORS]

    assert len(keys) == len(set(keys))


@pytest.mark.parametrize("language", ["strings.json", "translations/en.json"])
def test_every_sensor_has_a_name_in_english(language: str) -> None:
    names = json.loads((COMPONENT / language).read_text(encoding="utf-8"))["entity"][
        "sensor"
    ]
    for description in ALL_SENSORS:
        assert names[description.translation_key]["name"]


def test_every_sensor_has_a_german_name() -> None:
    names = json.loads((COMPONENT / "translations/de.json").read_text("utf-8"))
    names = names["entity"]["sensor"]
    for description in ALL_SENSORS:
        assert names[description.translation_key]["name"]


NO_BATTERY = {"BatteryCharge": "0,0", "VoltageDC": "3,5", "RuntimeRemaining": "0"}
WITH_BATTERY = {"BatteryCharge": "87,0", "VoltageDC": "13,2", "RuntimeRemaining": "25"}


@pytest.mark.parametrize("key", ["BatteryCharge", "VoltageDC", "RuntimeRemaining"])
def test_battery_values_are_unavailable_without_battery(key: str) -> None:
    assert _sensor(key, NO_BATTERY).available is False


@pytest.mark.parametrize("key", ["BatteryCharge", "VoltageDC", "RuntimeRemaining"])
def test_battery_values_are_available_with_battery(key: str) -> None:
    assert _sensor(key, WITH_BATTERY).available is True


def test_battery_detection_uses_charge_and_voltage_together() -> None:
    # Empty but measurable voltage is still a battery; 0 % alone is not enough.
    assert battery_present({"BatteryCharge": "0,0", "VoltageDC": "11,8"}) is True
    assert battery_present({"BatteryCharge": "40,0", "VoltageDC": "3,5"}) is True
    assert battery_present({"BatteryCharge": "0,0", "VoltageDC": "3,5"}) is False


def test_battery_detection_without_readings_keeps_values() -> None:
    assert battery_present({}) is True


def test_status_values_stay_available_without_battery() -> None:
    assert _sensor("InputVoltage", NO_BATTERY).available is True


def test_sensor_is_unavailable_when_last_update_failed() -> None:
    description = next(d for d in ALL_SENSORS if d.key == "InputVoltage")
    coordinator = MagicMock()
    coordinator.data = {"InputVoltage": "228,0"}
    coordinator.last_update_success = False
    sensor = PowerChuteSensor(
        coordinator, description, "pc.example", DEVICE, options_with_defaults({})
    )

    assert sensor.available is False
