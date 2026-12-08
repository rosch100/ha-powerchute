"""Values from fractional readings are rounded up, so the runtime limit covers the delay."""

from __future__ import annotations

import pytest
from custom_components.powerchute.const import (
    CONF_ASSUMED_OS_SHUTDOWN,
    CONF_COMMAND_FILE,
    CONF_SAFETY_MARGIN,
    CONF_TURN_OFF_UPS,
    OS_SHUTDOWN_DEVICE,
)
from custom_components.powerchute.sensor import _recommended_runtime_limit
from custom_components.powerchute.services import build_shutdown_values
from custom_components.powerchute.shutdown_recommendation import (
    recommended_runtime_limit,
)
from homeassistant.exceptions import ServiceValidationError

OPTIONS = {
    CONF_ASSUMED_OS_SHUTDOWN: 180,
    CONF_SAFETY_MARGIN: 180,
    CONF_TURN_OFF_UPS: True,
    CONF_COMMAND_FILE: "host-shutdown.cmd",
}


def _data(delay: str) -> dict[str, str]:
    return {
        "shutdown_type": "shutdown",
        "os_shutdown_delay": delay,
        "time_on_battery_threshold": "0",
    }


@pytest.mark.parametrize(
    ("delay", "expected"), [("100", 100), ("100.0", 100), ("100.5", 101)]
)
def test_service_rounds_delay_up_only_when_fractional(
    delay: str, expected: int
) -> None:
    values = build_shutdown_values(_data(delay), OPTIONS)

    assert values.application_delay_seconds == expected
    assert values.runtime_limit == recommended_runtime_limit(expected, 180, 180)


def test_time_on_battery_is_not_rounded_up() -> None:
    data = {**_data("100"), "time_on_battery_threshold": "30.5"}

    assert build_shutdown_values(data, OPTIONS).time_on_battery == 30


def test_sensor_and_service_agree_on_fractional_delay() -> None:
    sensor_value = _recommended_runtime_limit(_data("100.5"), OPTIONS)
    service_value = build_shutdown_values(_data("100.5"), OPTIONS).runtime_limit

    assert sensor_value == service_value


def test_build_shutdown_values_refuses_guessed_os_shutdown() -> None:
    options = {**OPTIONS, CONF_ASSUMED_OS_SHUTDOWN: OS_SHUTDOWN_DEVICE}
    with pytest.raises(ServiceValidationError, match="usable OS shutdown time"):
        build_shutdown_values(_data("100"), options)
