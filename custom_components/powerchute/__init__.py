"""PowerChute Serial Shutdown integration (local web UI; reads values and writes shutdown settings on request)."""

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
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .client import PowerChuteClient, base_url
from .const import CONF_VERIFY_SSL, DOMAIN
from .coordinator import PowerChuteCoordinator, selftest_store
from .diagnostic_actions import diagnostic_actions_store
from .os_shutdown_measure import os_shutdown_store
from .services import async_register_services

PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
]

type PowerChuteConfigEntry = ConfigEntry[PowerChuteCoordinator]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the PowerChute services."""
    async_register_services(hass)
    return True


def create_session(hass: HomeAssistant, verify_ssl: bool) -> aiohttp.ClientSession:
    """Own session per entry: PowerChute session cookies must not mix with other hosts."""
    return async_create_clientsession(
        hass,
        verify_ssl=verify_ssl,
        cookie_jar=aiohttp.CookieJar(unsafe=True),
    )


async def async_setup_entry(hass: HomeAssistant, entry: PowerChuteConfigEntry) -> None:
    """Set up PowerChute from a config entry.

    Failures raise ConfigEntryNotReady (retry) or ConfigEntryAuthFailed (reauth).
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
    _remove_legacy_buttons(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


def _remove_legacy_buttons(hass: HomeAssistant, entry: PowerChuteConfigEntry) -> None:
    """Remove the command button of earlier versions; the current buttons keep their IDs."""
    host = entry.data[CONF_HOST]
    legacy_ids = {
        f"powerchute_{host}_command_file_test",
        f"powerchute_{host}_run_command_file_test",
    }
    registry = er.async_get(hass)
    for registry_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if registry_entry.domain == "button" and registry_entry.unique_id in legacy_ids:
            registry.async_remove(registry_entry.entity_id)


async def _async_options_updated(
    hass: HomeAssistant, entry: PowerChuteConfigEntry
) -> None:
    """Reload the entry so that the sensors use the changed options."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: PowerChuteConfigEntry) -> None:
    """Remove persisted diagnostic stores together with the entry."""
    await selftest_store(hass, entry.entry_id).async_remove()
    await diagnostic_actions_store(hass, entry.entry_id).async_remove()
    await os_shutdown_store(hass, entry.entry_id).async_remove()


async def async_unload_entry(hass: HomeAssistant, entry: PowerChuteConfigEntry) -> None:
    """Unload a PowerChute config entry; a failed unload is reported with a reason."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="unload_failed",
        )
