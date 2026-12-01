"""Calculations for the automatic shutdown settings. No network access; nothing is written."""

from __future__ import annotations

from typing import Final

from .shutdown_calibration import choice_at_least

# Choices of "Zeit für das Herunterfahren des Betriebssystems" on the PowerChute page (seconds).
OS_SHUTDOWN_CHOICES: Final[tuple[int, ...]] = (60, 120, 180, 240)

# Smallest and largest values the "Wenn Laufzeitgrenzwert erreicht wird" field accepts
# (seconds). The page marks the field with min="120.0" and max="480.0".
MIN_RUNTIME_LIMIT: Final = 120
MAX_RUNTIME_LIMIT: Final = 480

# Safety margin on top of the shutdown time (seconds); default of the options.
SAFETY_MARGIN: Final = 180

# Shutdown time of the operating system until a measured value exists (seconds).
ASSUMED_OS_SHUTDOWN: Final = 180


def os_shutdown_choice(seconds: int) -> int:
    """Return the smallest choice of the PowerChute page that covers `seconds`."""
    choice = choice_at_least(seconds, OS_SHUTDOWN_CHOICES)
    if choice is not None:
        return choice
    raise ValueError(
        f"OS shutdown time {seconds}s exceeds the largest PowerChute choice "
        f"({OS_SHUTDOWN_CHOICES[-1]}s)"
    )


def recommended_runtime_limit(
    application_delay_seconds: int,
    os_shutdown_seconds: int = ASSUMED_OS_SHUTDOWN,
    safety_margin_seconds: int = SAFETY_MARGIN,
) -> int:
    """Runtime limit in seconds: application delay + OS shutdown + safety margin.

    Raises ValueError if the result is outside the range the PowerChute page accepts.
    """
    total = (
        application_delay_seconds
        + os_shutdown_choice(os_shutdown_seconds)
        + safety_margin_seconds
    )
    if application_delay_seconds < 0:
        raise ValueError(
            f"application delay must not be negative: {application_delay_seconds}s"
        )
    if total < MIN_RUNTIME_LIMIT:
        raise ValueError(
            f"Recommended runtime limit {total}s is below the minimum "
            f"({MIN_RUNTIME_LIMIT}s)"
        )
    if total > MAX_RUNTIME_LIMIT:
        raise ValueError(
            f"Recommended runtime limit {total}s exceeds the maximum "
            f"({MAX_RUNTIME_LIMIT}s)"
        )
    return total
