"""Data update coordinator for PowerChute: reads the device and keeps the shutdown settings current."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any, Final

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ServiceValidationError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .client import (
    PowerChuteAuthError,
    PowerChuteClient,
    PowerChuteError,
    PowerChuteSelftestFailed,
    parse_number,
)
from .const import (
    CONF_AUTO_APPLY_SHUTDOWN_SETTINGS,
    CONF_ENABLE_SCHEDULED_SELFTEST,
    CONF_SELFTEST_INTERVAL_DAYS,
    DOMAIN,
    SCAN_INTERVAL,
    SELFTEST_RETRY_SECONDS,
    SELFTEST_STORAGE_VERSION,
    options_with_defaults,
)
from .desired_settings import (
    desired_shutdown_values,
    differs_from_device,
    os_shutdown_seconds,
)
from .diagnostic_actions import (
    diagnostic_actions_store,
    empty_diagnostic_actions_state,
    recorded_at,
    selftest_status_failed,
)
from .os_shutdown_measure import (
    async_complete_guided_if_pending,
    async_load_measurement_state,
    async_mark_guided_pending,
    async_progress_ping_measurement,
    async_start_ping_measurement,
    async_try_record_from_host_logs,
    ensure_guided_measurement_available,
    measurement_sensor_values,
    os_shutdown_store,
)
from .os_shutdown_measurement import empty_measurement_state
from .shutdown_calibration import ProblemLog, RetryBackoff
from .shutdown_settings_form import ShutdownValues

_LOGGER = logging.getLogger(__name__)

# The status page shows the battery runtime in minutes.
_MINUTES_TO_SECONDS: Final = 60


def _on_mains(data: dict[str, Any]) -> bool:
    """True when the UPS reports an input voltage; without mains the self test is skipped."""
    voltage = parse_number(data.get("InputVoltage"))
    return voltage is not None and voltage > 0


def _runtime_seconds(data: dict[str, Any]) -> int | None:
    minutes = parse_number(data.get("RuntimeRemaining"))
    return None if minutes is None else round(minutes * _MINUTES_TO_SECONDS)


def selftest_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Storage of the self test record of one entry; also used when the entry is removed."""
    return Store(hass, SELFTEST_STORAGE_VERSION, f"{DOMAIN}_selftest_{entry_id}")


def _record_is_valid(record: dict[str, Any]) -> bool:
    """Both times must be ISO time strings; the last test is missing until the first test."""
    due_from = record.get("due_from")
    last_test = record.get("last_test")
    if not isinstance(due_from, str) or dt_util.parse_datetime(due_from) is None:
        return False
    if last_test is None:
        return True
    return isinstance(last_test, str) and dt_util.parse_datetime(last_test) is not None


def _selftest_due(state: dict[str, Any], interval: timedelta) -> bool:
    base = dt_util.parse_datetime(state["last_test"] or state["due_from"])
    if base is None:
        raise ValueError("stored self test time is not a valid date")
    return dt_util.utcnow() - base >= interval


def _selftest_values(state: dict[str, Any]) -> dict[str, Any]:
    """Self test values for the sensors; values that do not exist yet stay out of the data."""
    values: dict[str, Any] = {}
    if state["last_test"] is not None:
        values["selftest_last_test"] = state["last_test"]
    if state["runtime_seconds"] is not None:
        values["selftest_runtime_seconds"] = str(state["runtime_seconds"])
    return values


def _action_values(state: dict[str, Any]) -> dict[str, Any]:
    """Command-file test values for the sensors."""
    values: dict[str, Any] = {}
    if state.get("last_command_file_test") is not None:
        values["last_command_file_test"] = state["last_command_file_test"]
    if state.get("last_command_file_test_result") is not None:
        values["last_command_file_test_result"] = state["last_command_file_test_result"]
    return values


class PowerChuteCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls the PowerChute pages once per interval and keeps the shutdown settings current."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: PowerChuteClient,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        # Monotonic time: the wait between write attempts is not affected by wall clock changes.
        self._write_backoff = RetryBackoff(clock=lambda: time.monotonic())
        self._problems = ProblemLog(_LOGGER)
        self._selftest_store = selftest_store(hass, entry.entry_id)
        self._actions_store = diagnostic_actions_store(hass, entry.entry_id)
        self._os_shutdown_store = os_shutdown_store(hass, entry.entry_id)
        # One self test at a time: the scheduled test and the service share this lock.
        self._selftest_lock = asyncio.Lock()
        # One measurement update at a time: poll and start share this lock.
        self._os_shutdown_lock = asyncio.Lock()
        # {"due_from": ISO time, "last_test": ISO time or None, "runtime_seconds": int or None}
        self._selftest_state: dict[str, Any] | None = None
        self._actions_state: dict[str, Any] | None = None
        self._os_shutdown_state: dict[str, Any] | None = None
        self._next_selftest = 0.0
        self._os_shutdown_logs_checked = False

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.client.get_data()
        except PowerChuteAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (PowerChuteError, aiohttp.ClientError, TimeoutError) as err:
            raise UpdateFailed(f"PowerChute not reachable: {err}") from err
        try:
            measurement = await self._async_refresh_os_shutdown_measurement()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("OS shutdown measurement refresh failed: %s", err)
            measurement = self._os_shutdown_state or empty_measurement_state()
        data.update(measurement_sensor_values(measurement))
        await self._async_keep_shutdown_settings_current(data)
        state = await self._async_load_selftest_state()
        await self._async_scheduled_selftest(data)
        data.update(_selftest_values(state))
        data.update(_action_values(await self._async_load_actions_state()))
        return data

    async def _async_load_os_shutdown_state(self) -> dict[str, Any]:
        if self._os_shutdown_state is None:
            self._os_shutdown_state = await async_load_measurement_state(
                self._os_shutdown_store
            )
        return self._os_shutdown_state

    async def _async_refresh_os_shutdown_measurement(self) -> dict[str, Any]:
        """Load measurement; on HassOS try host logs once or when a guided run is pending."""
        async with self._os_shutdown_lock:
            state = await self._async_load_os_shutdown_state()
            if state.get("pending") and state.get("ping_target"):
                state = await async_progress_ping_measurement(
                    self._os_shutdown_store, state
                )
                self._os_shutdown_state = state
                return state
            state = await async_complete_guided_if_pending(
                self.hass,
                self._os_shutdown_store,
                state,
                source="custom.powerchute",
            )
            self._os_shutdown_state = state
            if state.get("seconds") is not None and not state.get("pending"):
                return state
            if self._os_shutdown_logs_checked and not state.get("pending"):
                return state
            updated = await async_try_record_from_host_logs(
                self.hass,
                self._os_shutdown_store,
                state,
                source="custom.powerchute",
            )
            self._os_shutdown_logs_checked = True
            self._os_shutdown_state = updated
            return updated

    async def async_start_os_shutdown_measurement(
        self, *, ping_target: str | None = None
    ) -> None:
        """Start a guided measurement or arm a ping observer (progressed on polls)."""
        async with self._os_shutdown_lock:
            state = await self._async_load_os_shutdown_state()
            if ping_target:
                self._os_shutdown_state = await async_start_ping_measurement(
                    self._os_shutdown_store, state, ping_target
                )
                return
            ensure_guided_measurement_available(self.hass)
            self._os_shutdown_state = await async_mark_guided_pending(
                self._os_shutdown_store, state
            )
            self._os_shutdown_logs_checked = False

    async def _async_load_actions_state(self) -> dict[str, Any]:
        if self._actions_state is None:
            stored = await self._actions_store.async_load()
            self._actions_state = (
                stored if isinstance(stored, dict) else empty_diagnostic_actions_state()
            )
        return self._actions_state

    async def async_record_command_file_test(self, result: str) -> None:
        """Remember the command-file test API result for sensors."""
        state = await self._async_load_actions_state()
        state["last_command_file_test"] = recorded_at()
        state["last_command_file_test_result"] = result
        await self._actions_store.async_save(state)

    async def _async_load_selftest_state(self) -> dict[str, Any]:
        """Load the self test record; a new entry starts its first interval now.

        The first scheduled test therefore runs one interval after the setup, never
        directly after the installation. An invalid record is logged and replaced.
        """
        if self._selftest_state is None:
            stored = await self._selftest_store.async_load()
            if stored is not None and not _record_is_valid(stored):
                _LOGGER.warning(
                    "The stored battery self test record is invalid; "
                    "the interval starts again now"
                )
                stored = None
            if stored is None:
                stored = {
                    "due_from": dt_util.utcnow().isoformat(),
                    "last_test": None,
                    "runtime_seconds": None,
                }
                await self._selftest_store.async_save(stored)
            self._selftest_state = stored
        return self._selftest_state

    async def async_run_selftest(self) -> None:
        """Run the battery self test now (service), confirm it and record the runtime.

        Raises PowerChuteError when the test cannot be started, is not confirmed, or the
        UPS has no mains power.
        """
        async with self._selftest_lock:
            readings = await self.client.get_data()
            await self._async_run_selftest_locked(readings)

    async def _async_run_selftest_locked(self, readings: dict[str, Any]) -> None:
        state = await self._async_load_selftest_state()
        if not _on_mains(readings):
            raise PowerChuteError(
                "the battery self test needs mains power; try again when the UPS is on mains"
            )
        result = await self.client.async_run_battery_selftest()
        runtime_seconds: int | None = None
        try:
            runtime_seconds = _runtime_seconds(await self.client.get_data())
        except PowerChuteError as err:
            _LOGGER.warning(
                "PowerChute battery self test confirmed (%s), but the runtime could not be read: %s",
                result.date,
                err,
            )
        else:
            if runtime_seconds is None:
                _LOGGER.warning(
                    "PowerChute shows no battery runtime after the self test (%s)",
                    result.date,
                )
        state["last_test"] = dt_util.utcnow().isoformat()
        state["runtime_seconds"] = runtime_seconds
        await self._selftest_store.async_save(state)
        _LOGGER.info(
            "PowerChute battery self test confirmed: %s, status %r",
            result.date,
            result.status,
        )
        if selftest_status_failed(result.status):
            raise PowerChuteSelftestFailed(
                f"battery self test finished with status: {result.status}"
            )

    async def _async_scheduled_selftest(self, data: dict[str, Any]) -> None:
        """Run the self test when the interval has passed, with mains power present.

        A failed test is tried again after SELFTEST_RETRY_SECONDS, and reported once.
        Scheduled runs are opt-in (enable_scheduled_selftest); manual service/button
        still call async_run_selftest directly.
        """
        options = options_with_defaults(self.config_entry.options)
        if not options[CONF_ENABLE_SCHEDULED_SELFTEST]:
            return
        state = await self._async_load_selftest_state()
        interval = timedelta(days=options[CONF_SELFTEST_INTERVAL_DAYS])
        if not _selftest_due(state, interval):
            return
        if time.monotonic() < self._next_selftest:
            return
        if not _on_mains(data):
            _LOGGER.debug("PowerChute battery self test postponed: no mains power")
            return
        async with self._selftest_lock:
            # A service call may have run the test while this poll waited for the lock.
            if not _selftest_due(state, interval):
                return
            try:
                await self._async_run_selftest_locked(data)
            except PowerChuteSelftestFailed as err:
                # The test completed; sensors show the device failure — do not retry.
                self._problems.clear("selftest")
                _LOGGER.warning("PowerChute scheduled battery self test: %s", err)
            except PowerChuteError as err:
                self._next_selftest = time.monotonic() + SELFTEST_RETRY_SECONDS
                self._problems.report(
                    "selftest",
                    f"PowerChute battery self test failed ({err}); "
                    f"retrying in {SELFTEST_RETRY_SECONDS // 60} minutes",
                )
            else:
                self._problems.clear("selftest")

    def _desired_shutdown_for_auto_apply(
        self, data: dict[str, Any], options: dict[str, Any]
    ) -> ShutdownValues | None:
        """Return values to write, or None when this poll must skip the write."""
        try:
            desired = desired_shutdown_values(data, options)
        except ValueError as err:
            self._problems.report("calculation", str(err))
            return None
        _, source = os_shutdown_seconds(data, options)
        if source == "default":
            self._problems.report(
                "os_shutdown",
                "PowerChute does not report a usable OS shutdown time; "
                "automatic apply is skipped until the device reports one, "
                "a measurement exists, or the OS shutdown time is set in the options",
            )
            return None
        self._problems.clear("os_shutdown")
        if not differs_from_device(data, desired):
            self._write_backoff.reset()
            self._problems.clear("write")
            return None
        return desired

    async def _async_write_shutdown_settings(self, desired: ShutdownValues) -> None:
        """Apply calculated shutdown settings; failures only delay the next attempt."""
        try:
            await self.client.async_apply_shutdown_settings(desired)
        except (PowerChuteError, ServiceValidationError) as err:
            delay = self._write_backoff.record_failure()
            self._problems.report(
                "write",
                f"PowerChute did not take the shutdown settings ({err}); "
                f"retrying in {delay} s with the current values",
            )
            return
        self._write_backoff.reset()
        self._problems.clear("write")
        self._problems.clear("calculation")
        _LOGGER.info(
            "PowerChute shutdown settings updated: runtime limit %s s, OS shutdown %s s",
            desired.runtime_limit,
            desired.os_shutdown_seconds,
        )

    async def _async_keep_shutdown_settings_current(self, data: dict[str, Any]) -> None:
        """Write calculated settings when automatic apply is enabled and the device differs.

        Every poll recalculates from the fresh readings, so after a failed write the next
        attempt uses the values that are current at that time. A failure never fails the
        poll itself; it is logged. The next attempt is made at the first poll after the wait
        has passed, and the wait grows with each failure.
        """
        options = options_with_defaults(self.config_entry.options)
        if not options[CONF_AUTO_APPLY_SHUTDOWN_SETTINGS]:
            return
        desired = self._desired_shutdown_for_auto_apply(data, options)
        if desired is None or not self._write_backoff.ready():
            return
        await self._async_write_shutdown_settings(desired)
