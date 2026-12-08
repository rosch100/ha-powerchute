"""The coordinator keeps the shutdown settings current: writes, failures, backoff and recalculation."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest
from custom_components.powerchute import coordinator as coordinator_module
from custom_components.powerchute.client import PowerChuteClient, PowerChuteError
from custom_components.powerchute.const import (
    CONF_AUTO_APPLY_SHUTDOWN_SETTINGS,
    CONF_VERIFY_SSL,
    DOMAIN,
)
from custom_components.powerchute.shutdown_recommendation import ASSUMED_OS_SHUTDOWN
from custom_components.powerchute.shutdown_settings_form import ShutdownValues
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

ENTRY_DATA: dict[str, Any] = {
    CONF_HOST: "pc.example",
    CONF_PORT: 6547,
    CONF_USERNAME: "admin",
    CONF_PASSWORD: "secret",
    CONF_VERIFY_SSL: False,
}

# Device state before the integration writes anything: 0 s delay, 180 s OS shutdown.
START_READINGS: dict[str, str] = {
    "os_shutdown_delay": "0",
    "os_shutdown_countdown": "180",
    "low_runtime_threshold": "300",
    "shutdown_mode": "normal",
    "time_on_battery_threshold": "300",
    "shutdown_type": "0",
}

AUTO_APPLY = {CONF_AUTO_APPLY_SHUTDOWN_SETTINGS: True}


class _Device:
    """A fake PowerChute: reports the readings and stores what is written."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.readings: dict[str, str] = dict(START_READINGS)
        self.writes: list[ShutdownValues] = []
        self.fail_next_writes = 0
        self.clock = {"now": 0.0}
        monkeypatch.setattr(
            coordinator_module,
            "time",
            SimpleNamespace(monotonic=lambda: self.clock["now"]),
        )

        async def _get_data(client: PowerChuteClient) -> dict[str, str]:
            return dict(self.readings)

        async def _apply(client: PowerChuteClient, values: ShutdownValues) -> None:
            if self.fail_next_writes > 0:
                self.fail_next_writes -= 1
                raise PowerChuteError("device busy")
            self.writes.append(values)
            self.readings.update(
                shutdown_mode=values.mode,
                low_runtime_threshold=str(values.runtime_limit),
                os_shutdown_countdown=str(values.os_shutdown_seconds),
                os_shutdown_delay=str(values.application_delay_seconds),
            )

        monkeypatch.setattr(PowerChuteClient, "get_data", _get_data)
        monkeypatch.setattr(PowerChuteClient, "async_apply_shutdown_settings", _apply)


async def _setup(
    hass: HomeAssistant, options: dict[str, Any] | None = None
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="PowerChute", data=ENTRY_DATA, options=options or {}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def test_auto_apply_off_by_default_does_not_write(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    device = _Device(monkeypatch)
    entry = await _setup(hass)

    assert device.writes == []
    await entry.runtime_data.async_refresh()
    assert device.writes == []


async def test_mode_mismatch_is_written_when_auto_apply_enabled(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    device = _Device(monkeypatch)
    entry = await _setup(hass, AUTO_APPLY)

    assert len(device.writes) == 1
    written = device.writes[0]
    assert written.mode == "run_limit"
    assert written.runtime_limit == 0 + 180 + 180
    assert written.os_shutdown_seconds == 180

    # Device now matches: the next poll writes nothing.
    await entry.runtime_data.async_refresh()
    assert len(device.writes) == 1


async def test_failed_write_waits_then_recalculates_with_current_values(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    device = _Device(monkeypatch)
    device.fail_next_writes = 1
    entry = await _setup(hass, AUTO_APPLY)
    coordinator = entry.runtime_data
    assert device.writes == []

    # Inside the first retry wait (30 s): no new write attempt.
    device.clock["now"] = 10.0
    device.readings["os_shutdown_delay"] = "30"
    await coordinator.async_refresh()
    assert device.writes == []

    # After the wait: the write uses the delay that is current now (30 s).
    device.clock["now"] = 31.0
    await coordinator.async_refresh()
    assert len(device.writes) == 1
    assert device.writes[0].application_delay_seconds == 30
    assert device.writes[0].runtime_limit == 30 + 180 + 180


async def test_failed_writes_double_the_wait(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    device = _Device(monkeypatch)
    device.fail_next_writes = 2
    entry = await _setup(hass, AUTO_APPLY)
    coordinator = entry.runtime_data

    # First failure at setup: retry after 30 s.
    device.clock["now"] = 30.0
    await coordinator.async_refresh()
    assert device.writes == []  # second failure: retry after 60 s, from t=30

    device.clock["now"] = 89.0
    await coordinator.async_refresh()
    assert device.writes == []

    device.clock["now"] = 90.0
    await coordinator.async_refresh()
    assert len(device.writes) == 1


async def test_missing_delay_skips_the_write_without_error(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    device = _Device(monkeypatch)
    device.readings.pop("os_shutdown_delay")
    caplog.set_level(logging.WARNING)
    entry = await _setup(hass, AUTO_APPLY)

    await entry.runtime_data.async_refresh()
    assert device.writes == []
    assert "os_shutdown_delay is not known yet" in caplog.text


async def test_missing_os_shutdown_does_not_write_guessed_value(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    device = _Device(monkeypatch)
    device.readings.pop("os_shutdown_countdown")
    caplog.set_level(logging.WARNING)
    entry = await _setup(hass, AUTO_APPLY)
    await entry.runtime_data.async_refresh()

    message = "PowerChute does not report a usable OS shutdown time"
    assert message in caplog.text
    assert device.writes == []
    # The assumed default exists for display/calculation only; it must not be written.
    assert ASSUMED_OS_SHUTDOWN == 180
