"""Tests for the shutdown calculations."""

from __future__ import annotations

import pytest
from custom_components.powerchute.const import (
    CONF_ASSUMED_OS_SHUTDOWN,
    CONF_SAFETY_MARGIN,
    DEFAULT_OPTIONS,
)
from custom_components.powerchute.sensor import _recommended_runtime_limit
from custom_components.powerchute.shutdown_recommendation import (
    ASSUMED_OS_SHUTDOWN,
    SAFETY_MARGIN,
    os_shutdown_choice,
    recommended_runtime_limit,
)

DEFAULTS = DEFAULT_OPTIONS


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(1, 60), (60, 60), (61, 120), (180, 180), (181, 240), (240, 240)],
)
def test_os_shutdown_choice_rounds_up(seconds: int, expected: int) -> None:
    assert os_shutdown_choice(seconds) == expected


def test_os_shutdown_choice_rejects_too_long() -> None:
    with pytest.raises(ValueError, match="exceeds the largest"):
        os_shutdown_choice(241)


def test_runtime_limit_is_app_delay_plus_os_plus_margin() -> None:
    assert recommended_runtime_limit(0) == 0 + ASSUMED_OS_SHUTDOWN + SAFETY_MARGIN
    assert recommended_runtime_limit(30) == 30 + 180 + 180


def test_runtime_limit_uses_rounded_os_choice() -> None:
    assert recommended_runtime_limit(0, os_shutdown_seconds=61) == 120 + SAFETY_MARGIN


def test_runtime_limit_rejects_values_above_maximum() -> None:
    with pytest.raises(ValueError, match="exceeds the maximum"):
        recommended_runtime_limit(200)


def test_sensor_value_uses_application_delay() -> None:
    assert _recommended_runtime_limit({"os_shutdown_delay": "30"}, DEFAULTS) == 390


def test_sensor_value_uses_options() -> None:
    options = {**DEFAULTS, CONF_SAFETY_MARGIN: 120, CONF_ASSUMED_OS_SHUTDOWN: 60}
    assert _recommended_runtime_limit({"os_shutdown_delay": "30"}, options) == 210


def test_sensor_value_is_unknown_without_application_delay() -> None:
    assert _recommended_runtime_limit({}, DEFAULTS) is None
    assert _recommended_runtime_limit({"os_shutdown_delay": "---"}, DEFAULTS) is None
