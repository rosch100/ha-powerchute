"""Automatic calibration of the shutdown settings, shared by PowerChute and PowerMaster+.

SSOT: rosch100/ha-integration-common, modules/shutdown_calibration.py. Every consumer keeps an
identical copy at custom_components/<domain>/shutdown_calibration.py; the CI job
"Shared config drift" fails when a copy differs. Change this file here, then copy it.

Pure Python: no Home Assistant imports, so the same code runs in every integration. The
device-specific parts (choices, limits, settings and their write) stay in the integration.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Final, Literal

# Where the OS shutdown time comes from: set by the user, measured, read from the device,
# or the default because no usable value exists.
OsShutdownSource = Literal["manual", "measured", "device", "default"]

# A failed write is retried after this many seconds; each further failure doubles the wait.
RETRY_FIRST_SECONDS: Final = 30
RETRY_MAX_SECONDS: Final = 600


def choice_at_least(seconds: int, choices: Sequence[int]) -> int | None:
    """Return the smallest choice that covers `seconds`; None if none does.

    `choices` must be sorted in ascending order.
    """
    for choice in choices:
        if choice >= seconds:
            return choice
    return None


def os_shutdown_seconds(
    manual: int | None,
    device: int | None,
    choices: Sequence[int],
    default: int,
    measured: int | None = None,
) -> tuple[int, OsShutdownSource]:
    """Return the OS shutdown time and where it comes from.

    Priority: manual, then measured (rounded up to a choice), then device (exact choice),
    then default. Pass `measured` only when the options ask for the measurement; otherwise
    leave it None so a device value is not overridden.
    """
    if manual is not None:
        return manual, "manual"
    if measured is not None:
        choice = choice_at_least(measured, choices)
        if choice is not None:
            return choice, "measured"
        return default, "default"
    if device is not None and device in choices:
        return device, "device"
    return default, "default"


class RetryBackoff:
    """Decides when the next write may be attempted after failures.

    The first retry waits RETRY_FIRST_SECONDS, each further failure doubles the wait up to
    RETRY_MAX_SECONDS. `clock` is injectable so tests need no real waiting.
    """

    def __init__(
        self,
        clock: Callable[[], float],
        first: int = RETRY_FIRST_SECONDS,
        maximum: int = RETRY_MAX_SECONDS,
    ) -> None:
        self._clock = clock
        self._first = first
        self._maximum = maximum
        self._failures = 0
        self._next_attempt = 0.0

    @property
    def failures(self) -> int:
        """Number of failures since the last success."""
        return self._failures

    def ready(self) -> bool:
        """True when the wait after the last failure is over."""
        return self._clock() >= self._next_attempt

    def record_failure(self) -> int:
        """Count a failure, start the wait, and return it in seconds."""
        self._failures += 1
        delay = min(self._first * 2 ** (self._failures - 1), self._maximum)
        self._next_attempt = self._clock() + delay
        return delay

    def reset(self) -> None:
        """A write succeeded or nothing needs writing: the next write is not delayed."""
        self._failures = 0
        self._next_attempt = 0.0


class ProblemLog:
    """Logs a problem once per category; the same problem on the next polls stays silent."""

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger
        self._problems: dict[str, str] = {}

    def report(self, category: str, problem: str) -> None:
        """Log `problem` unless the same text is already reported for `category`."""
        if self._problems.get(category) != problem:
            self._logger.warning("%s", problem)
            self._problems[category] = problem

    def clear(self, category: str) -> None:
        """The problem of `category` is gone; a later one is logged again."""
        self._problems.pop(category, None)
