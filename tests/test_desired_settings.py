"""Calculation of the desired shutdown settings: source of the OS shutdown time and refusals."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from custom_components.powerchute.const import (
    CONF_ASSUMED_OS_SHUTDOWN,
    CONF_COMMAND_FILE,
    CONF_SAFETY_MARGIN,
    CONF_TURN_OFF_UPS,
    DEFAULT_OPTIONS,
    OS_SHUTDOWN_DEVICE,
    OS_SHUTDOWN_MEASURED,
)
from custom_components.powerchute.desired_settings import (
    desired_runtime_limit,
    desired_shutdown_values,
    differs_from_device,
    os_shutdown_seconds,
)
from custom_components.powerchute.pages import (
    SHUTDOWNSETTINGS_FIELDS,
    fields_from,
    parse_page,
)
from custom_components.powerchute.shutdown_recommendation import ASSUMED_OS_SHUTDOWN

DATA: dict[str, Any] = {
    "os_shutdown_delay": "0",
    "os_shutdown_countdown": "180",
    "low_runtime_threshold": "360",
    "shutdown_mode": "run_limit",
    "time_on_battery_threshold": "300",
    "shutdown_type": "0",
}


def _options(**changes: Any) -> dict[str, Any]:
    return {**DEFAULT_OPTIONS, **changes}


def test_manual_option_wins_over_the_device_value() -> None:
    options = _options(**{CONF_ASSUMED_OS_SHUTDOWN: "60"})
    assert os_shutdown_seconds(DATA, options) == (60, "manual")


def test_device_value_is_used_with_device_option() -> None:
    assert os_shutdown_seconds(DATA, _options()) == (180, "device")


def test_measured_option_uses_store_value_rounded_up() -> None:
    data = {**DATA, "measured_os_shutdown_seconds": "61"}
    options = _options(**{CONF_ASSUMED_OS_SHUTDOWN: OS_SHUTDOWN_MEASURED})
    assert os_shutdown_seconds(data, options) == (120, "measured")


def test_measured_option_without_value_falls_back_to_default() -> None:
    options = _options(**{CONF_ASSUMED_OS_SHUTDOWN: OS_SHUTDOWN_MEASURED})
    assert os_shutdown_seconds(DATA, options) == (ASSUMED_OS_SHUTDOWN, "default")


def test_device_value_outside_the_choices_falls_back_to_default() -> None:
    data = {**DATA, "os_shutdown_countdown": "90"}
    assert os_shutdown_seconds(data, _options()) == (ASSUMED_OS_SHUTDOWN, "default")


def test_missing_device_value_falls_back_to_default() -> None:
    data = {key: value for key, value in DATA.items() if key != "os_shutdown_countdown"}
    assert os_shutdown_seconds(data, _options()) == (ASSUMED_OS_SHUTDOWN, "default")


def test_runtime_limit_uses_the_device_value() -> None:
    data = {**DATA, "os_shutdown_countdown": "240", "os_shutdown_delay": "30"}
    assert desired_runtime_limit(data, _options()) == 30 + 240 + 180


def test_runtime_limit_refuses_missing_application_delay() -> None:
    data = {key: value for key, value in DATA.items() if key != "os_shutdown_delay"}
    with pytest.raises(ValueError, match="os_shutdown_delay is not known yet"):
        desired_runtime_limit(data, _options())


def test_shutdown_values_refuse_missing_shutdown_type() -> None:
    data = {key: value for key, value in DATA.items() if key != "shutdown_type"}
    with pytest.raises(ValueError, match="shutdown_type is not known yet"):
        desired_shutdown_values(data, _options())


def test_shutdown_values_carry_the_options() -> None:
    options = _options(**{CONF_SAFETY_MARGIN: 120, CONF_TURN_OFF_UPS: False})
    values = desired_shutdown_values(DATA, options)
    assert values.runtime_limit == 0 + 180 + 120
    assert values.turn_off_ups is False
    assert values.command_file == options[CONF_COMMAND_FILE]
    assert values.os_shutdown_seconds == 180


def test_device_matching_the_values_does_not_differ() -> None:
    values = desired_shutdown_values(DATA, _options())
    assert differs_from_device(DATA, values) is False


def test_other_shutdown_mode_differs() -> None:
    values = desired_shutdown_values(DATA, _options())
    assert differs_from_device({**DATA, "shutdown_mode": "normal"}, values) is True


@pytest.mark.parametrize(
    "key", ["low_runtime_threshold", "os_shutdown_countdown", "os_shutdown_delay"]
)
def test_unknown_value_on_device_differs(key: str) -> None:
    values = desired_shutdown_values(DATA, _options())
    data = {name: value for name, value in DATA.items() if name != key}
    assert differs_from_device(data, values) is True


def test_changed_runtime_limit_differs() -> None:
    values = desired_shutdown_values(DATA, _options())
    assert differs_from_device({**DATA, "low_runtime_threshold": "300"}, values) is True


def test_default_option_is_the_device_value() -> None:
    assert DEFAULT_OPTIONS[CONF_ASSUMED_OS_SHUTDOWN] == OS_SHUTDOWN_DEVICE


def test_shutdown_page_mode_is_read_from_the_hidden_field() -> None:
    """The mode is what the integration checks; it must come from the page."""
    fixture = Path(__file__).parent / "fixtures" / "shutdownsettings.html"
    page = parse_page(fixture.read_text(encoding="utf-8"))
    values = fields_from(page, SHUTDOWNSETTINGS_FIELDS)
    assert values["shutdown_mode"] == "run_limit"
