"""Services that write the shutdown settings and run the command file test of PowerChute."""

from __future__ import annotations

import math
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .client import PowerChuteError, PowerChuteUnverifiedError, parse_number
from .const import (
    CONF_ASSUMED_OS_SHUTDOWN,
    CONF_COMMAND_FILE,
    CONF_SAFETY_MARGIN,
    CONF_TURN_OFF_UPS,
    DOMAIN,
    SERVICE_APPLY_RECOMMENDED,
    SERVICE_RUN_COMMAND_FILE_TEST,
    options_with_defaults,
)
from .coordinator import PowerChuteCoordinator
from .shutdown_recommendation import recommended_runtime_limit
from .shutdown_settings_form import ShutdownValues

ATTR_ENTRY_ID = "entry_id"

SERVICE_SCHEMA = vol.Schema({vol.Required(ATTR_ENTRY_ID): cv.string})


def _current_number(data: dict[str, Any], key: str) -> float:
    """Return a value read from PowerChute; refuse to guess when it is missing."""
    value = parse_number(data.get(key))
    if value is None:
        raise ServiceValidationError(
            f"PowerChute value {key} is not known yet; try again after the next update"
        )
    return value


def build_shutdown_values(
    data: dict[str, Any], options: dict[str, Any]
) -> ShutdownValues:
    """Return the shutdown settings to write, from current readings and the options."""
    shutdown_type = data.get("shutdown_type")
    if shutdown_type is None:
        raise ServiceValidationError(
            "PowerChute value shutdown_type is not known yet; try again after the next update"
        )
    # Rounded up: rounding down could leave the runtime limit below the application delay.
    application_delay_seconds = math.ceil(_current_number(data, "os_shutdown_delay"))
    time_on_battery = int(_current_number(data, "time_on_battery_threshold"))
    os_shutdown_seconds = options[CONF_ASSUMED_OS_SHUTDOWN]
    try:
        runtime_limit = recommended_runtime_limit(
            application_delay_seconds, os_shutdown_seconds, options[CONF_SAFETY_MARGIN]
        )
        return ShutdownValues(
            mode="run_limit",
            time_on_battery=time_on_battery,
            runtime_limit=runtime_limit,
            shutdown_type=shutdown_type,
            turn_off_ups=options[CONF_TURN_OFF_UPS],
            os_shutdown_seconds=os_shutdown_seconds,
            command_file=options[CONF_COMMAND_FILE],
            application_delay_seconds=application_delay_seconds,
        )
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err


def _loaded_coordinator(hass: HomeAssistant, entry_id: str) -> PowerChuteCoordinator:
    """Return the coordinator of a loaded PowerChute entry, or explain why there is none."""
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise ServiceValidationError(f"No PowerChute entry with id {entry_id}")
    if entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(f"PowerChute entry {entry_id} is not loaded")
    return entry.runtime_data


async def _async_apply_shutdown_settings(
    hass: HomeAssistant, call: ServiceCall
) -> None:
    entry_id: str = call.data[ATTR_ENTRY_ID]
    coordinator = _loaded_coordinator(hass, entry_id)
    entry = hass.config_entries.async_get_entry(entry_id)
    # Read the device first, so the values come from the current settings and not from
    # an update that may be minutes old.
    await coordinator.async_refresh()
    if not coordinator.last_update_success:
        raise HomeAssistantError("PowerChute could not be read; try again later")
    values = build_shutdown_values(
        coordinator.data, options_with_defaults(entry.options)
    )
    try:
        await coordinator.client.async_apply_shutdown_settings(values)
    except PowerChuteUnverifiedError as err:
        raise HomeAssistantError(
            "PowerChute may have stored the settings, but they could not be verified; "
            f"check them in the PowerChute web UI: {err}"
        ) from err
    except PowerChuteError as err:
        raise HomeAssistantError(
            f"PowerChute did not accept the settings: {err}"
        ) from err
    finally:
        # Show what PowerChute reports now, whether the write succeeded or not.
        await coordinator.async_request_refresh()


async def _async_run_command_file_test(hass: HomeAssistant, call: ServiceCall) -> None:
    coordinator = _loaded_coordinator(hass, call.data[ATTR_ENTRY_ID])
    try:
        await coordinator.client.async_run_command_file_test()
    except PowerChuteError as err:
        raise HomeAssistantError(f"Command file test failed: {err}") from err


def async_register_services(hass: HomeAssistant) -> None:
    """Register the PowerChute services (once per Home Assistant start).

    Admin only: both services can change the shutdown behaviour of the host, and the
    command file test can shut it down.
    """

    async def _apply(call: ServiceCall) -> None:
        await _async_apply_shutdown_settings(hass, call)

    async def _run_test(call: ServiceCall) -> None:
        await _async_run_command_file_test(hass, call)

    async_register_admin_service(
        hass, DOMAIN, SERVICE_APPLY_RECOMMENDED, _apply, schema=SERVICE_SCHEMA
    )
    async_register_admin_service(
        hass, DOMAIN, SERVICE_RUN_COMMAND_FILE_TEST, _run_test, schema=SERVICE_SCHEMA
    )
