"""Limits of the runtime limit, failures on the write and command paths, one session at a time."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from custom_components.powerchute.client import (
    BATTERYMANAGEMENT_PATH,
    DIAGNOSTICS_PATH,
    HELPABOUT_PATH,
    SHUTDOWNSETTINGS_PATH,
    STATUS_PATH,
    UPSPOWERSETTINGS_PATH,
    PowerChuteClient,
    PowerChuteError,
    PowerChuteUnverifiedError,
)
from custom_components.powerchute.shutdown_recommendation import (
    recommended_runtime_limit,
)
from custom_components.powerchute.shutdown_settings_form import ShutdownValues
from homeassistant.exceptions import ServiceValidationError

FIXTURES = Path(__file__).parent / "fixtures"
LOGON_HTML = (
    '<form name="loginForm" id="loginForm" method="post" action="j_security_check">'
    '<input type="hidden" name="formtoken" value="abc123"/>'
    '<input type="hidden" name="formtokenid" value="/logon_formtoken"/></form>'
)
SHUTDOWN_HTML = (FIXTURES / "shutdownsettings.html").read_text(encoding="utf-8")
# Minimal shutdown page with a selected command file, as needed by the command file test.
COMMAND_PAGE = (
    '<form id="formpageform">'
    '<input type="hidden" name="formtoken" value="T1"/>'
    '<input type="hidden" name="formtokenid" value="I1"/>'
    '<select name="cmdfile_select">'
    '<option value="NONE">Keine Auswahl</option>'
    '<option value="host-shutdown.cmd" selected="selected">host-shutdown.cmd</option>'
    "</select></form>"
)
PAGE_FIXTURES: dict[str, str] = {
    STATUS_PATH: "status.html",
    HELPABOUT_PATH: "helpabout.html",
    BATTERYMANAGEMENT_PATH: "batterymanagement.html",
    UPSPOWERSETTINGS_PATH: "upspowersettings.html",
    SHUTDOWNSETTINGS_PATH: "shutdownsettings.html",
    DIAGNOSTICS_PATH: "diagnostics.html",
}


def _values() -> ShutdownValues:
    return ShutdownValues(
        mode="run_limit",
        time_on_battery=300,
        runtime_limit=360,
        shutdown_type="0",
        turn_off_ups=True,
        os_shutdown_seconds=180,
        command_file="host-shutdown.cmd",
        application_delay_seconds=0,
    )


def test_runtime_limit_below_the_page_minimum_is_refused() -> None:
    # 0 s delay + 60 s OS shutdown + 0 s margin = 60 s; the page accepts 120 s at least.
    with pytest.raises(ValueError, match="below the minimum"):
        recommended_runtime_limit(0, 60, 0)


def test_negative_application_delay_is_refused() -> None:
    with pytest.raises(ValueError, match="must not be negative"):
        recommended_runtime_limit(-10, 180, 180)


def test_shutdown_values_refuse_runtime_limit_below_minimum() -> None:
    with pytest.raises(ValueError, match="runtime limit out of range"):
        ShutdownValues(
            mode="run_limit",
            time_on_battery=300,
            runtime_limit=100,
            shutdown_type="0",
            turn_off_ups=True,
            os_shutdown_seconds=60,
            command_file="host-shutdown.cmd",
            application_delay_seconds=0,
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
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _CommandSession:
    """Login works, the shutdown page is read, the command file test fails."""

    def __init__(self, post_error: Exception | None, payload: Any = None) -> None:
        self._post_error = post_error
        self._payload = payload
        self.logoffs = 0

    def get(self, url: str, **kwargs: Any) -> _Response:
        if url.endswith("/logoff"):
            self.logoffs += 1
            return _Response(200, LOGON_HTML)
        if url.endswith("/shutdownsettings"):
            return _Response(200, COMMAND_PAGE)
        return _Response(200, LOGON_HTML)

    def post(self, url: str, data: Any = None, **kwargs: Any) -> _Response:
        if url.endswith("j_security_check"):
            return _Response(302, "")
        if self._post_error is not None:
            raise self._post_error
        return _Response(200, payload=self._payload)


class _ApplySession(_CommandSession):
    """Shutdown page is readable; the write, its answer or the read-back fails.

    With `stored=True` the device keeps the submitted values, as it does when only the
    answer to the write is lost.
    """

    def __init__(
        self,
        post_error: Exception | None = None,
        read_back_error: Exception | None = None,
        stored: bool = False,
    ) -> None:
        super().__init__(post_error)
        self._read_back_error = read_back_error
        self._stored = stored
        self._submitted: list[tuple[str, str]] | None = None

    def get(self, url: str, **kwargs: Any) -> _Response:
        if url.endswith(SHUTDOWNSETTINGS_PATH) and self._submitted is not None:
            if self._read_back_error is not None:
                raise self._read_back_error
            if self._stored:
                hidden = "".join(
                    f'<input type="hidden" name="{name}" value="{value}"/>'
                    for name, value in self._submitted
                )
                return _Response(200, f'<form id="formpageform">{hidden}</form>')
        if url.endswith("/shutdownsettings"):
            return _Response(200, SHUTDOWN_HTML)
        return super().get(url, **kwargs)

    def post(self, url: str, data: Any = None, **kwargs: Any) -> _Response:
        if url.endswith("/shutdownsettings"):
            self._submitted = list(data)
            if self._post_error is not None:
                raise self._post_error
            return _Response(200, "")
        return super().post(url, data=data, **kwargs)


def _client(session: Any) -> PowerChuteClient:
    return PowerChuteClient(session, "https://pc.example:6547/", "user", "pass")


async def test_apply_rejects_path_like_command_file() -> None:
    session = _ApplySession()
    values = ShutdownValues(
        mode="run_limit",
        time_on_battery=300,
        runtime_limit=360,
        shutdown_type="0",
        turn_off_ups=True,
        os_shutdown_seconds=180,
        command_file="../evil.cmd",
        application_delay_seconds=0,
    )

    with pytest.raises(ServiceValidationError, match="plain file name"):
        await _client(session).async_apply_shutdown_settings(values)
    assert session._submitted is None


async def test_command_test_rejects_path_like_selected_file() -> None:
    page = (
        '<form id="formpageform">'
        '<input type="hidden" name="formtoken" value="T1"/>'
        '<input type="hidden" name="formtokenid" value="I1"/>'
        '<select name="cmdfile_select">'
        '<option value="../evil.cmd" selected="selected">evil</option>'
        "</select></form>"
    )

    class _PathSession(_CommandSession):
        def get(self, url: str, **kwargs: Any) -> _Response:
            if url.endswith("/shutdownsettings"):
                return _Response(200, page)
            return super().get(url, **kwargs)

        def post(self, url: str, data: Any = None, **kwargs: Any) -> _Response:
            if url.endswith("ajaxsdcmdfiletest"):
                raise AssertionError("command file test must not be posted")
            return super().post(url, data=data, **kwargs)

    session = _PathSession(post_error=None)

    with pytest.raises(ServiceValidationError, match="plain file name"):
        await _client(session).async_run_command_file_test()


async def test_command_test_connection_error_says_the_command_may_have_run() -> None:
    session = _CommandSession(
        post_error=aiohttp.ClientConnectionError("connection reset")
    )

    with pytest.raises(PowerChuteError, match="may have run"):
        await _client(session).async_run_command_file_test()
    assert session.logoffs >= 1


async def test_command_test_invalid_json_is_a_powerchute_error() -> None:
    session = _CommandSession(
        post_error=None,
        payload=json.JSONDecodeError("Expecting value", "<html>", 0),
    )

    with pytest.raises(PowerChuteError, match="no valid JSON"):
        await _client(session).async_run_command_file_test()
    assert session.logoffs >= 1


async def test_settings_without_answer_and_not_stored_are_refused() -> None:
    session = _ApplySession(post_error=aiohttp.ClientConnectionError("timeout"))

    with pytest.raises(PowerChuteError, match="did not accept.*timeout") as err:
        await _client(session).async_apply_shutdown_settings(_values())
    assert not isinstance(err.value, PowerChuteUnverifiedError)
    assert session.logoffs >= 1


async def test_settings_stored_without_answer_are_unverified() -> None:
    session = _ApplySession(
        post_error=aiohttp.ClientConnectionError("timeout"), stored=True
    )

    with pytest.raises(PowerChuteUnverifiedError, match="stored values match"):
        await _client(session).async_apply_shutdown_settings(_values())
    assert session.logoffs >= 1


async def test_settings_that_cannot_be_read_back_are_unverified() -> None:
    session = _ApplySession(
        read_back_error=aiohttp.ClientConnectionError("connection reset")
    )

    with pytest.raises(PowerChuteUnverifiedError, match="reading them back failed"):
        await _client(session).async_apply_shutdown_settings(_values())
    assert session.logoffs >= 1


class _UnreachableDevice:
    def get(self, url: str, **kwargs: Any) -> _Response:
        raise aiohttp.ClientConnectionError("no route to host")


async def test_unreachable_device_is_a_powerchute_error() -> None:
    with pytest.raises(PowerChuteError, match="not reachable"):
        await _client(_UnreachableDevice()).get_data()


class _Tracker:
    """Counts the HTTP exchanges that are open at the same time."""

    def __init__(self) -> None:
        self.open = 0
        self.max_open = 0


class _TrackedResponse:
    def __init__(self, inner: _Response, tracker: _Tracker) -> None:
        self._inner = inner
        self._tracker = tracker

    @property
    def status(self) -> int:
        return self._inner.status

    async def __aenter__(self) -> _TrackedResponse:
        await asyncio.sleep(0)
        self._tracker.open += 1
        self._tracker.max_open = max(self._tracker.max_open, self._tracker.open)
        return self

    async def __aexit__(self, *exc: object) -> None:
        self._tracker.open -= 1

    async def text(self) -> str:
        # Yield while the response is open, so an unlocked client would overlap here.
        await asyncio.sleep(0)
        return await self._inner.text()

    async def json(self, content_type: Any = None) -> Any:
        await asyncio.sleep(0)
        return await self._inner.json(content_type)


class _OneSessionDevice:
    """Serves the fixture pages and the command file test; counts overlapping requests."""

    def __init__(self) -> None:
        self.tracker = _Tracker()

    def get(self, url: str, **kwargs: Any) -> _TrackedResponse:
        if url.endswith("/logoff"):
            return _TrackedResponse(_Response(200, LOGON_HTML), self.tracker)
        if url.endswith(SHUTDOWNSETTINGS_PATH):
            return _TrackedResponse(_Response(200, COMMAND_PAGE), self.tracker)
        for path, name in PAGE_FIXTURES.items():
            if url.endswith(path):
                text = (FIXTURES / name).read_text(encoding="utf-8")
                return _TrackedResponse(_Response(200, text), self.tracker)
        raise AssertionError(f"unexpected GET {url}")

    def post(self, url: str, data: Any = None, **kwargs: Any) -> _TrackedResponse:
        assert url.endswith("ajaxsdcmdfiletest"), url
        inner = _Response(200, payload={"cmdfile": "host-shutdown.cmd"})
        return _TrackedResponse(inner, self.tracker)


async def test_poll_and_command_test_never_overlap_on_one_session() -> None:
    """PowerChute allows one web session; overlapping requests would log each other out."""
    device = _OneSessionDevice()
    client = _client(device)

    results = await asyncio.gather(
        client.get_data(), client.async_run_command_file_test()
    )

    assert results[1] == "host-shutdown.cmd"
    assert device.tracker.max_open == 1
