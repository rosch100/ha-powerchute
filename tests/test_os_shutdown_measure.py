"""HA-facing OS shutdown measurement helpers (store progress, ping validation)."""

from __future__ import annotations

import sys
from datetime import timedelta
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from custom_components.powerchute.os_shutdown_measure import (
    HOST_LOG_LINES,
    async_complete_guided_if_pending,
    async_fetch_previous_boot_host_logs,
    async_mark_guided_pending,
    async_progress_ping_measurement,
    async_start_ping_measurement,
    ensure_guided_measurement_available,
)
from custom_components.powerchute.os_shutdown_measurement import (
    METHOD_GUIDED,
    PING_TIMEOUT_SECONDS,
    empty_measurement_state,
)
from homeassistant.util import dt as dt_util


@pytest.mark.asyncio
async def test_start_ping_rejects_unsafe_target() -> None:
    store = MagicMock()
    store.async_save = AsyncMock()
    with pytest.raises(ValueError, match="Invalid ping target"):
        await async_start_ping_measurement(
            store, empty_measurement_state(), "evil;rm -rf"
        )
    store.async_save.assert_not_called()


@pytest.mark.asyncio
async def test_progress_ping_records_when_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MagicMock()
    store.async_save = AsyncMock()
    started = (dt_util.utcnow() - timedelta(seconds=12)).isoformat()
    state = {
        **empty_measurement_state(),
        "pending": True,
        "ping_target": "192.168.1.50",
        "ping_started_at": started,
    }

    async def _down(_host: str) -> bool:
        return False

    monkeypatch.setattr(
        "custom_components.powerchute.os_shutdown_measure._async_host_replies",
        _down,
    )
    updated = await async_progress_ping_measurement(store, state)
    assert updated["pending"] is False
    assert updated["seconds"] == 12
    assert updated["method"] == "ping"
    store.async_save.assert_awaited()


@pytest.mark.asyncio
async def test_progress_ping_clears_after_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MagicMock()
    store.async_save = AsyncMock()
    started = (
        dt_util.utcnow() - timedelta(seconds=PING_TIMEOUT_SECONDS + 5)
    ).isoformat()
    state = {
        **empty_measurement_state(),
        "pending": True,
        "ping_target": "192.168.1.50",
        "ping_started_at": started,
    }
    monkeypatch.setattr(
        "custom_components.powerchute.os_shutdown_measure._async_host_replies",
        AsyncMock(return_value=True),
    )
    updated = await async_progress_ping_measurement(store, state)
    assert updated["pending"] is False
    assert updated["ping_target"] is None
    assert updated["seconds"] is None
    store.async_save.assert_awaited()


@pytest.mark.asyncio
async def test_progress_ping_clears_invalid_stored_target() -> None:
    store = MagicMock()
    store.async_save = AsyncMock()
    state = {
        **empty_measurement_state(),
        "pending": True,
        "ping_target": "evil;rm",
        "ping_started_at": dt_util.utcnow().isoformat(),
    }
    updated = await async_progress_ping_measurement(store, state)
    assert updated["pending"] is False
    assert updated["ping_target"] is None
    store.async_save.assert_awaited()


@pytest.mark.asyncio
async def test_mark_guided_pending_persists() -> None:
    store = MagicMock()
    store.async_save = AsyncMock()
    updated = await async_mark_guided_pending(store, empty_measurement_state())
    assert updated["pending"] is True
    assert updated["ping_target"] is None
    store.async_save.assert_awaited()


@pytest.mark.asyncio
async def test_complete_guided_uses_host_logs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MagicMock()
    store.async_save = AsyncMock()
    state = {**empty_measurement_state(), "pending": True}
    log = (
        "2026-03-08 10:05:00 host systemd[1]: Stopping services\n"
        "2026-03-08 10:05:25 host systemd[1]: Powering off.\n"
    )

    async def _logs(_hass, *, source: str) -> str:
        assert source == "powerchute"
        return log

    monkeypatch.setattr(
        "custom_components.powerchute.os_shutdown_measure.async_fetch_previous_boot_host_logs",
        _logs,
    )
    monkeypatch.setattr(
        "custom_components.powerchute.os_shutdown_measure.is_hassio",
        lambda _hass: True,
    )
    updated = await async_complete_guided_if_pending(
        MagicMock(), store, state, source="powerchute"
    )
    assert updated["pending"] is False
    assert updated["seconds"] == 25
    assert updated["method"] == METHOD_GUIDED
    store.async_save.assert_awaited()


@pytest.mark.asyncio
async def test_progress_ping_clears_unparseable_started_at() -> None:
    store = MagicMock()
    store.async_save = AsyncMock()
    state = {
        **empty_measurement_state(),
        "pending": True,
        "ping_target": "192.168.1.50",
        "ping_started_at": "not-a-datetime",
    }
    updated = await async_progress_ping_measurement(store, state)
    assert updated["pending"] is False
    assert updated["ping_target"] is None
    store.async_save.assert_awaited()


def test_ensure_guided_requires_supervisor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "custom_components.powerchute.os_shutdown_measure.is_hassio",
        lambda _hass: False,
    )
    with pytest.raises(ValueError, match="ping target"):
        ensure_guided_measurement_available(MagicMock())


@pytest.mark.asyncio
async def test_complete_guided_clears_pending_without_supervisor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MagicMock()
    store.async_save = AsyncMock()
    state = {**empty_measurement_state(), "pending": True}
    monkeypatch.setattr(
        "custom_components.powerchute.os_shutdown_measure.is_hassio",
        lambda _hass: False,
    )
    updated = await async_complete_guided_if_pending(
        MagicMock(), store, state, source="powerchute"
    )
    assert updated["pending"] is False
    assert updated["seconds"] is None
    store.async_save.assert_awaited()


@pytest.mark.asyncio
async def test_fetch_host_logs_requests_timestamped_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class _Stream:
        def __init__(self) -> None:
            self._done = False

        def __aiter__(self) -> _Stream:
            return self

        async def __anext__(self) -> str:
            if self._done:
                raise StopAsyncIteration
            self._done = True
            return "2026-03-08 10:05:00 Stopping services"

    class _Host:
        async def logs(self, options: object, *, boot: int) -> _Stream:
            captured["options"] = options
            captured["boot"] = boot
            return _Stream()

    class _Client:
        host = _Host()

    class _LogsOptions:
        def __init__(
            self,
            *,
            format: str | None = None,
            lines: int | None = None,
            no_colors: bool = False,
        ) -> None:
            self.format = format
            self.lines = lines
            self.no_colors = no_colors

    hassio = ModuleType("homeassistant.components.hassio")
    hassio.get_supervisor_client = lambda _hass: _Client()
    aio = ModuleType("aiohasupervisor")
    aio.SupervisorError = type("SupervisorError", (Exception,), {})
    models = ModuleType("aiohasupervisor.models")
    models.LogFormat = SimpleNamespace(TIMESTAMP="timestamp")
    models.LogsOptions = _LogsOptions

    monkeypatch.setattr(
        "custom_components.powerchute.os_shutdown_measure.is_hassio",
        lambda _hass: True,
    )
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", hassio)
    monkeypatch.setitem(sys.modules, "aiohasupervisor", aio)
    monkeypatch.setitem(sys.modules, "aiohasupervisor.models", models)
    text = await async_fetch_previous_boot_host_logs(MagicMock(), source="powerchute")
    assert text == "2026-03-08 10:05:00 Stopping services"
    assert captured["boot"] == -1
    options = captured["options"]
    assert options is not None
    assert options.format == "timestamp"
    assert options.lines == HOST_LOG_LINES
    assert options.no_colors is True
