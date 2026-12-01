"""Tests for writing the shutdown settings (fake PowerChute, no network)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from custom_components.powerchute.client import (
    PowerChuteAuthError,
    PowerChuteBusyError,
    PowerChuteClient,
    PowerChuteError,
)
from custom_components.powerchute.shutdown_settings_form import ShutdownValues

FIXTURES = Path(__file__).parent / "fixtures"
SHUTDOWN_HTML = (FIXTURES / "shutdownsettings.html").read_text(encoding="utf-8")
STATUS_HTML = (FIXTURES / "status.html").read_text(encoding="utf-8")
LOGON_HTML = (
    '<form name="loginForm" id="loginForm" method="post" action="j_security_check">'
    '<input type="hidden" name="formtoken" value="abc123"/>'
    '<input type="hidden" name="formtokenid" value="/logon_formtoken"/></form>'
)


class _Response:
    def __init__(self, status: int, text: str = "") -> None:
        self.status = status
        self._text = text

    async def __aenter__(self) -> _Response:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def text(self) -> str:
        return self._text


class FakeShutdownPage:
    """Simulates the login, the shutdown settings form and the logoff."""

    def __init__(
        self,
        ignore_post: bool = False,
        post_status: int = 200,
        post_text: str = "",
    ) -> None:
        self.ignore_post = ignore_post
        self.post_status = post_status
        self.post_text = post_text
        self.logged_in = False
        self.logoffs = 0
        self.applied: list[tuple[str, str]] | None = None
        self.posts: list[list[tuple[str, str]]] = []

    def get(self, url: str, **kwargs: Any) -> _Response:
        if url.endswith("/logon"):
            return _Response(200, LOGON_HTML)
        if url.endswith("/logoff"):
            self.logoffs += 1
            self.logged_in = False
            return _Response(200, LOGON_HTML)
        if not self.logged_in:
            return _Response(200, LOGON_HTML)
        if url.endswith("/status"):
            return _Response(200, STATUS_HTML)
        if url.endswith("/shutdownsettings"):
            if self.applied is None:
                return _Response(200, SHUTDOWN_HTML)
            hidden = "".join(
                f'<input type="hidden" name="{name}" value="{value}"/>'
                for name, value in self.applied
            )
            return _Response(200, f'<form id="formpageform">{hidden}</form>')
        raise AssertionError(f"unexpected GET {url}")

    def post(self, url: str, data: Any = None, **kwargs: Any) -> _Response:
        if url.endswith("j_security_check"):
            self.logged_in = True
            return _Response(302, "")
        assert url.endswith("/shutdownsettings")
        self.posts.append(list(data))
        if self.post_status != 200:
            return _Response(self.post_status, "")
        if not self.ignore_post:
            self.applied = list(data)
        return _Response(200, self.post_text)


def _values(**changes: object) -> ShutdownValues:
    base: dict[str, object] = {
        "mode": "run_limit",
        "time_on_battery": 300,
        "runtime_limit": 360,
        "shutdown_type": "0",
        "turn_off_ups": True,
        "os_shutdown_seconds": 180,
        "command_file": "host-shutdown.cmd",
        "application_delay_seconds": 0,
    }
    base.update(changes)
    return ShutdownValues(**base)  # type: ignore[arg-type]


def _client(fake: FakeShutdownPage) -> PowerChuteClient:
    return PowerChuteClient(fake, "https://pc.example:6547/", "user", "pass")  # type: ignore[arg-type]


async def test_apply_stores_values_and_logs_off() -> None:
    fake = FakeShutdownPage()

    await _client(fake).async_apply_shutdown_settings(_values())

    assert fake.posts, "the form was not submitted"
    assert ("turnOffCountdownSetting", "180") in fake.applied
    assert ("cmdfile_select", "host-shutdown.cmd") in fake.applied
    assert ("value_LowRuntimeThreshold", "360") in fake.applied
    assert fake.logoffs >= 1


async def test_apply_removes_checkbox_when_disabled() -> None:
    fake = FakeShutdownPage()

    await _client(fake).async_apply_shutdown_settings(_values(turn_off_ups=False))

    assert fake.applied is not None
    assert all(name != "enableShutdownUPSCheckBox" for name, _ in fake.applied)


async def test_apply_reports_value_not_stored() -> None:
    fake = FakeShutdownPage(ignore_post=True)

    with pytest.raises(PowerChuteError, match="did not store"):
        await _client(fake).async_apply_shutdown_settings(_values())

    assert fake.logoffs >= 1


async def test_apply_reports_checkbox_not_stored() -> None:
    fake = FakeShutdownPage()
    original = fake.post

    def post_keeping_checkbox(url: str, data: Any = None, **kwargs: Any) -> _Response:
        # Page keeps the checkbox although it was disabled.
        response = original(url, data=data, **kwargs)
        if fake.applied is not None:
            fake.applied = list(fake.applied) + [("enableShutdownUPSCheckBox", "on")]
        return response

    fake.post = post_keeping_checkbox  # type: ignore[method-assign]

    with pytest.raises(PowerChuteError, match="enableShutdownUPSCheckBox"):
        await _client(fake).async_apply_shutdown_settings(_values(turn_off_ups=False))


async def test_apply_reports_busy_after_submit() -> None:
    fake = FakeShutdownPage(
        post_text="Die Anmeldung konnte nicht erfolgen, da der Benutzer bereits angemeldet ist."
    )

    with pytest.raises(PowerChuteBusyError):
        await _client(fake).async_apply_shutdown_settings(_values())

    assert fake.logoffs >= 1


async def test_apply_reports_login_page_after_submit() -> None:
    fake = FakeShutdownPage(post_text=LOGON_HTML)

    with pytest.raises(PowerChuteAuthError):
        await _client(fake).async_apply_shutdown_settings(_values())


async def test_apply_reports_http_error_and_logs_off() -> None:
    fake = FakeShutdownPage(post_status=500)

    with pytest.raises(PowerChuteError, match="HTTP 500"):
        await _client(fake).async_apply_shutdown_settings(_values())

    assert fake.logoffs >= 1
