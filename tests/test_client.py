"""Parsing and login flow of PowerChuteClient, against a fake PowerChute web UI."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from custom_components.powerchute.client import (
    PowerChuteAuthError,
    PowerChuteBusyError,
    PowerChuteClient,
    PowerChuteError,
    parse_number,
    parse_status_page,
)
from custom_components.powerchute.pages import (
    batterymanagement_values,
    helpabout_values,
    parse_page,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


STATUS_HTML = _fixture("status.html")
PAGES: dict[str, str] = {
    "helpabout": _fixture("helpabout.html"),
    "batterymanagement": _fixture("batterymanagement.html"),
    "upspowersettings": _fixture("upspowersettings.html"),
    "shutdownsettings": _fixture("shutdownsettings.html"),
    "diagnostics": _fixture("diagnostics.html"),
}

LOGON_HTML = """
<form name="loginForm" id="loginForm" method="post" action="j_security_check">
  <input type="hidden" name="formtoken" id="formtoken" value="abc123"/>
  <input type="hidden" name="formtokenid" id="formtokenid" value="/logon_formtoken"/>
</form>
"""


class FakeResponse:
    def __init__(self, status: int, text: str = "") -> None:
        self.status = status
        self._text = text

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def text(self) -> str:
        return self._text


BUSY_HTML = (
    LOGON_HTML
    + "<p>Die Anmeldung konnte nicht erfolgen, da der Benutzer bereits angemeldet ist.</p>"
)


class FakePowerChute:
    """Serves the logon page, accepts the form login and returns the pages.

    `accept` decides whether the login POST is accepted (True) or the login form is
    shown again (False). `busy` simulates another logged-in user: the login is refused
    with the "already logged in" message.
    """

    def __init__(self, accept: bool, busy: bool = False) -> None:
        self._accept = accept
        self._busy = busy
        self.posted: list[dict[str, Any]] = []
        self.logoffs = 0
        self._logged_in = False

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith("/logon"):
            return FakeResponse(200, LOGON_HTML)
        if url.endswith("/logoff"):
            self.logoffs += 1
            self._logged_in = False
            return FakeResponse(200, LOGON_HTML)
        page = url.rstrip("/").rsplit("/", 1)[-1]
        if page == "status":
            return FakeResponse(200, STATUS_HTML if self._logged_in else LOGON_HTML)
        if page in PAGES:
            return FakeResponse(200, PAGES[page] if self._logged_in else LOGON_HTML)
        raise AssertionError(f"unexpected GET {url}")

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        assert url.endswith("j_security_check")
        self.posted.append(kwargs["data"])
        if self._busy:
            return FakeResponse(200, BUSY_HTML)
        self._logged_in = self._accept
        return FakeResponse(302)


BASE = "https://pc.example:6547/"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("228,0", 228.0),
        ("1,0", 1.0),
        ("50.10", 50.1),
        ("0", 0.0),
        ("", None),
        (None, None),
        ("Unbekannt", None),
    ],
)
def test_parse_number(raw: str | None, expected: float | None) -> None:
    assert parse_number(raw) == expected


def test_parse_status_page_reads_value_elements() -> None:
    values = parse_status_page(STATUS_HTML)

    assert values["InputVoltage"] == "228,0"
    assert values["RealPowerPct"] == "1,0"
    assert values["RuntimeRemaining"] == "0"
    assert values["BatteryCharge"] == "0,0"
    assert values["VoltageDC"] == "3,5"
    assert values["DeviceStatus"] == "Unbekannt, Überlastet"


def test_helpabout_labels_are_read() -> None:
    page = parse_page(PAGES["helpabout"])

    assert page.labels["USV-Modell"] == "Back-UPS XS 700U"
    assert page.labels["Seriennummer"] == "EXAMPLE0000001"
    assert page.labels["Firmwareversion"].startswith("924.Z3")
    assert (
        page.labels["Agent-Version für PowerChute Serial Shutdown"] == "1.6.1.301"
    )
    assert helpabout_values(page)["agent_version"] == "1.6.1.301"


def test_field_without_value_is_not_stored() -> None:
    page = parse_page(
        "<input type='text' name='new_value_Empty'>"
        "<select name='new_value_Sel'><option selected>Ohne Wert</option></select>"
    )

    assert "new_value_Empty" not in page.fields
    assert "new_value_Sel" not in page.fields


def test_helpabout_english_labels_are_mapped() -> None:
    page = parse_page(
        "<div class='x'><label>UPS Model</label></div><div>Back-UPS XS 700U</div>"
        "<div><label>Serial Number</label></div><div>EXAMPLE0000001</div>"
        "<div><label>Firmware Revision</label></div><div>924.Z3</div>"
        "<div><label>PowerChute Serial Shutdown Agent Version</label></div>"
        "<div>1.6.1.301</div>"
    )

    assert helpabout_values(page) == {
        "ups_model": "Back-UPS XS 700U",
        "serial": "EXAMPLE0000001",
        "firmware": "924.Z3",
        "agent_version": "1.6.1.301",
    }


def test_settings_pages_read_fields_by_name() -> None:
    upspower = parse_page(PAGES["upspowersettings"])
    shutdown = parse_page(PAGES["shutdownsettings"])

    assert upspower.fields["new_value_HighTransferVoltage"] == "300"
    assert upspower.fields["new_value_LowTransferVoltage"] == "140"
    assert upspower.fields["new_value_SupportedSensitivitySettings"] == "High"
    assert shutdown.fields["value_LowRuntimeThreshold"] == "180"
    assert shutdown.fields["turnOffCountdownSetting"] == "120"


async def test_login_then_read_all_pages() -> None:
    fake = FakePowerChute(accept=True)
    client = PowerChuteClient(fake, BASE, "admin", "secret")  # type: ignore[arg-type]

    data = await client.get_data()

    assert data["InputVoltage"] == "228,0"
    assert data["ups_model"] == "Back-UPS XS 700U"
    assert data["agent_version"] == "1.6.1.301"
    assert data["battery_install_date"] == "2023-04"
    assert data["high_transfer_voltage"] == "300"
    assert data["low_runtime_threshold"] == "180"
    assert data["last_test_status"] == "Unbekannt"
    assert fake.posted == [
        {
            "j_username": "admin",
            "j_password": "secret",
            "formtoken": "abc123",
            "formtokenid": "/logon_formtoken",
        }
    ]


class SessionTimingOutPowerChute(FakePowerChute):
    """Ends the session after the help page, as PowerChute does after inactivity.

    The next page request then gets the logon page (HTTP 303 to /logon, followed to
    the login form), as the real server does.
    """

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        response = super().get(url, **kwargs)
        if url.endswith("/helpabout"):
            self._logged_in = False
        return response


async def test_expired_session_logs_in_again_and_reads_remaining_pages() -> None:
    fake = SessionTimingOutPowerChute(accept=True)
    client = PowerChuteClient(fake, BASE, "admin", "secret")  # type: ignore[arg-type]

    data = await client.get_data()

    assert len(fake.posted) == 2
    assert data["battery_install_date"] == "2023-04"
    assert data["last_test_status"] == "Unbekannt"


async def test_rejected_login_raises_auth_error() -> None:
    fake = FakePowerChute(accept=False)
    client = PowerChuteClient(fake, BASE, "admin", "wrong")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteAuthError):
        await client.async_validate()


async def test_logon_page_without_token_is_protocol_error() -> None:
    class NoTokenSession(FakePowerChute):
        def get(self, url: str, **kwargs: Any) -> FakeResponse:
            return FakeResponse(200, "<html>changed</html>")

    client = PowerChuteClient(NoTokenSession(True), BASE, "a", "b")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteError, match="form token"):
        await client.async_validate()


class StatusFailingPowerChute(FakePowerChute):
    """Answers one URL suffix with a given HTTP status (for error branches)."""

    def __init__(self, suffix: str, status: int) -> None:
        super().__init__(accept=True)
        self._suffix = suffix
        self._status = status

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith(self._suffix):
            return FakeResponse(self._status, "")
        return super().get(url, **kwargs)


class LoginRejectedPowerChute(FakePowerChute):
    """Answers the login POST with an error status."""

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        return FakeResponse(500)


class PageStaysOnLogonPowerChute(FakePowerChute):
    """The battery page keeps showing the logon form, even after a new login."""

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith("/batterymanagement"):
            return FakeResponse(200, LOGON_HTML)
        return super().get(url, **kwargs)


async def test_logon_page_http_error_raises() -> None:
    fake = StatusFailingPowerChute("/logon", 500)
    client = PowerChuteClient(fake, BASE, "admin", "secret")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteError, match="login page failed"):
        await client.async_validate()


async def test_login_post_http_error_raises() -> None:
    client = PowerChuteClient(
        LoginRejectedPowerChute(accept=True),  # type: ignore[arg-type]
        BASE,
        "admin",
        "secret",
    )

    with pytest.raises(PowerChuteError, match="login failed: HTTP 500"):
        await client.async_validate()


async def test_page_http_error_raises() -> None:
    fake = StatusFailingPowerChute("/helpabout", 503)
    client = PowerChuteClient(fake, BASE, "admin", "secret")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteError, match="helpabout failed: HTTP 503"):
        await client.get_data()


async def test_page_still_on_logon_after_new_login_is_auth_error() -> None:
    fake = PageStaysOnLogonPowerChute(accept=True)
    client = PowerChuteClient(fake, BASE, "admin", "secret")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteAuthError):
        await client.get_data()


def test_battery_without_install_date_has_only_status() -> None:
    page = parse_page("<div id='value_BatteryStatus'>Normal</div>")

    assert batterymanagement_values(page) == {"battery_status": "Normal"}


async def test_get_data_logs_off_after_reading() -> None:
    fake = FakePowerChute(accept=True)
    client = PowerChuteClient(fake, BASE, "admin", "secret")  # type: ignore[arg-type]

    await client.get_data()

    assert fake.logoffs == 1


async def test_get_data_logs_off_even_when_a_page_fails() -> None:
    class FailingPage(FakePowerChute):
        def get(self, url: str, **kwargs: Any) -> FakeResponse:
            if url.endswith("/helpabout"):
                return FakeResponse(500)
            return super().get(url, **kwargs)

    fake = FailingPage(accept=True)
    client = PowerChuteClient(fake, BASE, "admin", "secret")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteError):
        await client.get_data()
    assert fake.logoffs == 1


async def test_validate_logs_off_after_login() -> None:
    fake = FakePowerChute(accept=True)
    client = PowerChuteClient(fake, BASE, "admin", "secret")  # type: ignore[arg-type]

    await client.async_validate()

    assert fake.logoffs == 1


async def test_another_logged_in_user_is_busy_not_auth_error() -> None:
    fake = FakePowerChute(accept=True, busy=True)
    client = PowerChuteClient(fake, BASE, "admin", "secret")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteBusyError) as err:
        await client.async_validate()

    assert not isinstance(err.value, PowerChuteAuthError)


class BusyAfterLoginPowerChute(FakePowerChute):
    """The login POST is accepted, but the status page says another user is logged in."""

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        super().post(url, **kwargs)
        return FakeResponse(302)

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith("/status"):
            return FakeResponse(200, BUSY_HTML)
        return super().get(url, **kwargs)


async def test_busy_status_after_login_is_busy_error() -> None:
    client = PowerChuteClient(BusyAfterLoginPowerChute(accept=True), BASE, "a", "b")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteBusyError):
        await client.async_validate()


class BusyOnFirstPagePowerChute(FakePowerChute):
    """Every page answers with the busy message, as while another user is logged in."""

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith("/logoff"):
            return super().get(url, **kwargs)
        return FakeResponse(200, BUSY_HTML)


async def test_busy_first_page_is_busy_error() -> None:
    client = PowerChuteClient(BusyOnFirstPagePowerChute(accept=True), BASE, "a", "b")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteBusyError):
        await client.get_data()


class BusyOnRelogin(SessionTimingOutPowerChute):
    """The session expires and the second login finds another user logged in."""

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        if self.posted:
            self.posted.append(kwargs["data"])
            return FakeResponse(200, BUSY_HTML)
        return super().post(url, **kwargs)


async def test_busy_on_relogin_after_expiry_is_busy_error() -> None:
    client = PowerChuteClient(BusyOnRelogin(accept=True), BASE, "admin", "secret")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteBusyError):
        await client.get_data()


async def test_logoff_failure_is_reported() -> None:
    class LogoffFails(FakePowerChute):
        def get(self, url: str, **kwargs: Any) -> FakeResponse:
            if url.endswith("/logoff"):
                return FakeResponse(500)
            return super().get(url, **kwargs)

    client = PowerChuteClient(LogoffFails(accept=True), BASE, "admin", "secret")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteError, match="logoff failed"):
        await client.get_data()


async def test_busy_page_after_relogin_is_busy_error() -> None:
    class BusyAfterRelogin(SessionTimingOutPowerChute):
        def get(self, url: str, **kwargs: Any) -> FakeResponse:
            if url.endswith("/batterymanagement") and len(self.posted) >= 2:
                return FakeResponse(200, BUSY_HTML)
            return super().get(url, **kwargs)

    client = PowerChuteClient(BusyAfterRelogin(accept=True), BASE, "admin", "secret")  # type: ignore[arg-type]

    with pytest.raises(PowerChuteBusyError):
        await client.get_data()
