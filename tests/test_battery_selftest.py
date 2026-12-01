"""Battery self test on the diagnostics page: start, confirm by the new date, refusals."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import aiohttp
import pytest
from custom_components.powerchute.client import (
    DIAGNOSTICS_PATH,
    PowerChuteAuthError,
    PowerChuteBusyError,
    PowerChuteClient,
    PowerChuteError,
    PowerChuteUnverifiedError,
    SelfTestResult,
)

FIXTURES = Path(__file__).parent / "fixtures"
DIAGNOSTICS_HTML = (FIXTURES / "diagnostics.html").read_text(encoding="utf-8")
NEW_DATE = "01.12.2026 10:00"
DATE_ENTRY = '<div id="SelfTestDate" class="value">Unbekannt</div>'
STATUS_ENTRY = '<div id="LastReplaceBatteryTestStatus" class="value">Unbekannt</div>'


def _page(date: str, status: str) -> str:
    """The diagnostics page as PowerChute shows it after a self test."""
    html = DIAGNOSTICS_HTML.replace(
        DATE_ENTRY, f'<div id="SelfTestDate" class="value">{date}</div>'
    )
    return html.replace(
        STATUS_ENTRY,
        f'<div id="LastReplaceBatteryTestStatus" class="value">{status}</div>',
    )


class _Response:
    def __init__(self, status: int = 200, text: str = "") -> None:
        self.status = status
        self._text = text

    async def __aenter__(self) -> _Response:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def text(self) -> str:
        return self._text


class _SelfTestSession:
    """Serves the diagnostics page; a successful POST changes the page to show a new date.

    `after_post` lets a test change what the page shows after the POST, and
    `post_error` makes the POST fail.
    """

    def __init__(
        self,
        *,
        after_html: str | None = None,
        post_error: Exception | None = None,
        post_status: int = 200,
        post_html: str = "",
    ) -> None:
        self._after_html = after_html
        self._post_error = post_error
        self._post_status = post_status
        self._post_html = post_html
        self._posted = False
        self.posts: list[dict[str, Any]] = []
        self.logoffs = 0

    def get(self, url: str, **kwargs: Any) -> _Response:
        if url.endswith("/logoff"):
            self.logoffs += 1
            return _Response(200, "")
        if url.endswith(DIAGNOSTICS_PATH):
            if self._posted and self._after_html is not None:
                return _Response(200, self._after_html)
            return _Response(200, DIAGNOSTICS_HTML)
        raise AssertionError(f"unexpected GET {url}")

    def post(self, url: str, data: Any = None, **kwargs: Any) -> _Response:
        assert url.endswith(DIAGNOSTICS_PATH), url
        self.posts.append(dict(data))
        # PowerChute stores the request even when the answer gets lost.
        self._posted = True
        if self._post_error is not None:
            raise self._post_error
        return _Response(self._post_status, self._post_html)


def _client(session: Any) -> PowerChuteClient:
    return PowerChuteClient(session, "https://pc.example:6547/", "user", "pass")


async def test_confirmed_self_test_returns_the_new_date_and_status() -> None:
    session = _SelfTestSession(after_html=_page(NEW_DATE, "Bestanden"))

    result = await _client(session).async_run_battery_selftest()

    assert result == SelfTestResult(date=NEW_DATE, status="Bestanden")
    assert session.logoffs >= 1


async def test_self_test_request_sends_the_diagnostic_choice() -> None:
    session = _SelfTestSession(after_html=_page(NEW_DATE, "Bestanden"))

    await _client(session).async_run_battery_selftest()

    (payload,) = session.posts
    assert payload["new_Diagnostic_name"] == "Diagnostic.value.selftest"
    assert payload["old_Diagnostic_name"] == "Diagnostic.value.none"
    assert payload["formtoken"] == "TOKEN"


async def test_unchanged_date_is_not_confirmed() -> None:
    session = _SelfTestSession(after_html=None)

    with pytest.raises(PowerChuteUnverifiedError, match="not confirmed"):
        await _client(session).async_run_battery_selftest()


async def test_placeholder_date_is_not_confirmed() -> None:
    session = _SelfTestSession(after_html=_page("Unbekannt", "Unbekannt"))

    with pytest.raises(PowerChuteUnverifiedError, match="not confirmed"):
        await _client(session).async_run_battery_selftest()


async def test_lost_answer_with_new_date_is_still_confirmed() -> None:
    """The request failed, but PowerChute shows the new date: the test ran."""
    session = _SelfTestSession(
        after_html=_page(NEW_DATE, "Bestanden"),
        post_error=aiohttp.ClientConnectionError("timeout"),
    )

    result = await _client(session).async_run_battery_selftest()

    assert result.date == NEW_DATE


async def test_lost_answer_without_new_date_is_unverified() -> None:
    session = _SelfTestSession(post_error=aiohttp.ClientConnectionError("timeout"))

    with pytest.raises(PowerChuteUnverifiedError, match="timeout"):
        await _client(session).async_run_battery_selftest()


async def test_http_error_on_post_is_reported_as_unverified() -> None:
    session = _SelfTestSession(post_status=500)

    with pytest.raises(PowerChuteUnverifiedError, match="HTTP 500"):
        await _client(session).async_run_battery_selftest()


async def test_busy_powerchute_answer_is_a_busy_error() -> None:
    session = _SelfTestSession(post_html="Ein anderer Benutzer ist bereits angemeldet.")

    with pytest.raises(PowerChuteBusyError):
        await _client(session).async_run_battery_selftest()


async def test_page_without_form_token_is_refused() -> None:
    html = DIAGNOSTICS_HTML.replace('name="formtoken"', 'name="nothing"')
    session = _SelfTestSession(after_html=html)
    session.get = lambda url, **kwargs: _Response(200, html)  # type: ignore[method-assign]

    with pytest.raises(PowerChuteError, match="no form token"):
        await _client(session).async_run_battery_selftest()


async def test_login_page_answer_to_the_self_test_is_an_auth_error() -> None:
    session = _SelfTestSession(post_html='<form id="loginForm"></form>')

    with pytest.raises(PowerChuteAuthError, match="login rejected"):
        await _client(session).async_run_battery_selftest()
