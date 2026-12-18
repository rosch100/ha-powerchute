"""Config flow for PowerChute (UI setup, re-authentication and options)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import selector

from . import create_session
from .client import (
    PowerChuteAuthError,
    PowerChuteBusyError,
    PowerChuteClient,
    PowerChuteError,
    base_url,
    host_unique_id,
    normalize_host,
    validate_command_file_name,
)
from .const import (
    CONF_ASSUMED_OS_SHUTDOWN,
    CONF_AUTO_APPLY_SHUTDOWN_SETTINGS,
    CONF_COMMAND_FILE,
    CONF_ENABLE_SCHEDULED_SELFTEST,
    CONF_PING_TARGET,
    CONF_SAFETY_MARGIN,
    CONF_SELFTEST_INTERVAL_DAYS,
    CONF_TURN_OFF_UPS,
    CONF_VERIFY_SSL,
    DEFAULT_PORT,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    MAX_SELFTEST_INTERVAL_DAYS,
    MIN_SELFTEST_INTERVAL_DAYS,
    OS_SHUTDOWN_DEVICE,
    OS_SHUTDOWN_MEASURED,
    options_with_defaults,
)
from .os_shutdown_measurement import is_valid_ping_target
from .shutdown_recommendation import (
    MAX_RUNTIME_LIMIT,
    MIN_RUNTIME_LIMIT,
    OS_SHUTDOWN_CHOICES,
)

_PASSWORD_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): cv.string,
        vol.Optional(CONF_PORT, default=DEFAULT_PORT): cv.port,
        vol.Required(CONF_USERNAME): cv.string,
        vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR,
        vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL): cv.boolean,
    }
)

REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR})

# The host is part of every entity ID and unique ID, so it cannot be changed here.
RECONFIGURE_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_PORT, default=DEFAULT_PORT): cv.port,
        vol.Required(CONF_USERNAME): cv.string,
        vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR,
        vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL): cv.boolean,
    }
)

# "device" first, then measured, then the manual overrides. Labels come from the
# translations (selector "os_shutdown_source").
_OS_SHUTDOWN_OPTIONS = [
    selector.SelectOptionDict(value=OS_SHUTDOWN_DEVICE, label=OS_SHUTDOWN_DEVICE),
    selector.SelectOptionDict(value=OS_SHUTDOWN_MEASURED, label=OS_SHUTDOWN_MEASURED),
    *(
        selector.SelectOptionDict(value=str(choice), label=str(choice))
        for choice in OS_SHUTDOWN_CHOICES
    ),
]
_OS_SHUTDOWN_VALUES = [option["value"] for option in _OS_SHUTDOWN_OPTIONS]

# The margin is added to the OS shutdown time. Its range keeps the sum inside the
# runtime limit field for an application delay of 0 s: the smallest OS shutdown
# choice plus the margin must reach the minimum, and the largest choice plus the
# margin must not exceed the maximum.
MIN_SAFETY_MARGIN = MIN_RUNTIME_LIMIT - OS_SHUTDOWN_CHOICES[0]
MAX_SAFETY_MARGIN = MAX_RUNTIME_LIMIT - OS_SHUTDOWN_CHOICES[-1]


def _command_file_option(value: str) -> str:
    """Accept only a plain command file name (no path)."""
    try:
        return validate_command_file_name(value)
    except ServiceValidationError as err:
        raise vol.Invalid(str(err)) from err


def _ping_target_option(value: str) -> str:
    """Accept empty or a host/IP that the ping observer can use."""
    cleaned = value.strip() if isinstance(value, str) else ""
    if cleaned and not is_valid_ping_target(cleaned):
        raise vol.Invalid(f"Invalid ping target for OS shutdown measurement: {cleaned}")
    return cleaned


OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_AUTO_APPLY_SHUTDOWN_SETTINGS): cv.boolean,
        vol.Required(CONF_SAFETY_MARGIN): vol.All(
            vol.Coerce(int), vol.Range(min=MIN_SAFETY_MARGIN, max=MAX_SAFETY_MARGIN)
        ),
        vol.Required(CONF_ASSUMED_OS_SHUTDOWN): vol.All(
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_OS_SHUTDOWN_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="os_shutdown_source",
                )
            ),
            vol.In(_OS_SHUTDOWN_VALUES),
        ),
        vol.Required(CONF_TURN_OFF_UPS): cv.boolean,
        vol.Required(CONF_COMMAND_FILE): vol.All(cv.string, _command_file_option),
        vol.Required(CONF_ENABLE_SCHEDULED_SELFTEST): cv.boolean,
        vol.Required(CONF_SELFTEST_INTERVAL_DAYS): vol.All(
            vol.Coerce(int),
            vol.Range(min=MIN_SELFTEST_INTERVAL_DAYS, max=MAX_SELFTEST_INTERVAL_DAYS),
        ),
        vol.Optional(CONF_PING_TARGET, default=""): vol.All(
            cv.string, _ping_target_option
        ),
    }
)


def _normalized_user_input(data: Mapping[str, Any]) -> dict[str, Any]:
    """Copy flow data with a clean host (no scheme/path/port in the field)."""
    normalized = dict(data)
    normalized[CONF_HOST] = normalize_host(str(data[CONF_HOST]))
    return normalized


def _host_already_configured(flow: ConfigFlow, host: str) -> bool:
    """True if any entry matches this host after normalization (legacy unique_ids)."""
    wanted = host_unique_id(host)
    for entry in flow._async_current_entries(include_ignore=True):
        other = entry.data.get(CONF_HOST)
        if other is not None and host_unique_id(str(other)) == wanted:
            return True
    return False


async def _async_validate(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> dict[str, str]:
    """Log in once and return form errors; an empty dict means success."""
    try:
        url = base_url(data[CONF_HOST], data[CONF_PORT])
    except ValueError:
        return {"base": "cannot_connect"}
    session = create_session(hass, data[CONF_VERIFY_SSL])
    client = PowerChuteClient(
        session,
        url,
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
    )
    try:
        await client.async_validate()
    except PowerChuteAuthError:
        return {"base": "invalid_auth"}
    except PowerChuteBusyError:
        return {"base": "already_logged_in"}
    except (PowerChuteError, aiohttp.ClientError, TimeoutError):
        return {"base": "cannot_connect"}
    finally:
        session.detach()
    return {}


class PowerChuteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up PowerChute from the UI."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> PowerChuteOptionsFlow:
        """Return the options flow for the automatic shutdown settings."""
        return PowerChuteOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for address and PowerChute account."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                user_input = _normalized_user_input(user_input)
            except ValueError:
                errors = {"base": "cannot_connect"}
            else:
                await self.async_set_unique_id(host_unique_id(user_input[CONF_HOST]))
                self._abort_if_unique_id_configured()
                if _host_already_configured(self, user_input[CONF_HOST]):
                    return self.async_abort(reason="already_configured")
                errors = await _async_validate(self.hass, user_input)
                if not errors:
                    return self.async_create_entry(
                        title=f"PowerChute {user_input[CONF_HOST]}",
                        data=user_input,
                    )
        return self.async_show_form(
            step_id="user",
            data_schema=USER_SCHEMA,
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change port, account or certificate setting of this entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, **user_input}
            errors = await _async_validate(self.hass, data)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=data)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                RECONFIGURE_SCHEMA, entry.data
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start re-authentication after the password was rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new password."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, CONF_PASSWORD: user_input[CONF_PASSWORD]}
            errors = await _async_validate(self.hass, data)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=data)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            description_placeholders={CONF_HOST: entry.data[CONF_HOST]},
            errors=errors,
        )


def _suggested_options(options: Any) -> dict[str, Any]:
    """Options as form suggestions; the dropdown values are text, so the shutdown time is a str."""
    values = options_with_defaults(options)
    return {**values, CONF_ASSUMED_OS_SHUTDOWN: str(values[CONF_ASSUMED_OS_SHUTDOWN])}


class PowerChuteOptionsFlow(OptionsFlow):
    """Change the defaults of the automatic shutdown settings."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and store the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, _suggested_options(self.config_entry.options)
            ),
        )
