"""PowerChute Serial Shutdown client: form login and read-only web UI pages.

Logs in the same way as the PowerChute web UI (form login with a token) and reads
the values of the status and information pages. No write requests are sent.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Final

import aiohttp

from .pages import (
    BATTERYMANAGEMENT_PATH,
    DIAGNOSTICS_PATH,
    HELPABOUT_PATH,
    SHUTDOWNSETTINGS_FIELDS,
    SHUTDOWNSETTINGS_PATH,
    UPSPOWERSETTINGS_FIELDS,
    UPSPOWERSETTINGS_PATH,
    batterymanagement_values,
    diagnostics_values,
    fields_from,
    helpabout_values,
    parse_page,
)

STATUS_PATH: Final = "status"
LOGON_PATH: Final = "logon"
LOGOFF_PATH: Final = "logoff"
VALUE_PREFIX: Final = "value_"
LOGIN_FORM_ID: Final = "loginForm"
# PowerChute allows one logged-in user at a time and shows this text instead of the login.
ALREADY_LOGGED_IN_TEXTS: Final = ("bereits angemeldet", "already logged in")
_NUMBER_RE: Final = re.compile(r"-?\d+(?:[.,]\d+)?")


class PowerChuteError(Exception):
    """PowerChute could not be read (connection or protocol problem)."""


class PowerChuteAuthError(PowerChuteError):
    """PowerChute rejected the login."""


class PowerChuteBusyError(PowerChuteError):
    """Another user is logged in to PowerChute. This is not an authentication failure."""


def _is_already_logged_in(html: str) -> bool:
    return any(text in html for text in ALREADY_LOGGED_IN_TEXTS)


def _is_login_page(html: str) -> bool:
    return f'id="{LOGIN_FORM_ID}"' in html


def base_url(host: str, port: int) -> str:
    """Base URL of the PowerChute web UI (HTTPS, self-signed certificates are common)."""
    return f"https://{host}:{port}/"


def parse_number(value: str | None) -> float | None:
    """Parse German or English numbers such as '228,0' or '50.10'; None if no number."""
    if value is None:
        return None
    match = _NUMBER_RE.search(value)
    if match is None:
        return None
    return float(match.group().replace(",", "."))


def parse_status_page(html: str) -> dict[str, str]:
    """Return the status values of the status page, keyed without the `value_` prefix."""
    return {
        key[len(VALUE_PREFIX) :]: text
        for key, text in parse_page(html).fields.items()
        if key.startswith(VALUE_PREFIX)
    }


class _TokenParser(HTMLParser):
    """Reads the hidden form token and its id from the login form."""

    def __init__(self) -> None:
        super().__init__()
        self.token: str | None = None
        self.token_id: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "input":
            return
        attributes = dict(attrs)
        if attributes.get("name") == "formtoken":
            self.token = attributes.get("value")
        if attributes.get("name") == "formtokenid":
            self.token_id = attributes.get("value")


class PowerChuteClient:
    """Login and read access for PowerChute Serial Shutdown."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base: str,
        username: str,
        password: str,
    ) -> None:
        self._session = session
        self._base = base
        self._username = username
        self._password = password

    async def _login(self) -> None:
        async with self._session.get(f"{self._base}{LOGON_PATH}") as resp:
            if resp.status != 200:
                raise PowerChuteError(f"login page failed: HTTP {resp.status}")
            token_parser = _TokenParser()
            token_parser.feed(await resp.text())
        if token_parser.token is None or token_parser.token_id is None:
            raise PowerChuteError("login form has no form token")

        async with self._session.post(
            f"{self._base}j_security_check",
            data={
                "j_username": self._username,
                "j_password": self._password,
                "formtoken": token_parser.token,
                "formtokenid": token_parser.token_id,
            },
            allow_redirects=False,
        ) as resp:
            if resp.status not in (200, 301, 302, 303):
                raise PowerChuteError(f"login failed: HTTP {resp.status}")
            posted_html = await resp.text()
        if _is_already_logged_in(posted_html):
            raise PowerChuteBusyError("another user is logged in to PowerChute")

        html = await self._fetch_html(STATUS_PATH)
        if _is_already_logged_in(html):
            raise PowerChuteBusyError("another user is logged in to PowerChute")
        if _is_login_page(html):
            raise PowerChuteAuthError("login rejected by PowerChute")

    async def _fetch_html(self, path: str) -> str:
        """Return the raw HTML of a page (may be the login page)."""
        async with self._session.get(
            f"{self._base}{path}", allow_redirects=True
        ) as resp:
            if resp.status != 200:
                raise PowerChuteError(f"{path} failed: HTTP {resp.status}")
            return await resp.text()

    async def _fetch_page(self, path: str) -> str:
        """Return a page, logging in again once if the session has expired."""
        html = await self._fetch_html(path)
        if _is_already_logged_in(html):
            raise PowerChuteBusyError("another user is logged in to PowerChute")
        if _is_login_page(html):
            await self._login()
            html = await self._fetch_html(path)
            if _is_already_logged_in(html):
                raise PowerChuteBusyError("another user is logged in to PowerChute")
            if _is_login_page(html):
                raise PowerChuteAuthError("login rejected by PowerChute")
        return html

    async def async_logoff(self) -> None:
        """End the PowerChute web session.

        PowerChute allows one session at a time. Without this call the integration
        would block the web UI and other users until the session times out.
        """
        async with self._session.get(
            f"{self._base}{LOGOFF_PATH}", allow_redirects=True
        ) as resp:
            if resp.status != 200:
                raise PowerChuteError(f"logoff failed: HTTP {resp.status}")

    async def async_validate(self) -> None:
        """Check that the credentials work (used by the config flow)."""
        try:
            await self._login()
        finally:
            await self.async_logoff()

    async def get_data(self) -> dict[str, str]:
        """Return the values of all read-only pages, merged into one dictionary.

        Status values keep their `value_` names; other values use the keys defined in
        `pages.py` and `sensor.py`.
        """
        data: dict[str, str] = {}
        try:
            data.update(parse_status_page(await self._fetch_page(STATUS_PATH)))

            data.update(
                helpabout_values(parse_page(await self._fetch_page(HELPABOUT_PATH)))
            )
            battery = parse_page(await self._fetch_page(BATTERYMANAGEMENT_PATH))
            data.update(batterymanagement_values(battery))
            upspower = parse_page(await self._fetch_page(UPSPOWERSETTINGS_PATH))
            data.update(fields_from(upspower, UPSPOWERSETTINGS_FIELDS))
            shutdown = parse_page(await self._fetch_page(SHUTDOWNSETTINGS_PATH))
            data.update(fields_from(shutdown, SHUTDOWNSETTINGS_FIELDS))
            diagnostics = parse_page(await self._fetch_page(DIAGNOSTICS_PATH))
            data.update(diagnostics_values(diagnostics))
        finally:
            await self.async_logoff()
        return data
