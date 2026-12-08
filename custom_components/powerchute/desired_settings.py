"""The shutdown settings PowerChute should have, calculated from the current readings.

No network access and nothing is written here. Errors are ValueError with a message
that can be shown to the user.
"""

from __future__ import annotations

import math
from typing import Any, Final

from . import shutdown_calibration
from .client import parse_number
from .const import (
    CONF_ASSUMED_OS_SHUTDOWN,
    CONF_COMMAND_FILE,
    CONF_SAFETY_MARGIN,
    CONF_TURN_OFF_UPS,
    OS_SHUTDOWN_DEVICE,
    OS_SHUTDOWN_MEASURED,
)
from .shutdown_calibration import OsShutdownSource
from .shutdown_recommendation import (
    ASSUMED_OS_SHUTDOWN,
    OS_SHUTDOWN_CHOICES,
    recommended_runtime_limit,
)
from .shutdown_settings_form import ShutdownValues

_MODE: Final = "run_limit"


def _number(data: dict[str, Any], key: str) -> float:
    value = parse_number(data.get(key))
    if value is None:
        raise ValueError(
            f"PowerChute value {key} is not known yet; try again after the next update"
        )
    return value


def os_shutdown_seconds(
    data: dict[str, Any], options: dict[str, Any]
) -> tuple[int, OsShutdownSource]:
    """Return the OS shutdown time and where it comes from.

    Manual option values win. "measured" uses the store value when present. "device" uses
    the PowerChute page value when it is a known choice. Otherwise the default applies.
    """
    option = options[CONF_ASSUMED_OS_SHUTDOWN]
    device = parse_number(data.get("os_shutdown_countdown"))
    device_int = None if device is None else int(device)
    if option == OS_SHUTDOWN_MEASURED:
        measured = parse_number(data.get("measured_os_shutdown_seconds"))
        return shutdown_calibration.os_shutdown_seconds(
            None,
            None,
            OS_SHUTDOWN_CHOICES,
            ASSUMED_OS_SHUTDOWN,
            measured=None if measured is None else int(measured),
        )
    if option == OS_SHUTDOWN_DEVICE:
        return shutdown_calibration.os_shutdown_seconds(
            None,
            device_int,
            OS_SHUTDOWN_CHOICES,
            ASSUMED_OS_SHUTDOWN,
        )
    return shutdown_calibration.os_shutdown_seconds(
        int(option),
        device_int,
        OS_SHUTDOWN_CHOICES,
        ASSUMED_OS_SHUTDOWN,
    )


def desired_runtime_limit(data: dict[str, Any], options: dict[str, Any]) -> int:
    """Runtime limit: application delay + OS shutdown time + safety margin."""
    # Rounded up: rounding down could leave the limit below the application delay.
    delay = math.ceil(_number(data, "os_shutdown_delay"))
    os_seconds, _ = os_shutdown_seconds(data, options)
    return recommended_runtime_limit(delay, os_seconds, options[CONF_SAFETY_MARGIN])


def desired_shutdown_values(
    data: dict[str, Any], options: dict[str, Any]
) -> ShutdownValues:
    """All values of the shutdown settings page that the integration writes."""
    shutdown_type = data.get("shutdown_type")
    if shutdown_type is None:
        raise ValueError(
            "PowerChute value shutdown_type is not known yet; try again after the next update"
        )
    delay = math.ceil(_number(data, "os_shutdown_delay"))
    time_on_battery = int(_number(data, "time_on_battery_threshold"))
    os_seconds, _ = os_shutdown_seconds(data, options)
    return ShutdownValues(
        mode=_MODE,
        time_on_battery=time_on_battery,
        runtime_limit=recommended_runtime_limit(
            delay, os_seconds, options[CONF_SAFETY_MARGIN]
        ),
        shutdown_type=shutdown_type,
        turn_off_ups=options[CONF_TURN_OFF_UPS],
        os_shutdown_seconds=os_seconds,
        command_file=options[CONF_COMMAND_FILE],
        application_delay_seconds=delay,
    )


def differs_from_device(data: dict[str, Any], desired: ShutdownValues) -> bool:
    """True when PowerChute does not show the desired values (or any value is unknown)."""
    if data.get("shutdown_mode") != _MODE:
        return True
    runtime = parse_number(data.get("low_runtime_threshold"))
    os_shutdown = parse_number(data.get("os_shutdown_countdown"))
    delay = parse_number(data.get("os_shutdown_delay"))
    if runtime is None or os_shutdown is None or delay is None:
        return True
    return (
        math.ceil(runtime) != desired.runtime_limit
        or math.ceil(os_shutdown) != desired.os_shutdown_seconds
        or math.ceil(delay) != desired.application_delay_seconds
    )
