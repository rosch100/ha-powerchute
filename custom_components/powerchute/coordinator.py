"""Data update coordinator for PowerChute."""

from __future__ import annotations

import logging

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import PowerChuteAuthError, PowerChuteClient, PowerChuteError
from .const import DOMAIN, SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)


class PowerChuteCoordinator(DataUpdateCoordinator[dict[str, str]]):
    """Polls the PowerChute status page once per interval."""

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

    async def _async_update_data(self) -> dict[str, str]:
        try:
            return await self.client.get_data()
        except PowerChuteAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (PowerChuteError, aiohttp.ClientError, TimeoutError) as err:
            raise UpdateFailed(f"PowerChute not reachable: {err}") from err
