"""Config flow: UI setup, errors, duplicates and re-authentication."""

from typing import Any

import pytest
from custom_components.powerchute.client import (
    PowerChuteAuthError,
    PowerChuteClient,
    PowerChuteError,
)
from custom_components.powerchute.const import (
    CONF_VERIFY_SSL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
)
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

USER_INPUT: dict[str, Any] = {
    CONF_HOST: "pc.example",
    CONF_PORT: 6547,
    CONF_USERNAME: "admin",
    CONF_PASSWORD: "secret",
    CONF_VERIFY_SSL: DEFAULT_VERIFY_SSL,
}


def _fail_validate(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    async def _validate(self: PowerChuteClient) -> None:
        raise error

    monkeypatch.setattr(PowerChuteClient, "async_validate", _validate)


def _succeed_validate(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _validate(self: PowerChuteClient) -> None:
        return None

    monkeypatch.setattr(PowerChuteClient, "async_validate", _validate)


async def test_user_flow_creates_entry(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _succeed_validate(monkeypatch)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "PowerChute pc.example"
    assert result["data"] == USER_INPUT


async def test_user_flow_invalid_auth(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fail_validate(monkeypatch, PowerChuteAuthError("login rejected"))
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_user_flow_cannot_connect(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fail_validate(monkeypatch, PowerChuteError("login page without token"))
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_aborts_for_configured_host(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _succeed_validate(monkeypatch)
    existing = MockConfigEntry(
        domain=DOMAIN, unique_id="pc.example", title="PowerChute", data=USER_INPUT
    )
    existing.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_with_new_password_succeeds(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _succeed_validate(monkeypatch)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="pc.example", title="PowerChute", data=USER_INPUT
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
        data=entry.data,
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-secret"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new-secret"


async def test_reconfigure_changes_settings_and_reloads(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _succeed_validate(monkeypatch)

    async def _no_data(self: PowerChuteClient) -> dict[str, str]:
        return {}

    monkeypatch.setattr(PowerChuteClient, "get_data", _no_data)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="pc.example", title="PowerChute", data=USER_INPUT
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    changed = {**USER_INPUT, CONF_HOST: "pc2.example", CONF_VERIFY_SSL: False}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], changed)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == "pc2.example"
    assert entry.data[CONF_VERIFY_SSL] is False
    assert entry.unique_id == "pc2.example"


async def test_reconfigure_shows_errors_for_rejected_login(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fail_validate(monkeypatch, PowerChuteAuthError("login rejected"))
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="pc.example", title="PowerChute", data=USER_INPUT
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_PASSWORD: "wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data[CONF_PASSWORD] == "secret"


async def test_reconfigure_to_host_of_other_entry_aborts(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _succeed_validate(monkeypatch)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="pc.example", title="PowerChute", data=USER_INPUT
    )
    entry.add_to_hass(hass)
    other = MockConfigEntry(
        domain=DOMAIN,
        unique_id="pc2.example",
        title="PowerChute 2",
        data={**USER_INPUT, CONF_HOST: "pc2.example"},
    )
    other.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: "pc2.example"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
