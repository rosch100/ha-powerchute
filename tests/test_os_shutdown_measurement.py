"""Tests of modules/os_shutdown_measurement.py."""

from __future__ import annotations

import pytest
from custom_components.powerchute.os_shutdown_measurement import (
    METHOD_HASSOS_JOURNAL,
    apply_measurement,
    empty_measurement_state,
    is_valid_ping_target,
    measurement_store_key,
    parse_host_log_shutdown_seconds,
)


def test_empty_measurement_state_has_no_seconds() -> None:
    state = empty_measurement_state()
    assert state["seconds"] is None
    assert state["pending"] is False


def test_measurement_store_key() -> None:
    assert measurement_store_key("powerchute", "abc") == "powerchute_os_shutdown_abc"


@pytest.mark.parametrize(
    ("target", "ok"),
    [
        ("192.168.1.10", True),
        ("nas.local", True),
        ("host-1.example.com", True),
        ("", False),
        ("-c", False),
        ("evil;rm", False),
        ("host with space", False),
    ],
)
def test_is_valid_ping_target(target: str, ok: bool) -> None:
    assert is_valid_ping_target(target) is ok


def test_parse_host_log_shutdown_seconds() -> None:
    log = """
2026-03-08 10:00:00 host kernel: boot continues
2026-03-08 10:05:00 host systemd[1]: Stopping User Manager...
2026-03-08 10:05:12 host systemd[1]: Reached target Shutdown.
2026-03-08 10:05:15 host systemd[1]: Powering off.
"""
    result = parse_host_log_shutdown_seconds(log)
    assert result is not None
    assert result.seconds == 3
    assert result.method == METHOD_HASSOS_JOURNAL


def test_parse_prefers_shutdown_target_over_earlier_stopping() -> None:
    """An unrelated earlier service stop must not inflate the measurement."""
    log = (
        "2026-03-08 10:00:00 host systemd[1]: Stopping Some Service...\n"
        "2026-03-08 10:05:12 host systemd[1]: Reached target Shutdown.\n"
        "2026-03-08 10:05:15 host systemd[1]: Powering off.\n"
    )
    result = parse_host_log_shutdown_seconds(log)
    assert result is not None
    assert result.seconds == 3


def test_parse_host_log_rejects_empty_and_missing_shutdown() -> None:
    assert parse_host_log_shutdown_seconds("") is None
    assert (
        parse_host_log_shutdown_seconds(
            "2026-03-08 10:00:00 host kernel: nothing relevant\n"
        )
        is None
    )


def test_apply_measurement_clears_pending() -> None:
    state = empty_measurement_state()
    state["pending"] = True
    result = parse_host_log_shutdown_seconds(
        "2026-03-08 10:05:00 host systemd[1]: Stopping services\n"
        "2026-03-08 10:05:40 host systemd[1]: Powering off.\n"
    )
    assert result is not None
    updated = apply_measurement(state, result, "2026-03-08T10:06:00+00:00")
    assert updated["seconds"] == 40
    assert updated["pending"] is False
    assert updated["measured_at"] == "2026-03-08T10:06:00+00:00"


def test_parse_accepts_zulu_and_compact_offsets() -> None:
    log = (
        "2026-03-08T10:05:00Z host systemd[1]: Stopping User Manager\n"
        "2026-03-08T10:05:20+0100 host systemd[1]: Powering off.\n"
    )
    result = parse_host_log_shutdown_seconds(log)
    assert result is not None
    assert result.seconds >= 1


def test_parse_rejects_unreasonable_duration() -> None:
    log = (
        "2026-03-08 10:00:00 host systemd[1]: Stopping services\n"
        "2026-03-08 12:00:00 host systemd[1]: Powering off.\n"
    )
    assert parse_host_log_shutdown_seconds(log) is None


def test_parse_accepts_timestamp_only_supervisor_lines() -> None:
    log = (
        "2026-03-08 10:05:00 Stopping User Manager...\n"
        "2026-03-08 10:05:12 Reached target Shutdown.\n"
        "2026-03-08 10:05:18 Powering off.\n"
    )
    result = parse_host_log_shutdown_seconds(log)
    assert result is not None
    assert result.seconds == 6


def test_parse_rejects_plain_lines_without_timestamps() -> None:
    log = "Stopping User Manager...\nReached target Shutdown.\nPowering off.\n"
    assert parse_host_log_shutdown_seconds(log) is None


def test_parse_skips_invalid_timestamp_text() -> None:
    log = (
        "2026-13-40 10:00:00 host systemd[1]: Stopping services\n"
        "2026-03-08 10:05:00 host systemd[1]: Stopping User Manager\n"
        "2026-03-08 10:05:10 host systemd[1]: Powering off.\n"
    )
    result = parse_host_log_shutdown_seconds(log)
    assert result is not None
    assert result.seconds == 10
