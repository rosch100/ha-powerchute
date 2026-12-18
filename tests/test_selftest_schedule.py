"""Scheduled battery self test: interval, mains check, retries, measured runtime and service."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest
from custom_components.powerchute import coordinator as coordinator_module
from custom_components.powerchute.client import (
    PowerChuteClient,
    PowerChuteError,
    PowerChuteUnverifiedError,
    SelfTestResult,
)
from custom_components.powerchute.const import (
    CONF_ENABLE_SCHEDULED_SELFTEST,
    CONF_SELFTEST_INTERVAL_DAYS,
    CONF_VERIFY_SSL,
    DOMAIN,
    SELFTEST_RETRY_SECONDS,
    SERVICE_RUN_BATTERY_SELFTEST,
)
from custom_components.powerchute.coordinator import selftest_store
from custom_components.powerchute.sensor import _selftest_last_test, _selftest_runtime
from custom_components.powerchute.shutdown_settings_form import ShutdownValues
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant.common import MockConfigEntry

ENTRY_DATA: dict[str, Any] = {
    CONF_HOST: "pc.example",
    CONF_PORT: 6547,
    CONF_USERNAME: "admin",
    CONF_PASSWORD: "secret",
    CONF_VERIFY_SSL: False,
}

# Device with settings that already match the calculation: no shutdown write happens.
READINGS: dict[str, str] = {
    "os_shutdown_delay": "0",
    "os_shutdown_countdown": "180",
    "low_runtime_threshold": "360",
    "shutdown_mode": "run_limit",
    "time_on_battery_threshold": "300",
    "shutdown_type": "0",
    "InputVoltage": "228,0",
    "RuntimeRemaining": "25",
}
START = "2026-12-01T10:00:00+00:00"
DAY = 24 * 3600
SCHEDULED_ON = {CONF_ENABLE_SCHEDULED_SELFTEST: True}


class _Device:
    """Fake PowerChute: readings, the self test and the shutdown write."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.readings: dict[str, str] = dict(READINGS)
        self.selftests = 0
        self.selftest_error: Exception | None = None
        self.runtime_error: PowerChuteError | None = None
        self.writes: list[ShutdownValues] = []
        self.clock = {"now": 0.0}
        monkeypatch.setattr(
            coordinator_module,
            "time",
            SimpleNamespace(monotonic=lambda: self.clock["now"]),
        )

        async def _get_data(client: PowerChuteClient) -> dict[str, str]:
            if self.runtime_error is not None and self.selftests > 0:
                raise self.runtime_error
            return dict(self.readings)

        async def _selftest(client: PowerChuteClient) -> SelfTestResult:
            await asyncio.sleep(0)
            if self.selftest_error is not None:
                raise self.selftest_error
            self.selftests += 1
            return SelfTestResult(date="01.12.2026 10:00", status="Bestanden")

        async def _apply(client: PowerChuteClient, values: ShutdownValues) -> None:
            self.writes.append(values)

        monkeypatch.setattr(PowerChuteClient, "get_data", _get_data)
        monkeypatch.setattr(PowerChuteClient, "async_run_battery_selftest", _selftest)
        monkeypatch.setattr(PowerChuteClient, "async_apply_shutdown_settings", _apply)


async def _setup(hass: HomeAssistant, options: dict[str, Any] | None = None) -> Any:
    entry = MockConfigEntry(
        domain=DOMAIN, title="PowerChute", data=ENTRY_DATA, options=options or {}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def test_first_interval_starts_at_setup_not_at_installation(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(START)
    device = _Device(monkeypatch)

    entry = await _setup(hass)

    assert device.selftests == 0
    assert "selftest_last_test" not in entry.runtime_data.data


async def test_default_setup_does_not_run_scheduled_selftest(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(START)
    device = _Device(monkeypatch)
    entry = await _setup(hass)

    freezer.tick(30 * DAY + 60)
    await entry.runtime_data.async_refresh()

    assert device.selftests == 0
    assert "selftest_last_test" not in entry.runtime_data.data


async def test_test_runs_after_the_interval_and_records_the_runtime(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(START)
    device = _Device(monkeypatch)
    entry = await _setup(hass, SCHEDULED_ON)

    freezer.tick(30 * DAY + 60)
    await entry.runtime_data.async_refresh()

    assert device.selftests == 1
    data = entry.runtime_data.data
    assert data["selftest_last_test"] is not None
    # RuntimeRemaining is shown in minutes: 25 min = 1500 s.
    assert data["selftest_runtime_seconds"] == "1500"


async def test_interval_option_changes_the_schedule(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(START)
    device = _Device(monkeypatch)
    entry = await _setup(
        hass, {**SCHEDULED_ON, CONF_SELFTEST_INTERVAL_DAYS: 7}
    )

    freezer.tick(8 * DAY)
    await entry.runtime_data.async_refresh()

    assert device.selftests == 1


async def test_no_test_without_mains_power(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    freezer.move_to(START)
    device = _Device(monkeypatch)
    entry = await _setup(hass, SCHEDULED_ON)
    device.readings["InputVoltage"] = "0"

    freezer.tick(31 * DAY)
    with caplog.at_level(logging.DEBUG):
        await entry.runtime_data.async_refresh()

    assert device.selftests == 0
    assert "postponed: no mains power" in caplog.text


async def test_failed_scheduled_test_is_retried_after_the_retry_time(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    freezer.move_to(START)
    device = _Device(monkeypatch)
    entry = await _setup(hass, SCHEDULED_ON)
    coordinator = entry.runtime_data
    device.selftest_error = PowerChuteUnverifiedError("not confirmed")

    freezer.tick(31 * DAY)
    device.clock["now"] = 100.0
    with caplog.at_level(logging.WARNING):
        await coordinator.async_refresh()
        await coordinator.async_refresh()  # same failure again: reported once
    assert caplog.text.count("battery self test failed") == 1

    # Still inside the retry time: no new attempt.
    device.clock["now"] = 100.0 + SELFTEST_RETRY_SECONDS - 1
    device.selftest_error = None
    await coordinator.async_refresh()
    assert device.selftests == 0

    device.clock["now"] = 100.0 + SELFTEST_RETRY_SECONDS
    await coordinator.async_refresh()
    assert device.selftests == 1


async def test_test_is_kept_when_the_runtime_cannot_be_read(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    freezer.move_to(START)
    device = _Device(monkeypatch)
    entry = await _setup(hass)
    device.runtime_error = PowerChuteError("page not reachable")

    freezer.tick(31 * DAY)
    with caplog.at_level(logging.WARNING):
        await entry.runtime_data.async_run_selftest()

    assert "runtime could not be read" in caplog.text
    assert entry.runtime_data.data.get("selftest_runtime_seconds") is None


async def test_missing_runtime_after_the_test_is_logged(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    freezer.move_to(START)
    device = _Device(monkeypatch)
    entry = await _setup(hass)
    device.readings.pop("RuntimeRemaining")

    with caplog.at_level(logging.WARNING):
        await entry.runtime_data.async_run_selftest()

    assert "shows no battery runtime after the self test" in caplog.text


async def test_invalid_stored_time_is_an_error(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    _Device(monkeypatch)
    entry = await _setup(hass, SCHEDULED_ON)
    coordinator = entry.runtime_data
    state = await coordinator._async_load_selftest_state()
    state["last_test"] = "not a time"

    with pytest.raises(ValueError, match="not a valid date"):
        await coordinator._async_scheduled_selftest(dict(READINGS))


async def test_service_runs_the_test_and_reports_failures(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(START)
    device = _Device(monkeypatch)
    entry = await _setup(hass)

    await hass.services.async_call(
        DOMAIN,
        SERVICE_RUN_BATTERY_SELFTEST,
        {"entry_id": entry.entry_id},
        blocking=True,
    )
    assert device.selftests == 1

    device.selftest_error = PowerChuteUnverifiedError("not confirmed")
    with pytest.raises(HomeAssistantError, match="Battery self test failed"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RUN_BATTERY_SELFTEST,
            {"entry_id": entry.entry_id},
            blocking=True,
        )


def test_last_test_sensor_value() -> None:
    assert _selftest_last_test({}, {}) is None
    value = _selftest_last_test({"selftest_last_test": START}, {})
    assert isinstance(value, datetime)
    assert value.isoformat() == START


def test_runtime_sensor_value() -> None:
    assert _selftest_runtime({}, {}) is None
    assert _selftest_runtime({"selftest_runtime_seconds": "1500"}, {}) == 1500


@pytest.mark.parametrize(
    "record",
    [
        {"due_from": "not a time", "last_test": None, "runtime_seconds": None},
        {"due_from": START, "last_test": "not a time", "runtime_seconds": None},
        {"due_from": 5, "last_test": None, "runtime_seconds": None},
        {"due_from": START, "last_test": 5, "runtime_seconds": None},
    ],
)
async def test_invalid_stored_record_is_logged_and_replaced(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    record: dict[str, Any],
) -> None:
    freezer.move_to(START)
    device = _Device(monkeypatch)
    entry = MockConfigEntry(
        domain=DOMAIN, title="PowerChute", data=ENTRY_DATA, entry_id="invalid-record"
    )
    entry.add_to_hass(hass)
    await selftest_store(hass, entry.entry_id).async_save(record)

    with caplog.at_level(logging.WARNING):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert "stored battery self test record is invalid" in caplog.text
    # The clock is frozen at START, so the replaced record starts the interval at START.
    assert entry.runtime_data._selftest_state == {
        "due_from": START,
        "last_test": None,
        "runtime_seconds": None,
    }
    assert device.selftests == 0


async def test_removing_the_entry_removes_its_self_test_record(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(START)
    _Device(monkeypatch)
    entry = await _setup(hass)
    assert await selftest_store(hass, entry.entry_id).async_load() is not None

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert await selftest_store(hass, entry.entry_id).async_load() is None


async def test_service_refuses_without_mains_power(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(START)
    device = _Device(monkeypatch)
    entry = await _setup(hass)
    device.readings["InputVoltage"] = "0"

    with pytest.raises(HomeAssistantError, match="needs mains power"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RUN_BATTERY_SELFTEST,
            {"entry_id": entry.entry_id},
            blocking=True,
        )
    assert device.selftests == 0


async def test_service_and_scheduled_test_never_run_twice(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, freezer: FrozenDateTimeFactory
) -> None:
    """A scheduled poll that waits for the lock finds the test already done and skips it."""
    freezer.move_to(START)
    device = _Device(monkeypatch)
    entry = await _setup(hass, SCHEDULED_ON)
    coordinator = entry.runtime_data
    freezer.tick(31 * DAY)

    await asyncio.gather(
        coordinator.async_run_selftest(),
        coordinator._async_scheduled_selftest(dict(device.readings)),
    )

    assert device.selftests == 1
