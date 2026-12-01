"""Build the form submission for the PowerChute shutdown settings page (no network I/O)."""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Final, Literal

from .shutdown_recommendation import (
    MAX_RUNTIME_LIMIT,
    MIN_RUNTIME_LIMIT,
    OS_SHUTDOWN_CHOICES,
)

Mode = Literal["immediately", "timed", "run_limit", "never"]

MODES: Final[tuple[str, ...]] = ("immediately", "timed", "run_limit", "never")
# The page field accepts at most four digits (maxlength="4").
MAX_TIME_ON_BATTERY: Final = 9999

# Field names of the shutdown settings form (see tests/fixtures/shutdownsettings.html).
RADIO_GROUP: Final = "value_shutdownSettingsRadioButtonGroup"
TIME_ON_BATTERY: Final = "value_TimeOnBatteryThreshold"
RUNTIME_LIMIT: Final = "value_LowRuntimeThreshold"
SHUTDOWN_TYPE: Final = "shutdowntype_select"
SHUTDOWN_UPS: Final = "enableShutdownUPSCheckBox"
OS_SHUTDOWN_TIME: Final = "turnOffCountdownSetting"
COMMAND_FILE: Final = "cmdfile_select"
APPLICATION_DELAY: Final = "osShutdownDelay"
MODE_STATE: Final = "shutdown_setting_name"

_NOT_SUBMITTED: Final = ("submit", "button", "reset", "file")
# The page has more forms (language switch, logout); a browser sends only this one.
SETTINGS_FORM_ID: Final = "formpageform"


@dataclass(frozen=True)
class ShutdownValues:
    """Values that can be changed on the shutdown settings page."""

    mode: Mode
    time_on_battery: int
    runtime_limit: int
    shutdown_type: str
    turn_off_ups: bool
    os_shutdown_seconds: int
    command_file: str
    application_delay_seconds: int

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"unknown power failure mode: {self.mode}")
        if not 0 <= self.time_on_battery <= MAX_TIME_ON_BATTERY:
            raise ValueError(f"time on battery out of range: {self.time_on_battery}")
        if not MIN_RUNTIME_LIMIT <= self.runtime_limit <= MAX_RUNTIME_LIMIT:
            raise ValueError(f"runtime limit out of range: {self.runtime_limit}")
        if self.os_shutdown_seconds not in OS_SHUTDOWN_CHOICES:
            raise ValueError(
                f"OS shutdown time not offered by PowerChute: {self.os_shutdown_seconds}"
            )
        if not self.command_file:
            raise ValueError("command file must be set (use NONE for no file)")
        if self.application_delay_seconds < 0:
            raise ValueError(
                f"application delay must not be negative: {self.application_delay_seconds}"
            )


class _FormParser(HTMLParser):
    """Collects the name/value pairs a browser would submit for the form."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.pairs: list[tuple[str, str]] = []
        self._select: str | None = None
        self._select_default: str | None = None
        self._select_chosen: str | None = None
        self._option_selected = False
        self._in_form = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "form":
            self._in_form = values.get("id") == SETTINGS_FORM_ID
            return
        if not self._in_form:
            return
        name = values.get("name")
        if tag == "input" and name:
            kind = (values.get("type") or "text").lower()
            if kind in _NOT_SUBMITTED:
                return
            if kind in ("checkbox", "radio"):
                if "checked" in values:
                    self.pairs.append((name, values.get("value") or "on"))
                return
            self.pairs.append((name, values.get("value") or ""))
        elif tag == "select" and name:
            self._select = name
            self._select_default = None
            self._select_chosen = None
        elif tag == "option" and self._select is not None:
            value = values.get("value") or ""
            if self._select_default is None:
                self._select_default = value
            if "selected" in values:
                self._select_chosen = value

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._in_form = False
            return
        if tag == "select" and self._select is not None:
            chosen = self._select_chosen
            if chosen is None:
                chosen = self._select_default
            if chosen is not None:
                self.pairs.append((self._select, chosen))
            self._select = None


def parse_form_fields(html: str) -> list[tuple[str, str]]:
    """Return the name/value pairs of the shutdown settings form as a browser would send them."""
    parser = _FormParser()
    parser.feed(html)
    parser.close()
    return parser.pairs


_OVERRIDDEN: Final = frozenset(
    {
        RADIO_GROUP,
        TIME_ON_BATTERY,
        RUNTIME_LIMIT,
        SHUTDOWN_TYPE,
        SHUTDOWN_UPS,
        OS_SHUTDOWN_TIME,
        COMMAND_FILE,
        APPLICATION_DELAY,
        MODE_STATE,
    }
)


def build_form_payload(
    fields: list[tuple[str, str]], values: ShutdownValues
) -> list[tuple[str, str]]:
    """Return the form submission with `values` applied and all other fields kept unchanged.

    Hidden fields (such as the form token) stay as they were read from the page.
    """
    kept = [(name, value) for name, value in fields if name not in _OVERRIDDEN]
    kept.extend(
        [
            (RADIO_GROUP, values.mode),
            (TIME_ON_BATTERY, str(values.time_on_battery)),
            (RUNTIME_LIMIT, str(values.runtime_limit)),
            (SHUTDOWN_TYPE, values.shutdown_type),
            (OS_SHUTDOWN_TIME, str(values.os_shutdown_seconds)),
            (COMMAND_FILE, values.command_file),
            (APPLICATION_DELAY, str(values.application_delay_seconds)),
            (MODE_STATE, values.mode),
        ]
    )
    if values.turn_off_ups:
        kept.append((SHUTDOWN_UPS, "on"))
    return kept
