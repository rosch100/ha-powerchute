"""Pure helpers for measuring OS shutdown duration (shared by PowerChute and PowerMaster+).

SSOT: rosch100/ha-integration-common, modules/os_shutdown_measurement.py. Every consumer keeps
an identical copy at custom_components/<domain>/os_shutdown_measurement.py; the CI drift check
fails when a copy differs. No Home Assistant imports.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

METHOD_HASSOS_JOURNAL: Final = "hassos_journal"
METHOD_GUIDED: Final = "guided"
METHOD_PING: Final = "ping"

MEASUREMENT_STORAGE_VERSION: Final = 1

# Reject absurd parse results (mis-read full uptime or empty span).
MIN_REASONABLE_SHUTDOWN_SECONDS: Final = 1
MAX_REASONABLE_SHUTDOWN_SECONDS: Final = 3600

# Ping observer defaults (seconds).
PING_INTERVAL_SECONDS: Final = 1
PING_TIMEOUT_SECONDS: Final = 600

_TIMESTAMP_RE = re.compile(
    r"(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
)
_SHUTDOWN_START_RE = re.compile(
    r"stopping|shutting down|powering off|power-off|power off|"
    r"halt target|reboot|reached target (?:shutdown|final power|"
    r"poweroff|umount)",
    re.IGNORECASE,
)
# Definitive systemd shutdown signals. When present, the first such line
# starts the measurement; an unrelated early "stopping ..." line from some
# service must not inflate the measured shutdown duration.
_SHUTDOWN_TARGET_RE = re.compile(
    r"reached target (?:shutdown|final power off|power-?off|halt)"
    r"|\b(?:poweroff|halt|shutdown)\.target\b",
    re.IGNORECASE,
)

_PING_TARGET_RE = re.compile(
    r"^(?:"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"|\d{1,3}(?:\.\d{1,3}){3}"
    r"|\[?[A-Fa-f0-9:]+\]?"
    r")$"
)


@dataclass(frozen=True)
class MeasurementResult:
    """One successful measurement of OS shutdown duration."""

    seconds: int
    method: str
    raw_note: str | None = None


def empty_measurement_state() -> dict[str, Any]:
    """Initial store content before any measurement."""
    return {
        "seconds": None,
        "measured_at": None,
        "method": None,
        "raw_note": None,
        "pending": False,
        "ping_started_at": None,
        "ping_target": None,
    }


def measurement_store_key(domain: str, entry_id: str) -> str:
    """Store filename fragment for one config entry."""
    return f"{domain}_os_shutdown_{entry_id}"


def is_valid_ping_target(target: str) -> bool:
    """True when `target` is a safe hostname or IP for a single ping argv."""
    cleaned = target.strip()
    if not cleaned or len(cleaned) > 253 or cleaned.startswith("-"):
        return False
    return _PING_TARGET_RE.fullmatch(cleaned) is not None


def _parse_timestamp(text: str) -> datetime | None:
    match = _TIMESTAMP_RE.search(text)
    if match is None:
        return None
    raw = match.group("ts").replace(" ", "T", 1)
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    elif re.search(r"[+-]\d{4}$", raw):
        raw = raw[:-2] + ":" + raw[-2:]
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def parse_host_log_shutdown_seconds(
    log_text: str, *, method: str = METHOD_HASSOS_JOURNAL
) -> MeasurementResult | None:
    """Derive shutdown duration from a previous-boot host log.

    The first systemd shutdown-target line starts the measurement when one
    is present; otherwise the first broadly shutdown-looking line does.
    The end is the last timestamp at or after the start. Returns None when
    the span cannot be determined or is outside a reasonable range.
    """
    if not log_text or not log_text.strip():
        return None

    entries: list[tuple[datetime, str]] = []
    for line in log_text.splitlines():
        ts = _parse_timestamp(line)
        if ts is not None:
            entries.append((ts, line.strip()))

    start_entry = next(
        (entry for entry in entries if _SHUTDOWN_TARGET_RE.search(entry[1])),
        None,
    )
    if start_entry is None:
        start_entry = next(
            (entry for entry in entries if _SHUTDOWN_START_RE.search(entry[1])),
            None,
        )
    if start_entry is None:
        return None

    start, start_line = start_entry
    end_entries = [entry for entry in entries if entry[0] >= start]
    end, end_line = end_entries[-1]

    seconds = max(1, math.ceil((end - start).total_seconds()))
    if not (
        MIN_REASONABLE_SHUTDOWN_SECONDS <= seconds <= MAX_REASONABLE_SHUTDOWN_SECONDS
    ):
        return None

    note = None
    if start_line and end_line:
        note = f"{start_line[:80]} … {end_line[:80]}"
    return MeasurementResult(seconds=seconds, method=method, raw_note=note)


def apply_measurement(
    state: dict[str, Any],
    result: MeasurementResult,
    measured_at: str,
) -> dict[str, Any]:
    """Return an updated store dict after a successful measurement."""
    return {
        **state,
        "seconds": result.seconds,
        "measured_at": measured_at,
        "method": result.method,
        "raw_note": result.raw_note,
        "pending": False,
        "ping_started_at": None,
        "ping_target": None,
    }
