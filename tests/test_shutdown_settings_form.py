"""Tests for the shutdown settings form payload (uses the recorded page fixture)."""

from __future__ import annotations

from pathlib import Path

import pytest
from custom_components.powerchute.shutdown_settings_form import (
    OS_SHUTDOWN_TIME,
    RADIO_GROUP,
    RUNTIME_LIMIT,
    ShutdownValues,
    build_form_payload,
    parse_form_fields,
)

FIXTURE = Path(__file__).parent / "fixtures" / "shutdownsettings.html"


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


def _fields() -> list[tuple[str, str]]:
    return parse_form_fields(FIXTURE.read_text(encoding="utf-8"))


def _values_for(name: str, pairs: list[tuple[str, str]]) -> list[str]:
    return [value for key, value in pairs if key == name]


def test_parse_reads_selected_options() -> None:
    fields = _fields()

    # The recorded page marks no radio as checked; the payload sets the radio itself.
    assert _values_for(RADIO_GROUP, fields) == []
    assert _values_for(OS_SHUTDOWN_TIME, fields) == ["120"]
    assert _values_for("cmdfile_select", fields) == ["NONE"]
    assert _values_for("formtoken", fields) == ["TOKEN"]


def test_parse_selects_first_option_when_none_is_selected() -> None:
    html = (
        '<form id="formpageform">'
        '<select name="first"><option value="a">A</option><option value="b">B</option></select>'
        '<select name="empty"></select></form>'
    )

    assert parse_form_fields(html) == [("first", "a")]


def test_parse_keeps_checked_checkbox() -> None:
    assert _values_for("enableShutdownUPSCheckBox", _fields()) == ["on"]


def test_payload_sets_each_changed_value_once() -> None:
    payload = build_form_payload(_fields(), _values())

    assert _values_for(RADIO_GROUP, payload) == ["run_limit"]
    assert _values_for(RUNTIME_LIMIT, payload) == ["360"]
    assert _values_for(OS_SHUTDOWN_TIME, payload) == ["180"]
    assert _values_for("cmdfile_select", payload) == ["host-shutdown.cmd"]
    assert _values_for("shutdown_setting_name", payload) == ["run_limit"]


def test_payload_keeps_hidden_form_token() -> None:
    payload = build_form_payload(_fields(), _values())

    assert _values_for("formtoken", payload) == ["TOKEN"]
    assert _values_for("formtokenid", payload) == ["TOKEN"]


def test_payload_omits_checkbox_when_disabled() -> None:
    payload = build_form_payload(_fields(), _values(turn_off_ups=False))

    assert _values_for("enableShutdownUPSCheckBox", payload) == []


def test_payload_sets_checkbox_when_enabled() -> None:
    payload = build_form_payload(_fields(), _values(turn_off_ups=True))

    assert _values_for("enableShutdownUPSCheckBox", payload) == ["on"]


def test_payload_rejects_unknown_mode() -> None:
    with pytest.raises(ValueError, match="unknown power failure mode"):
        _values(mode="whenever")


def test_payload_rejects_runtime_limit_above_maximum() -> None:
    with pytest.raises(ValueError, match="runtime limit out of range"):
        _values(runtime_limit=481)


def test_payload_rejects_os_shutdown_not_offered() -> None:
    with pytest.raises(ValueError, match="not offered"):
        _values(os_shutdown_seconds=90)


def test_payload_rejects_empty_command_file() -> None:
    with pytest.raises(ValueError, match="command file must be set"):
        _values(command_file="")


def test_payload_rejects_negative_app_delay() -> None:
    with pytest.raises(ValueError, match="must not be negative"):
        _values(application_delay_seconds=-1)


def test_payload_rejects_time_on_battery_out_of_range() -> None:
    with pytest.raises(ValueError, match="time on battery out of range"):
        _values(time_on_battery=10000)


def test_parse_ignores_fields_of_other_forms() -> None:
    html = (
        '<form id="localeForm"><select name="locale"><option value="de" selected>DE</option></select></form>'
        '<form id="formpageform"><input type="hidden" name="formtoken" value="T"/></form>'
        '<form id="logoutForm"><input type="hidden" name="logout" value="1"/></form>'
    )

    assert parse_form_fields(html) == [("formtoken", "T")]
