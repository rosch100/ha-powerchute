"""HA-facing OS shutdown measurement helpers (store progress, ping validation)."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from custom_components.powerchute.os_shutdown_measure import (
    async_complete_guided_if_pending,
    async_mark_guided_pending,
    async_progress_ping_measurement,
    async_start_ping_measurement,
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
