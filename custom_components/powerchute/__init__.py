"""PowerChute Serial Shutdown integration (local web UI, read-only)."""

from __future__ import annotations

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .client import PowerChuteClient, base_url
from .const import CONF_VERIFY_SSL, DOMAIN
from .coordinator import PowerChuteCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]

type PowerChuteConfigEntry = ConfigEntry[PowerChuteCoordinator]


def create_session(hass: HomeAssistant, verify_ssl: bool) -> aiohttp.ClientSession:
    """Own session per entry: PowerChute session cookies must not mix with other hosts."""
    return async_create_clientsession(
        hass,
        verify_ssl=verify_ssl,
        cookie_jar=aiohttp.CookieJar(unsafe=True),
    )


async def async_setup_entry(hass: HomeAssistant, entry: PowerChuteConfigEntry) -> bool:
    """Set up PowerChute from a config entry.

    Failures raise ConfigEntryNotReady (retry) or ConfigEntryAuthFailed (reauth).
    Returns True, which Home Assistant accepts for custom integrations (2026.11 too).
    """
    session = create_session(hass, entry.data[CONF_VERIFY_SSL])
    client = PowerChuteClient(
        session,
        base_url(entry.data[CONF_HOST], entry.data[CONF_PORT]),
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
    )
    coordinator = PowerChuteCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PowerChuteConfigEntry) -> bool:
    """Unload a PowerChute config entry; a failed unload is reported with a reason."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="unload_failed",
        )
    return True
