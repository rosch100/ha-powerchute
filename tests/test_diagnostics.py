"""Diagnostics download: settings and values, with sensitive data redacted."""

from typing import Any

import pytest
from custom_components.powerchute.client import PowerChuteClient
from custom_components.powerchute.const import CONF_VERIFY_SSL, DOMAIN
from custom_components.powerchute.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

ENTRY_DATA: dict[str, Any] = {
    CONF_HOST: "pc.example",
    CONF_PORT: 6547,
    CONF_USERNAME: "admin",
    CONF_PASSWORD: "secret",
    CONF_VERIFY_SSL: False,
}
VALUES: dict[str, str] = {"InputVoltage": "228,0", "serial": "EXAMPLE0000001"}


async def test_diagnostics_redact_login_and_serial(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _get_data(self: PowerChuteClient) -> dict[str, str]:
        return dict(VALUES)

    monkeypatch.setattr(PowerChuteClient, "get_data", _get_data)
    entry = MockConfigEntry(domain=DOMAIN, title="PowerChute", data=ENTRY_DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["entry"][CONF_PASSWORD] == "**REDACTED**"
    assert result["entry"][CONF_USERNAME] == "**REDACTED**"
    assert result["entry"][CONF_HOST] == "**REDACTED**"
    assert result["entry"][CONF_VERIFY_SSL] is False
    assert result["values"]["serial"] == "**REDACTED**"
    assert result["values"]["InputVoltage"] == "228,0"
    assert result["last_update_success"] is True
