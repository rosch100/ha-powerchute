"""The shared shutdown calibration module (copied from ha-integration-common), as used here."""

from __future__ import annotations

import logging

import pytest
from custom_components.powerchute.shutdown_calibration import (
    RETRY_FIRST_SECONDS,
    RETRY_MAX_SECONDS,
    ProblemLog,
    RetryBackoff,
    choice_at_least,
    os_shutdown_seconds,
)

CHOICES = (60, 120, 180, 240)


@pytest.mark.parametrize(
    ("seconds", "expected"), [(0, 60), (60, 60), (61, 120), (240, 240), (241, None)]
)
def test_choice_at_least(seconds: int, expected: int | None) -> None:
    assert choice_at_least(seconds, CHOICES) == expected


def test_manual_value_wins_over_the_device() -> None:
    assert os_shutdown_seconds(120, 240, CHOICES, 180) == (120, "manual")


def test_manual_value_wins_over_measured() -> None:
    assert os_shutdown_seconds(120, 240, CHOICES, 180, measured=90) == (120, "manual")


def test_measured_rounds_up_before_device() -> None:
    assert os_shutdown_seconds(None, 240, CHOICES, 180, measured=61) == (
        120,
        "measured",
    )


def test_unusable_measured_gives_the_default() -> None:
    assert os_shutdown_seconds(None, 240, CHOICES, 180, measured=241) == (
        180,
        "default",
    )


def test_device_value_is_used_when_it_is_a_choice() -> None:
    assert os_shutdown_seconds(None, 240, CHOICES, 180) == (240, "device")


def test_device_value_outside_the_choices_gives_the_default() -> None:
    assert os_shutdown_seconds(None, 90, CHOICES, 180) == (180, "default")


def test_missing_device_value_gives_the_default() -> None:
    assert os_shutdown_seconds(None, None, CHOICES, 180) == (180, "default")


def test_retry_waits_double_up_to_the_maximum() -> None:
    now = {"t": 0.0}
    backoff = RetryBackoff(clock=lambda: now["t"])

    delays = [backoff.record_failure() for _ in range(6)]

    assert delays[0] == RETRY_FIRST_SECONDS
    assert delays[1] == 2 * RETRY_FIRST_SECONDS
    assert delays[-1] == RETRY_MAX_SECONDS
    assert backoff.failures == 6


def test_backoff_is_ready_after_the_wait_and_reset_clears_it() -> None:
    now = {"t": 100.0}
    backoff = RetryBackoff(clock=lambda: now["t"])
    assert backoff.ready()

    backoff.record_failure()
    assert not backoff.ready()
    now["t"] += RETRY_FIRST_SECONDS
    assert backoff.ready()

    backoff.reset()
    assert backoff.failures == 0
    assert backoff.ready()


def test_problem_log_reports_each_problem_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    problems = ProblemLog(logging.getLogger("test"))

    with caplog.at_level(logging.WARNING):
        problems.report("write", "no answer")
        problems.report("write", "no answer")
        problems.report("write", "other answer")
        problems.clear("write")
        problems.report("write", "other answer")

    assert caplog.messages == ["no answer", "other answer", "other answer"]
