"""Command file test (the "Test" button of the shutdown page) and its Home Assistant button."""

from __future__ import annotations

from typing import Any

import pytest
from custom_components.powerchute.client import (
    PowerChuteClient,
    PowerChuteError,
)
from custom_components.powerchute.const import CONF_VERIFY_SSL, DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

LOGON_HTML = (
    '<form name="loginForm" id="loginForm" method="post" action="j_security_check">'
    '<input type="hidden" name="formtoken" value="abc123"/>'
    '<input type="hidden" name="formtokenid" value="/logon_formtoken"/></form>'
)
STATUS_HTML = "<html><body>status</body></html>"


def _shutdown_page(selected: str = "host-shutdown.cmd", with_token: bool = True) -> str:
    token = (
        '<input type="hidden" name="formtoken" value="T1"/>'
        '<input type="hidden" name="formtokenid" value="I1"/>'
        if with_token
        else ""
    )
    return (
        f"<form>{token}"
        '<select name="cmdfile_select">'
        f'<option value="NONE">Keine Auswahl</option>'
        f'<option value="{selected}" selected="selected">{selected}</option>'
        "</select></form>"
    )


class _Response:
    def __init__(self, status: int, text: str = "", payload: Any = None) -> None:
        self.status = status
        self._text = text
        self._payload = payload

    async def __aenter__(self) -> _Response:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def text(self) -> str:
        return self._text

    async def json(self, content_type: Any = None) -> Any:
        return self._payload


class FakeCommandFileTest:
    """Login, shutdown settings page, command file test and logoff."""

    def __init__(
        self,
        page: str | None = None,
        status: int = 200,
        payload: Any = None,
        logoff_status: int = 200,
    ) -> None:
        self.page = page if page is not None else _shutdown_page()
        self.status = status
        self.logoff_status = logoff_status
        self.payload = (
            payload if payload is not None else {"cmdfile": "host-shutdown.cmd"}
        )
        self.logged_in = False
        self.logoffs = 0
        self.tests: list[dict[str, Any]] = []

    def get(self, url: str, **kwargs: Any) -> _Response:
        if url.endswith("/logon"):
            return _Response(200, LOGON_HTML)
        if url.endswith("/logoff"):
            self.logoffs += 1
            self.logged_in = False
            return _Response(self.logoff_status, LOGON_HTML)
        if not self.logged_in:
            return _Response(200, LOGON_HTML)
        if url.endswith("/status"):
            return _Response(200, STATUS_HTML)
        if url.endswith("/shutdownsettings"):
            return _Response(200, self.page)
        raise AssertionError(f"unexpected GET {url}")

    def post(self, url: str, data: Any = None, **kwargs: Any) -> _Response:
        if url.endswith("j_security_check"):
            self.logged_in = True
            return _Response(302, "")
        assert url.endswith("ajaxsdcmdfiletest"), url
        self.tests.append(dict(data))
        return _Response(self.status, payload=self.payload)


def _client(fake: FakeCommandFileTest) -> PowerChuteClient:
    return PowerChuteClient(fake, "https://pc.example:6547/", "user", "pass")  # type: ignore[arg-type]


async def test_test_posts_selected_command_file_with_token() -> None:
    fake = FakeCommandFileTest()

    reported = await _client(fake).async_run_command_file_test()

    assert reported == "host-shutdown.cmd"
    assert fake.tests == [
        {"cmdfile_select": "host-shutdown.cmd", "formtoken": "T1", "formtokenid": "I1"}
    ]
    assert fake.logoffs >= 1


async def test_test_refuses_when_no_command_file_selected() -> None:
    fake = FakeCommandFileTest(page=_shutdown_page(selected="NONE"))

    with pytest.raises(PowerChuteError, match="no command file is selected"):
        await _client(fake).async_run_command_file_test()
    assert fake.tests == []
    assert fake.logoffs >= 1


async def test_test_refuses_page_without_token() -> None:
    fake = FakeCommandFileTest(page=_shutdown_page(with_token=False))

    with pytest.raises(PowerChuteError, match="no form token"):
        await _client(fake).async_run_command_file_test()
    assert fake.tests == []


async def test_test_reports_http_error() -> None:
    fake = FakeCommandFileTest(status=500)

    with pytest.raises(PowerChuteError, match="HTTP 500"):
        await _client(fake).async_run_command_file_test()
    assert fake.logoffs >= 1


async def test_test_reports_missing_result() -> None:
    fake = FakeCommandFileTest(payload={"other": 1})

    with pytest.raises(PowerChuteError, match="no result"):
        await _client(fake).async_run_command_file_test()


async def test_test_reports_non_object_result() -> None:
    fake = FakeCommandFileTest(payload=["not", "an", "object"])

    with pytest.raises(PowerChuteError, match="no result"):
        await _client(fake).async_run_command_file_test()


async def test_button_is_disabled_by_default_and_runs_the_test(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    async def _run(self: PowerChuteClient) -> str:
        calls.append("run")
        return "host-shutdown.cmd"

    async def _get_data(self: PowerChuteClient) -> dict[str, str]:
        return {"os_shutdown_delay": "0"}

    monkeypatch.setattr(PowerChuteClient, "async_run_command_file_test", _run)
    monkeypatch.setattr(PowerChuteClient, "get_data", _get_data)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PowerChute",
        data={
            CONF_HOST: "pc.example",
            CONF_PORT: 6547,
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "secret",
            CONF_VERIFY_SSL: False,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    registry = er.async_get(hass)
    entity = registry.async_get_entity_id(
        "button", DOMAIN, f"powerchute_{entry.data[CONF_HOST]}_run_command_file_test"
    )
    assert entity is not None
    assert registry.async_get(entity).disabled_by is not None

    registry.async_update_entity(entity, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "button", "press", {"entity_id": entity}, blocking=True
    )
    assert calls == ["run"]


async def test_button_reports_failed_test(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _refuse(self: PowerChuteClient) -> str:
        raise PowerChuteError("no command file is selected in PowerChute")

    async def _get_data(self: PowerChuteClient) -> dict[str, str]:
        return {"os_shutdown_delay": "0"}

    monkeypatch.setattr(PowerChuteClient, "async_run_command_file_test", _refuse)
    monkeypatch.setattr(PowerChuteClient, "get_data", _get_data)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PowerChute",
        data={
            CONF_HOST: "pc.example",
            CONF_PORT: 6547,
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "secret",
            CONF_VERIFY_SSL: False,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    entity = registry.async_get_entity_id(
        "button", DOMAIN, f"powerchute_{entry.data[CONF_HOST]}_run_command_file_test"
    )
    assert entity is not None
    registry.async_update_entity(entity, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    with pytest.raises(HomeAssistantError, match="Command file test failed"):
        await hass.services.async_call(
            "button", "press", {"entity_id": entity}, blocking=True
        )


async def test_failed_logoff_keeps_the_successful_test_result() -> None:
    fake = FakeCommandFileTest(logoff_status=500)
    reported = await _client(fake).async_run_command_file_test()
    assert reported == "host-shutdown.cmd"


async def test_failed_logoff_does_not_hide_the_failed_test() -> None:
    fake = FakeCommandFileTest(status=500, logoff_status=500)
    with pytest.raises(PowerChuteError, match="command file test failed"):
        await _client(fake).async_run_command_file_test()
