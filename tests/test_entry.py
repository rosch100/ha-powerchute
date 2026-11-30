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
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

SAMPLE_DATA: dict[str, str] = {
    "DeviceStatus": "Unbekannt, Überlastet",
    "InputVoltage": "228,0",
    "RealPowerPct": "1,0",
    "BatteryCharge": "0,0",
    "VoltageDC": "3,5",
    "RuntimeRemaining": "0",
    "ups_model": "Back-UPS XS 700U",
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

    assert hass.states.get("sensor.powerchute_input_voltage").state == "228.0"
    assert hass.states.get("sensor.powerchute_output_load").state == "1.0"
    assert hass.states.get("sensor.powerchute_battery_capacity").state == "0.0"
    assert hass.states.get("sensor.powerchute_battery_runtime").state == "0.0"
    assert (
        hass.states.get("sensor.powerchute_ups_state").state == "Unbekannt, Überlastet"
    )
    # Diagnostic values are disabled by default: registered, but without a state.
    registry = er.async_get(hass)
    model = registry.async_get("sensor.powerchute_ups_model")
    assert model is not None
    assert model.disabled_by is not None
    assert hass.states.get("sensor.powerchute_ups_model") is None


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
