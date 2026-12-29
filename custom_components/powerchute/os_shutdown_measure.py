"""Persist and obtain a measured OS shutdown duration (shared by PowerChute and PowerMaster+).

SSOT: rosch100/ha-integration-common, modules/os_shutdown_measure.py. Every consumer keeps
an identical copy at custom_components/<domain>/os_shutdown_measure.py; the CI drift check
fails when a copy differs. Uses Home Assistant helpers (Store, Supervisor); covered by
consumer integration tests.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .os_shutdown_measurement import (
    MEASUREMENT_STORAGE_VERSION,
    METHOD_GUIDED,
    METHOD_HASSOS_JOURNAL,
    METHOD_PING,
    PING_TIMEOUT_SECONDS,
    MeasurementResult,
    apply_measurement,
    empty_measurement_state,
    is_valid_ping_target,
    measurement_store_key,
    parse_host_log_shutdown_seconds,
)

_LOGGER = logging.getLogger(__name__)

# Supervisor defaults to the last 100 plain lines, which have no timestamps.
# Request a longer timestamped tail of the previous boot so shutdown can be parsed.
HOST_LOG_LINES = 1000
GUIDED_REQUIRES_SUPERVISOR = (
    "Guided OS shutdown measurement requires Home Assistant OS. "
    "Set a ping target to measure on other installs."
)


def os_shutdown_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Persistent measurement record for one config entry."""
    return Store(
        hass,
        MEASUREMENT_STORAGE_VERSION,
        measurement_store_key(DOMAIN, entry_id),
    )


async def async_load_measurement_state(
    store: Store[dict[str, Any]],
) -> dict[str, Any]:
    """Load the store or return an empty measurement state."""
    stored = await store.async_load()
    return stored if isinstance(stored, dict) else empty_measurement_state()


def measurement_sensor_values(state: dict[str, Any]) -> dict[str, Any]:
    """Flat coordinator keys for the measured-OS-shutdown sensor."""
    values: dict[str, Any] = {}
    if state.get("seconds") is not None:
        values["measured_os_shutdown_seconds"] = str(state["seconds"])
    if state.get("measured_at") is not None:
        values["measured_os_shutdown_at"] = state["measured_at"]
    if state.get("method") is not None:
        values["measured_os_shutdown_method"] = state["method"]
    return values


def _clear_ping(state: dict[str, Any]) -> dict[str, Any]:
    return {
        **state,
        "pending": False,
        "ping_started_at": None,
        "ping_target": None,
    }


async def async_fetch_previous_boot_host_logs(
    hass: HomeAssistant, *, source: str
) -> str | None:
    """Return timestamped host logs of the previous boot via Supervisor, or None."""
    if not is_hassio(hass):
        return None
    # Imported lazily: importing homeassistant.components.hassio loads the full
    # integration package and is not safe at module import time in all environments.
    from aiohasupervisor import SupervisorError
    from aiohasupervisor.models import LogFormat, LogsOptions
    from homeassistant.components.hassio import get_supervisor_client

    # `source` remains in the signature for callers; the public client sets its own
    # X-Hass-Source header.
    _ = source
    try:
        client = get_supervisor_client(hass)
        stream = await client.host.logs(
            LogsOptions(
                format=LogFormat.TIMESTAMP,
                lines=HOST_LOG_LINES,
                no_colors=True,
            ),
            boot=-1,
        )
        lines = [line async for line in stream]
    except (SupervisorError, RuntimeError, OSError) as err:
        _LOGGER.warning("Supervisor host logs unavailable: %s", err)
        return None
    if not lines:
        return None
    return "\n".join(lines)


async def async_try_record_from_host_logs(
    hass: HomeAssistant,
    store: Store[dict[str, Any]],
    state: dict[str, Any],
    *,
    source: str,
    method: str = METHOD_HASSOS_JOURNAL,
) -> dict[str, Any]:
    """Parse previous-boot host logs and persist a measurement when possible."""
    log_text = await async_fetch_previous_boot_host_logs(hass, source=source)
    if log_text is None:
        return state
    result = parse_host_log_shutdown_seconds(log_text, method=method)
    if result is None:
        return state
    updated = apply_measurement(state, result, dt_util.utcnow().isoformat())
    await store.async_save(updated)
    return updated


def ensure_guided_measurement_available(hass: HomeAssistant) -> None:
    """Raise when a guided run cannot finish because Supervisor is missing."""
    if not is_hassio(hass):
        raise ValueError(GUIDED_REQUIRES_SUPERVISOR)


async def async_mark_guided_pending(
    store: Store[dict[str, Any]], state: dict[str, Any]
) -> dict[str, Any]:
    """Mark a guided measurement as in progress."""
    updated = {**state, "pending": True, "ping_started_at": None, "ping_target": None}
    await store.async_save(updated)
    return updated


async def async_start_ping_measurement(
    store: Store[dict[str, Any]],
    state: dict[str, Any],
    target: str,
) -> dict[str, Any]:
    """Remember ping target and start time; progress happens on later polls."""
    if not is_valid_ping_target(target):
        raise ValueError(f"Invalid ping target for OS shutdown measurement: {target}")
    updated = {
        **state,
        "pending": True,
        "ping_target": target.strip(),
        "ping_started_at": dt_util.utcnow().isoformat(),
    }
    await store.async_save(updated)
    return updated


async def _async_host_replies(host: str) -> bool:
    """True when one ICMP echo request to `host` succeeds."""
    try:
        process = await asyncio.create_subprocess_exec(
            "ping",
            "-c",
            "1",
            "-W",
            "1",
            host,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return False
    return await process.wait() == 0


async def async_progress_ping_measurement(
    store: Store[dict[str, Any]],
    state: dict[str, Any],
    *,
    timeout: int = PING_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """One poll step: finish when unreachable, or clear pending after timeout."""
    target = state.get("ping_target")
    started_raw = state.get("ping_started_at")
    if not isinstance(target, str) or not target or not isinstance(started_raw, str):
        return state
    if not is_valid_ping_target(target):
        cleared = _clear_ping(state)
        await store.async_save(cleared)
        return cleared
    started = dt_util.parse_datetime(started_raw)
    if started is None:
        cleared = _clear_ping(state)
        await store.async_save(cleared)
        return cleared
    elapsed = int((dt_util.utcnow() - started).total_seconds())
    if elapsed >= timeout:
        cleared = _clear_ping(state)
        await store.async_save(cleared)
        return cleared
    if await _async_host_replies(target):
        return state
    updated = apply_measurement(
        state,
        MeasurementResult(
            seconds=max(1, elapsed),
            method=METHOD_PING,
            raw_note=f"unreachable:{target}",
        ),
        dt_util.utcnow().isoformat(),
    )
    await store.async_save(updated)
    return updated


async def async_complete_guided_if_pending(
    hass: HomeAssistant,
    store: Store[dict[str, Any]],
    state: dict[str, Any],
    *,
    source: str,
) -> dict[str, Any]:
    """After reboot, finish a guided run via host logs when pending."""
    if not state.get("pending") or state.get("ping_target"):
        return state
    if not is_hassio(hass):
        cleared = _clear_ping(state)
        await store.async_save(cleared)
        _LOGGER.warning(
            "Cleared a pending guided OS shutdown measurement because "
            "Supervisor host logs are unavailable"
        )
        return cleared
    return await async_try_record_from_host_logs(
        hass, store, state, source=source, method=METHOD_GUIDED
    )
