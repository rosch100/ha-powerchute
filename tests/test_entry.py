"""Set-up of a PowerChute config entry and its sensors in Home Assistant."""

from typing import Any

import pytest
from custom_components.powerchute.client import (
    PowerChuteAuthError,
    PowerChuteClient,
    PowerChuteError,
)
from custom_components.powerchute.const import CONF_VERIFY_SSL, DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

SAMPLE_DATA: dict[str, str] = {
    "DeviceStatus": "Unbekannt, Überlastet",
    "InputVoltage": "228,0",
    "RealPowerPct": "1,0",
    "BatteryCharge": "0,0",
    "VoltageDC": "3,5",
    "RuntimeRemaining": "2",
    "ups_model": "Back-UPS XS 700U",
    "firmware": "924.Z3 .I / 01.01a (1201 - 19)",
    "serial": "EXAMPLE0000001",
    "manufacture_date": "Okt. 2017",
    "battery_install_date": "2023-04",
    "high_transfer_voltage": "300",
    "low_runtime_threshold": "180",
}

ENTRY_DATA: dict[str, Any] = {
    CONF_HOST: "pc.example",
    CONF_PORT: 6547,
    CONF_USERNAME: "admin",
    CONF_PASSWORD: "secret",
    CONF_VERIFY_SSL: False,
}


@pytest.fixture
def fake_status(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _get_data(self: PowerChuteClient) -> dict[str, str]:
        return dict(SAMPLE_DATA)

    monkeypatch.setattr(PowerChuteClient, "get_data", _get_data)


async def test_setup_creates_sensors(hass: HomeAssistant, fake_status: None) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="PowerChute", data=ENTRY_DATA)
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)

    def entity_id(key: str) -> str:
        found = registry.async_get_entity_id(
            "sensor", DOMAIN, f"powerchute_{ENTRY_DATA[CONF_HOST]}_{key}"
        )
        assert found is not None, key
        return found

    assert hass.states.get(entity_id("InputVoltage")).state == "228.0"
    assert hass.states.get(entity_id("RealPowerPct")).state == "1.0"
    # The sample has no battery (0,0 % at 3,5 VDC): battery values are unavailable.
    assert hass.states.get(entity_id("BatteryCharge")).state == "unavailable"
    # Battery runtime is enabled by default: it is the value for shutdown decisions.
    runtime_id = entity_id("RuntimeRemaining")
    assert registry.async_get(runtime_id).disabled_by is None
    assert hass.states.get(runtime_id) is not None
    assert hass.states.get(entity_id("DeviceStatus")).state == "Unbekannt, Überlastet"
    # Model, firmware and serial number are device information, not sensors.
    for key in ("ups_model", "firmware", "serial"):
        assert (
            registry.async_get_entity_id(
                "sensor", DOMAIN, f"powerchute_{ENTRY_DATA[CONF_HOST]}_{key}"
            )
            is None
        ), key
    # The manufacture date is a diagnostic value: disabled by default.
    assert registry.async_get(entity_id("manufacture_date")).disabled_by is not None

    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, ENTRY_DATA[CONF_HOST]), entry.entry_id
    )
    assert device is not None
    assert device.name == "PowerChute Back-UPS XS 700U"
    assert device.model == "Back-UPS XS 700U"
    assert device.manufacturer == "APC"
    assert device.sw_version == "924.Z3 .I / 01.01a (1201 - 19)"
    assert device.serial_number == "EXAMPLE0000001"


async def test_failed_unload_is_reported_with_reason(
    hass: HomeAssistant, fake_status: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="PowerChute", data=ENTRY_DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    async def _refuse_unload(*args: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr(hass.config_entries, "async_unload_platforms", _refuse_unload)

    assert not await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.FAILED_UNLOAD


async def test_auth_error_on_setup_starts_reauth(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _rejected(self: PowerChuteClient) -> dict[str, str]:
        raise PowerChuteAuthError("login rejected by PowerChute")

    monkeypatch.setattr(PowerChuteClient, "get_data", _rejected)
    entry = MockConfigEntry(domain=DOMAIN, title="PowerChute", data=ENTRY_DATA)
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    sources = [
        flow["context"]["source"] for flow in hass.config_entries.flow.async_progress()
    ]
    assert "reauth" in sources


async def test_unreachable_on_setup_retries(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _unreachable(self: PowerChuteClient) -> dict[str, str]:
        raise PowerChuteError("login page failed: HTTP 503")

    monkeypatch.setattr(PowerChuteClient, "get_data", _unreachable)
    entry = MockConfigEntry(domain=DOMAIN, title="PowerChute", data=ENTRY_DATA)
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
