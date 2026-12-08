"""Services that write the shutdown settings and run the command file test of PowerChute."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .client import PowerChuteError, PowerChuteUnverifiedError
from .const import (
    CONF_PING_TARGET,
    DOMAIN,
    SERVICE_APPLY_RECOMMENDED,
    SERVICE_REPORT_TESTED_DEVICE,
    SERVICE_RUN_BATTERY_SELFTEST,
    SERVICE_RUN_COMMAND_FILE_TEST,
    SERVICE_START_OS_SHUTDOWN_MEASUREMENT,
    options_with_defaults,
)
from .coordinator import PowerChuteCoordinator
from .desired_settings import desired_shutdown_values, os_shutdown_seconds
from .diagnostic_actions import selftest_status_failed
from .shutdown_settings_form import ShutdownValues
from .tested_device_report import publish_tested_device_report

ATTR_ENTRY_ID = "entry_id"

SERVICE_SCHEMA = vol.Schema({vol.Required(ATTR_ENTRY_ID): cv.string})

_MISSING_OS_SHUTDOWN = (
    "PowerChute does not report a usable OS shutdown time; "
    "set the OS shutdown time in the options, use a measurement, "
    "or set it on the device before applying"
)


def build_shutdown_values(
    data: dict[str, Any], options: dict[str, Any]
) -> ShutdownValues:
    """Return the shutdown settings to write, from current readings and the options."""
    try:
        values = desired_shutdown_values(data, options)
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    _, source = os_shutdown_seconds(data, options)
    if source == "default":
        raise ServiceValidationError(_MISSING_OS_SHUTDOWN)
    return values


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


async def run_command_file_test(coordinator: PowerChuteCoordinator) -> None:
    """Run the command file test on the device; shared by the service and the button."""
    try:
        result = await coordinator.client.async_run_command_file_test()
        await coordinator.async_record_command_file_test(result)
    except PowerChuteError as err:
        raise HomeAssistantError(f"Command file test failed: {err}") from err
    finally:
        await coordinator.async_request_refresh()


async def run_battery_selftest(coordinator: PowerChuteCoordinator) -> None:
    """Run the battery self test; shared by the service and the button."""
    try:
        await coordinator.async_run_selftest()
    except PowerChuteError as err:
        raise HomeAssistantError(f"Battery self test failed: {err}") from err
    finally:
        # Show the new self test values, whether the test was confirmed or not.
        await coordinator.async_request_refresh()
    if coordinator.data and selftest_status_failed(
        coordinator.data.get("last_test_status")
    ):
        raise HomeAssistantError(
            "Battery self test finished with result: "
            f"{coordinator.data.get('last_test_status')}"
        )


async def start_os_shutdown_measurement(coordinator: PowerChuteCoordinator) -> None:
    """Start guided OS shutdown measurement, or ping when a target is configured."""
    entry = coordinator.config_entry
    ping_target = options_with_defaults(entry.options).get(CONF_PING_TARGET) or None
    if isinstance(ping_target, str):
        ping_target = ping_target.strip() or None
    try:
        await coordinator.async_start_os_shutdown_measurement(ping_target=ping_target)
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    await coordinator.async_request_refresh()


async def report_tested_device(
    hass: HomeAssistant, coordinator: PowerChuteCoordinator
) -> str:
    """Create a notification with a prefilled GitHub tested-device link."""
    if not coordinator.data:
        raise ServiceValidationError(
            "UPS data is not available yet; wait for a successful update"
        )
    return await publish_tested_device_report(
        hass, coordinator.config_entry.entry_id, coordinator.data
    )


def async_register_services(hass: HomeAssistant) -> None:
    """Register the PowerChute services (once per Home Assistant start).

    Admin only: the apply service changes the shutdown behaviour of the host, the command
    file test can shut the host down, and the self test puts the UPS on battery briefly.
    """

    async def _apply(call: ServiceCall) -> None:
        await _async_apply_shutdown_settings(hass, call)

    async def _run_test(call: ServiceCall) -> None:
        await run_command_file_test(_loaded_coordinator(hass, call.data[ATTR_ENTRY_ID]))

    async def _run_selftest(call: ServiceCall) -> None:
        await run_battery_selftest(_loaded_coordinator(hass, call.data[ATTR_ENTRY_ID]))

    async def _start_measurement(call: ServiceCall) -> None:
        await start_os_shutdown_measurement(
            _loaded_coordinator(hass, call.data[ATTR_ENTRY_ID])
        )

    async def _report_tested_device(call: ServiceCall) -> None:
        await report_tested_device(
            hass, _loaded_coordinator(hass, call.data[ATTR_ENTRY_ID])
        )

    async_register_admin_service(
        hass, DOMAIN, SERVICE_APPLY_RECOMMENDED, _apply, schema=SERVICE_SCHEMA
    )
    async_register_admin_service(
        hass, DOMAIN, SERVICE_RUN_COMMAND_FILE_TEST, _run_test, schema=SERVICE_SCHEMA
    )
    async_register_admin_service(
        hass, DOMAIN, SERVICE_RUN_BATTERY_SELFTEST, _run_selftest, schema=SERVICE_SCHEMA
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_START_OS_SHUTDOWN_MEASUREMENT,
        _start_measurement,
        schema=SERVICE_SCHEMA,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_REPORT_TESTED_DEVICE,
        _report_tested_device,
        schema=SERVICE_SCHEMA,
    )
