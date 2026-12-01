"""Data update coordinator for PowerChute: reads the device and keeps the shutdown settings current."""

from __future__ import annotations

import logging
import time
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import PowerChuteAuthError, PowerChuteClient, PowerChuteError
from .const import (
    DOMAIN,
    RETRY_FIRST_SECONDS,
    RETRY_MAX_SECONDS,
    SCAN_INTERVAL,
    options_with_defaults,
)
from .desired_settings import (
    desired_shutdown_values,
    differs_from_device,
    os_shutdown_seconds,
)

_LOGGER = logging.getLogger(__name__)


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
        self._write_failures = 0
        self._next_write = 0.0
        self._problems: dict[str, str] = {}

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.client.get_data()
        except PowerChuteAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (PowerChuteError, aiohttp.ClientError, TimeoutError) as err:
            raise UpdateFailed(f"PowerChute not reachable: {err}") from err
        await self._async_keep_shutdown_settings_current(data)
        return data

    async def _async_keep_shutdown_settings_current(self, data: dict[str, Any]) -> None:
        """Write the calculated settings when PowerChute differs from them.

        Every poll recalculates from the fresh readings, so after a failed write the next
        attempt uses the values that are current at that time. A failure never fails the
        poll itself; it is logged. The next attempt is made at the first poll after the wait
        has passed, and the wait grows with each failure.
        """
        options = options_with_defaults(self.config_entry.options)
        try:
            desired = desired_shutdown_values(data, options)
        except ValueError as err:
            self._report("calculation", str(err))
            return
        _, source = os_shutdown_seconds(data, options)
        if source == "default":
            self._report(
                "os_shutdown",
                "PowerChute does not report a usable OS shutdown time; "
                "the default is used until it does",
            )
        else:
            self._clear("os_shutdown")
        if not differs_from_device(data, desired):
            self._write_failures = 0
            self._clear("write")
            return
        if time.monotonic() < self._next_write:
            return
        try:
            await self.client.async_apply_shutdown_settings(desired)
        except PowerChuteError as err:
            self._record_write_failure(err)
            return
        self._write_failures = 0
        self._clear("write")
        self._clear("calculation")
        _LOGGER.info(
            "PowerChute shutdown settings updated: runtime limit %s s, OS shutdown %s s",
            desired.runtime_limit,
            desired.os_shutdown_seconds,
        )

    def _record_write_failure(self, err: PowerChuteError) -> None:
        self._write_failures += 1
        delay = min(
            RETRY_FIRST_SECONDS * 2 ** (self._write_failures - 1), RETRY_MAX_SECONDS
        )
        self._next_write = time.monotonic() + delay
        self._report(
            "write",
            f"PowerChute did not take the shutdown settings ({err}); "
            f"retrying in {delay} s with the current values",
        )

    def _report(self, category: str, problem: str) -> None:
        """Log a problem once; the same problem on the next polls stays silent."""
        if self._problems.get(category) != problem:
            _LOGGER.warning("%s", problem)
            self._problems[category] = problem

    def _clear(self, category: str) -> None:
        self._problems.pop(category, None)
