"""PowerChute Serial Shutdown client: form login, read access and one explicit write.

Logs in the same way as the PowerChute web UI (form login with a token) and reads
the values of the status and information pages. The only write request is
`async_apply_shutdown_settings`, which the user starts with a service call.
"""

from __future__ import annotations

import asyncio
import functools
import ipaddress
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from typing import Concatenate, Final
from urllib.parse import urlparse

import aiohttp
from homeassistant.exceptions import ServiceValidationError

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
from .shutdown_settings_form import (
    APPLICATION_DELAY,
    COMMAND_FILE,
    MODE_STATE,
    OS_SHUTDOWN_TIME,
    RUNTIME_LIMIT,
    SHUTDOWN_TYPE,
    SHUTDOWN_UPS,
    TIME_ON_BATTERY,
    ShutdownValues,
    build_form_payload,
    parse_form_fields,
)

STATUS_PATH: Final = "status"
LOGON_PATH: Final = "logon"
LOGOFF_PATH: Final = "logoff"
CMDFILE_TEST_PATH: Final = "ajaxsdcmdfiletest"
# Form field and value of the self test on the diagnostics page (its "Diagnose initiieren").
SELFTEST_FIELD: Final = "new_Diagnostic_name"
SELFTEST_VALUE: Final = "Diagnostic.value.selftest"
# Shown by PowerChute while no self test date is known (German UI text, as on the device).
SELFTEST_NO_DATE: Final = ("Unbekannt", "Unknown")
VALUE_PREFIX: Final = "value_"
LOGIN_FORM_ID: Final = "loginForm"
# PowerChute allows one logged-in user at a time and shows this text instead of the login.
ALREADY_LOGGED_IN_TEXTS: Final = ("bereits angemeldet", "already logged in")
_NUMBER_RE: Final = re.compile(r"-?\d+(?:[.,]\d+)?")


_LOGGER = logging.getLogger(__name__)


class PowerChuteError(Exception):
    """PowerChute could not be read (connection or protocol problem)."""


class PowerChuteAuthError(PowerChuteError):
    """PowerChute rejected the login."""


class PowerChuteUnverifiedError(PowerChuteError):
    """Settings were sent, but PowerChute gave no usable answer, so the result is unknown."""


class PowerChuteBusyError(PowerChuteError):
    """Another user is logged in to PowerChute. This is not an authentication failure."""


class PowerChuteSelftestFailed(PowerChuteError):
    """The self-test ran and the device reported a failed battery result."""


def validate_command_file_name(command_file: str) -> str:
    """Return a plain command file name, or raise ServiceValidationError.

    Rejects empty values, path separators, and parent-directory references so the
    name cannot escape PowerChute's command-file directory.
    """
    cleaned = command_file.strip() if isinstance(command_file, str) else ""
    if not cleaned:
        raise ServiceValidationError("Command file name must not be empty")
    if "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ServiceValidationError(
            "Command file must be a plain file name without path separators or '..'"
        )
    return cleaned


@dataclass(frozen=True)
class SelfTestResult:
    """What the diagnostics page shows after a confirmed self test."""

    date: str
    status: str


def _is_already_logged_in(html: str) -> bool:
    return any(text in html for text in ALREADY_LOGGED_IN_TEXTS)


def _is_login_page(html: str) -> bool:
    return f'id="{LOGIN_FORM_ID}"' in html


def _check_stored(stored: dict[str, str], values: ShutdownValues) -> None:
    """Raise PowerChuteError if the page does not show the values that were submitted."""
    expected = {
        MODE_STATE: values.mode,
        TIME_ON_BATTERY: str(values.time_on_battery),
        RUNTIME_LIMIT: str(values.runtime_limit),
        SHUTDOWN_TYPE: values.shutdown_type,
        OS_SHUTDOWN_TIME: str(values.os_shutdown_seconds),
        COMMAND_FILE: values.command_file,
        APPLICATION_DELAY: str(values.application_delay_seconds),
    }
    for key, value in expected.items():
        if stored.get(key) != value:
            raise PowerChuteError(
                f"PowerChute did not store {key}: expected {value!r}, "
                f"got {stored.get(key)!r}"
            )
    if (SHUTDOWN_UPS in stored) != values.turn_off_ups:
        raise PowerChuteError(f"PowerChute did not store {SHUTDOWN_UPS}")


def normalize_host(host: str) -> str:
    """Strip scheme/path/port from user input; bracket IPv6 for URLs."""
    value = host.strip()
    if not value:
        return value
    if "://" in value:
        parsed = urlparse(value)
        if parsed.hostname:
            value = parsed.hostname
        else:
            value = value.split("://", 1)[1]
    if "/" in value.split("]")[-1]:
        value = value.split("/")[0]
    if value.startswith("["):
        close = value.find("]")
        if close != -1:
            rest = value[close + 1 :]
            if not rest or (rest.startswith(":") and rest[1:].isdigit()):
                value = value[1:close]
    elif value.count(":") == 1:
        host_part, _, port_part = value.rpartition(":")
        if port_part.isdigit():
            value = host_part
    candidate = value.strip().strip("[]")
    try:
        parsed_ip = ipaddress.ip_address(candidate)
    except ValueError:
        return candidate
    if parsed_ip.version == 6:
        return f"[{parsed_ip.compressed}]"
    return str(parsed_ip)


def host_unique_id(host: str) -> str:
    """Config-entry unique_id for a host after normalization."""
    return normalize_host(host).lower()


def base_url(host: str, port: int) -> str:
    """Base URL of the PowerChute web UI (HTTPS, self-signed certificates are common)."""
    return f"https://{normalize_host(host)}:{port}/"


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


def _serialized[**P, T](
    method: Callable[Concatenate[PowerChuteClient, P], Awaitable[T]],
) -> Callable[Concatenate[PowerChuteClient, P], Awaitable[T]]:
    """Run one client operation at a time and report transport errors as PowerChuteError.

    PowerChute allows one web session. Polls, the command file test service and the service
    must therefore not overlap, otherwise they log each other out.
    """

    @functools.wraps(method)
    async def wrapper(self: PowerChuteClient, *args: P.args, **kwargs: P.kwargs) -> T:
        async with self._lock:
            try:
                return await method(self, *args, **kwargs)
            except (aiohttp.ClientError, TimeoutError) as err:
                raise PowerChuteError(f"PowerChute not reachable: {err}") from err

    return wrapper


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
        self._lock = asyncio.Lock()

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

    async def _async_logoff_quietly(self) -> None:
        """End the session after an operation without hiding the operation's own result.

        A failed logoff is logged. PowerChute ends the session by timeout in that case.
        """
        try:
            await self.async_logoff()
        except (PowerChuteError, aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.warning(
                "PowerChute logoff failed, the session ends by timeout: %s", err
            )

    @_serialized
    async def async_validate(self) -> None:
        """Check that the credentials work (used by the config flow)."""
        try:
            await self._login()
        finally:
            await self.async_logoff()

    @_serialized
    async def async_run_command_file_test(self) -> str:
        """Run the command file selected on the shutdown settings page (its "Test" button).

        The command file runs before the OS shutdown. If it shuts the host down, the
        host goes down. Returns the name of the command file PowerChute reported.
        """
        try:
            html = await self._fetch_page(SHUTDOWNSETTINGS_PATH)
            fields = parse_form_fields(html)
            selected = dict(fields).get(COMMAND_FILE)
            if selected is None or selected == "NONE":
                raise PowerChuteError("no command file is selected in PowerChute")
            selected = validate_command_file_name(str(selected))
            token = dict(fields).get("formtoken")
            token_id = dict(fields).get("formtokenid")
            if token is None or token_id is None:
                raise PowerChuteError("shutdown settings page has no form token")
            try:
                async with self._session.post(
                    f"{self._base}{CMDFILE_TEST_PATH}",
                    data={
                        COMMAND_FILE: selected,
                        "formtoken": token,
                        "formtokenid": token_id,
                    },
                ) as resp:
                    if resp.status != 200:
                        raise PowerChuteError(
                            f"command file test failed: HTTP {resp.status}"
                        )
                    try:
                        result = await resp.json(content_type=None)
                    except ValueError as err:
                        raise PowerChuteError(
                            "command file test returned no valid JSON"
                        ) from err
            except (PowerChuteError, aiohttp.ClientError, TimeoutError) as err:
                # The request was sent, so the command file may have run.
                raise PowerChuteError(
                    f"no clean answer to the command file test; the command may have run: {err}"
                ) from err
            reported = result.get("cmdfile") if isinstance(result, dict) else None
            if not reported:
                raise PowerChuteError(
                    "command file test returned no result; the command may have run"
                )
            return str(reported)
        finally:
            await self._async_logoff_quietly()

    @_serialized
    async def async_run_battery_selftest(self) -> SelfTestResult:
        """Start the battery self test (diagnostics page) and confirm it by its new date.

        PowerChute shows the date of the last self test. A changed date confirms that the
        test ran. Without a changed date the outcome is unknown, so the error is
        PowerChuteUnverifiedError: the test may still run.
        """
        try:
            html = await self._fetch_page(DIAGNOSTICS_PATH)
            before = diagnostics_values(parse_page(html)).get("selftest_date")
            fields = dict(parse_form_fields(html))
            token = fields.get("formtoken")
            token_id = fields.get("formtokenid")
            if token is None or token_id is None:
                raise PowerChuteError("diagnostics page has no form token")
            payload = {
                **fields,
                SELFTEST_FIELD: SELFTEST_VALUE,
                "old_Diagnostic_name": "Diagnostic.value.none",
                "apply": "Übernehmen",
            }
            post_failure: str | None = None
            try:
                async with self._session.post(
                    f"{self._base}{DIAGNOSTICS_PATH}",
                    data=payload,
                    allow_redirects=True,
                ) as resp:
                    if resp.status != 200:
                        post_failure = f"self test request failed: HTTP {resp.status}"
                    else:
                        posted_html = await resp.text()
                        if _is_already_logged_in(posted_html):
                            raise PowerChuteBusyError(
                                "another user is logged in to PowerChute"
                            )
                        if _is_login_page(posted_html):
                            raise PowerChuteAuthError("login rejected by PowerChute")
            except (aiohttp.ClientError, TimeoutError) as err:
                post_failure = f"no answer to the self test request: {err}"
            after_values = diagnostics_values(
                parse_page(await self._fetch_page(DIAGNOSTICS_PATH))
            )
            after = after_values.get("selftest_date")
            if after in (None, *SELFTEST_NO_DATE) or after == before:
                detail = post_failure or "PowerChute shows no new self test date"
                raise PowerChuteUnverifiedError(
                    f"the self test is not confirmed ({detail}); it may still run"
                )
            return SelfTestResult(
                date=after, status=after_values.get("last_test_status", "")
            )
        finally:
            await self._async_logoff_quietly()

    @_serialized
    async def async_apply_shutdown_settings(self, values: ShutdownValues) -> None:
        """Write the shutdown settings and check that PowerChute stored them.

        Reads the form as the browser shows it, changes only the given values and
        submits it. The page is read again afterwards; a value that differs from the
        request raises PowerChuteError.
        """
        values = replace(
            values, command_file=validate_command_file_name(values.command_file)
        )
        try:
            html = await self._fetch_page(SHUTDOWNSETTINGS_PATH)
            payload = build_form_payload(parse_form_fields(html), values)
            # A failed request does not show whether PowerChute stored the values, so
            # the page is read in every case below and decides.
            post_failure: str | None = None
            try:
                async with self._session.post(
                    f"{self._base}{SHUTDOWNSETTINGS_PATH}",
                    data=payload,
                    allow_redirects=True,
                ) as resp:
                    if resp.status != 200:
                        post_failure = (
                            f"apply shutdown settings failed: HTTP {resp.status}"
                        )
                    else:
                        posted_html = await resp.text()
                        if _is_already_logged_in(posted_html):
                            raise PowerChuteBusyError(
                                "another user is logged in to PowerChute"
                            )
                        if _is_login_page(posted_html):
                            raise PowerChuteAuthError("login rejected by PowerChute")
            except (aiohttp.ClientError, TimeoutError) as err:
                post_failure = f"no answer to the request: {err}"
            try:
                stored = dict(
                    parse_form_fields(await self._fetch_page(SHUTDOWNSETTINGS_PATH))
                )
            except (PowerChuteError, aiohttp.ClientError, TimeoutError) as err:
                raise PowerChuteUnverifiedError(
                    f"the settings were sent, but reading them back failed: {err}"
                ) from err
            try:
                _check_stored(stored, values)
            except PowerChuteError as err:
                if post_failure is not None:
                    raise PowerChuteError(
                        f"PowerChute did not accept the settings ({post_failure}): {err}"
                    ) from err
                raise
            if post_failure is not None:
                raise PowerChuteUnverifiedError(
                    f"{post_failure}; the stored values match the request, "
                    "check them in the PowerChute web UI"
                )
        finally:
            await self._async_logoff_quietly()

    @_serialized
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
