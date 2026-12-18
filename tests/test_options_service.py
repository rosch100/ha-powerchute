"""Options flow, apply service and the calculated sensor, in a Home Assistant instance."""

from __future__ import annotations

from typing import Any

import pytest
from custom_components.powerchute.client import (
    PowerChuteClient,
    PowerChuteError,
    PowerChuteUnverifiedError,
)
from custom_components.powerchute.const import (
    CONF_ASSUMED_OS_SHUTDOWN,
    CONF_AUTO_APPLY_SHUTDOWN_SETTINGS,
    CONF_COMMAND_FILE,
    CONF_ENABLE_SCHEDULED_SELFTEST,
    CONF_PING_TARGET,
    CONF_SAFETY_MARGIN,
    CONF_SELFTEST_INTERVAL_DAYS,
    CONF_TURN_OFF_UPS,
    CONF_VERIFY_SSL,
    DEFAULT_OPTIONS,
    DOMAIN,
    SERVICE_APPLY_RECOMMENDED,
    options_with_defaults,
)
from custom_components.powerchute.shutdown_settings_form import ShutdownValues
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    STATE_UNKNOWN,
)
from homeassistant.core import Context, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, MockUser

ENTRY_DATA: dict[str, Any] = {
    CONF_HOST: "pc.example",
    CONF_PORT: 6547,
    CONF_USERNAME: "admin",
    CONF_PASSWORD: "secret",
    CONF_VERIFY_SSL: False,
}

# Device already shows the calculated settings (360 = 0 delay + 180 OS shutdown + 180 margin).
# Automatic apply is off by default, so setup never writes.
READINGS: dict[str, str] = {
    "os_shutdown_delay": "0",
    "os_shutdown_countdown": "180",
    "low_runtime_threshold": "360",
    "shutdown_mode": "run_limit",
    "time_on_battery_threshold": "300",
    "shutdown_type": "0",
    "RuntimeRemaining": "2",
    "ups_model": "Back-UPS XS 700U",
}


@pytest.fixture
def readings(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Readings returned by every coordinator refresh; tests change the dict."""
    data = dict(READINGS)

    async def _get_data(self: PowerChuteClient) -> dict[str, str]:
        return dict(data)

    monkeypatch.setattr(PowerChuteClient, "get_data", _get_data)
    return data


@pytest.fixture(autouse=True)
def applied(monkeypatch: pytest.MonkeyPatch) -> list[ShutdownValues]:
    """Records the values passed to the write; no test writes to a device."""
    calls: list[ShutdownValues] = []

    async def _apply(self: PowerChuteClient, values: ShutdownValues) -> None:
        calls.append(values)

    monkeypatch.setattr(PowerChuteClient, "async_apply_shutdown_settings", _apply)
    return calls


async def _loaded_entry(
    hass: HomeAssistant, options: dict[str, Any] | None = None
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PowerChute",
        data=ENTRY_DATA,
        options=options or {},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


def test_defaults_fill_missing_options() -> None:
    assert options_with_defaults({}) == DEFAULT_OPTIONS
    assert options_with_defaults({CONF_SAFETY_MARGIN: 240})[CONF_SAFETY_MARGIN] == 240
    assert (
        options_with_defaults({CONF_SAFETY_MARGIN: 240})[CONF_COMMAND_FILE]
        == "host-shutdown.cmd"
    )


async def test_recommended_sensor_uses_defaults(
    hass: HomeAssistant, readings: dict[str, str]
) -> None:
    entry = await _loaded_entry(hass)

    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor",
        DOMAIN,
        f"powerchute_{ENTRY_DATA[CONF_HOST]}_recommended_runtime_limit",
    )
    assert entity_id is not None
    # 0 s applications + 180 s OS shutdown + 180 s safety margin
    assert hass.states.get(entity_id).state == "360"
    assert entry.state is ConfigEntryState.LOADED


async def test_options_change_reloads_and_updates_sensor(
    hass: HomeAssistant, readings: dict[str, str]
) -> None:
    entry = await _loaded_entry(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_AUTO_APPLY_SHUTDOWN_SETTINGS: False,
            CONF_SAFETY_MARGIN: 240,
            CONF_ASSUMED_OS_SHUTDOWN: "120",
            CONF_TURN_OFF_UPS: False,
            CONF_COMMAND_FILE: "my.cmd",
            CONF_ENABLE_SCHEDULED_SELFTEST: False,
            CONF_SELFTEST_INTERVAL_DAYS: 90,
        },
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SELFTEST_INTERVAL_DAYS] == 90
    assert entry.options[CONF_SAFETY_MARGIN] == 240
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor",
        DOMAIN,
        f"powerchute_{ENTRY_DATA[CONF_HOST]}_recommended_runtime_limit",
    )
    # 0 + 120 + 240
    assert hass.states.get(entity_id).state == "360"


async def test_options_reject_unknown_shutdown_time(
    hass: HomeAssistant, readings: dict[str, str]
) -> None:
    entry = await _loaded_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)

    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_AUTO_APPLY_SHUTDOWN_SETTINGS: False,
                CONF_SAFETY_MARGIN: 180,
                CONF_ASSUMED_OS_SHUTDOWN: "90",
                CONF_TURN_OFF_UPS: True,
                CONF_COMMAND_FILE: "host-shutdown.cmd",
            },
        )


async def test_apply_service_writes_recommended_values(
    hass: HomeAssistant, readings: dict[str, str], applied: list[ShutdownValues]
) -> None:
    entry = await _loaded_entry(hass)

    await hass.services.async_call(
        DOMAIN,
        SERVICE_APPLY_RECOMMENDED,
        {"entry_id": entry.entry_id},
        blocking=True,
    )

    assert applied == [
        ShutdownValues(
            mode="run_limit",
            time_on_battery=300,
            runtime_limit=360,
            shutdown_type="0",
            turn_off_ups=True,
            os_shutdown_seconds=180,
            command_file="host-shutdown.cmd",
            application_delay_seconds=0,
        )
    ]


async def test_apply_service_uses_changed_options(
    hass: HomeAssistant, readings: dict[str, str], applied: list[ShutdownValues]
) -> None:
    entry = await _loaded_entry(
        hass,
        {
            CONF_SAFETY_MARGIN: 120,
            CONF_ASSUMED_OS_SHUTDOWN: 240,
            CONF_TURN_OFF_UPS: False,
            CONF_COMMAND_FILE: "other.cmd",
        },
    )

    await hass.services.async_call(
        DOMAIN, SERVICE_APPLY_RECOMMENDED, {"entry_id": entry.entry_id}, blocking=True
    )

    assert applied[0].runtime_limit == 360
    assert applied[0].os_shutdown_seconds == 240
    assert applied[0].turn_off_ups is False
    assert applied[0].command_file == "other.cmd"


async def test_apply_service_rejects_limit_above_maximum(
    hass: HomeAssistant, readings: dict[str, str], applied: list[ShutdownValues]
) -> None:
    entry = await _loaded_entry(hass, {CONF_SAFETY_MARGIN: 400})

    with pytest.raises(ServiceValidationError, match="exceeds the maximum"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_APPLY_RECOMMENDED,
            {"entry_id": entry.entry_id},
            blocking=True,
        )
    assert applied == []


async def test_apply_service_refuses_missing_reading(
    hass: HomeAssistant, readings: dict[str, str], applied: list[ShutdownValues]
) -> None:
    del readings["os_shutdown_delay"]
    entry = await _loaded_entry(hass)

    with pytest.raises(ServiceValidationError, match="os_shutdown_delay"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_APPLY_RECOMMENDED,
            {"entry_id": entry.entry_id},
            blocking=True,
        )
    assert applied == []


async def test_apply_service_refuses_missing_shutdown_type(
    hass: HomeAssistant, readings: dict[str, str], applied: list[ShutdownValues]
) -> None:
    del readings["shutdown_type"]
    entry = await _loaded_entry(hass)

    with pytest.raises(ServiceValidationError, match="shutdown_type"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_APPLY_RECOMMENDED,
            {"entry_id": entry.entry_id},
            blocking=True,
        )


async def test_apply_service_rejects_unknown_entry(
    hass: HomeAssistant, readings: dict[str, str], applied: list[ShutdownValues]
) -> None:
    await _loaded_entry(hass)

    with pytest.raises(ServiceValidationError, match="No PowerChute entry"):
        await hass.services.async_call(
            DOMAIN, SERVICE_APPLY_RECOMMENDED, {"entry_id": "missing"}, blocking=True
        )


async def test_apply_service_rejects_entry_of_other_domain(
    hass: HomeAssistant, readings: dict[str, str], applied: list[ShutdownValues]
) -> None:
    await _loaded_entry(hass)
    other = MockConfigEntry(domain="other_integration", title="x", data={})
    other.add_to_hass(hass)

    with pytest.raises(ServiceValidationError, match="No PowerChute entry"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_APPLY_RECOMMENDED,
            {"entry_id": other.entry_id},
            blocking=True,
        )


async def test_apply_service_rejects_entry_that_is_not_loaded(
    hass: HomeAssistant, readings: dict[str, str], applied: list[ShutdownValues]
) -> None:
    await _loaded_entry(hass)
    unloaded = MockConfigEntry(domain=DOMAIN, title="second", data=ENTRY_DATA)
    unloaded.add_to_hass(hass)

    with pytest.raises(ServiceValidationError, match="is not loaded"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_APPLY_RECOMMENDED,
            {"entry_id": unloaded.entry_id},
            blocking=True,
        )
    assert applied == []


async def test_apply_service_reports_refused_write(
    hass: HomeAssistant, readings: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _refused(self: PowerChuteClient, values: ShutdownValues) -> None:
        raise PowerChuteError("PowerChute did not store turnOffCountdownSetting")

    monkeypatch.setattr(PowerChuteClient, "async_apply_shutdown_settings", _refused)
    entry = await _loaded_entry(hass)

    with pytest.raises(HomeAssistantError, match="did not accept"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_APPLY_RECOMMENDED,
            {"entry_id": entry.entry_id},
            blocking=True,
        )


async def test_options_form_accepts_the_suggested_values_unchanged(
    hass: HomeAssistant, readings: dict[str, str]
) -> None:
    """Submitting the form without changes must store the options (dropdown values are text)."""
    entry = await _loaded_entry(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    suggested = {
        key.schema: key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description and "suggested_value" in key.description
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input=suggested
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_options_reject_safety_margin_above_what_fits(
    hass: HomeAssistant, readings: dict[str, str]
) -> None:
    """Largest OS shutdown choice (240 s) plus margin must stay within 480 s."""
    entry = await _loaded_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)

    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_AUTO_APPLY_SHUTDOWN_SETTINGS: False,
                CONF_SAFETY_MARGIN: 241,
                CONF_ASSUMED_OS_SHUTDOWN: "180",
                CONF_TURN_OFF_UPS: True,
                CONF_COMMAND_FILE: "host-shutdown.cmd",
            },
        )


async def test_options_reject_safety_margin_below_the_minimum(
    hass: HomeAssistant, readings: dict[str, str]
) -> None:
    """Smallest OS shutdown choice (60 s) plus margin must reach 120 s."""
    entry = await _loaded_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)

    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_AUTO_APPLY_SHUTDOWN_SETTINGS: False,
                CONF_SAFETY_MARGIN: 59,
                CONF_ASSUMED_OS_SHUTDOWN: "60",
                CONF_TURN_OFF_UPS: True,
                CONF_COMMAND_FILE: "host-shutdown.cmd",
            },
        )


async def test_options_reject_empty_command_file(
    hass: HomeAssistant, readings: dict[str, str]
) -> None:
    entry = await _loaded_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)

    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_AUTO_APPLY_SHUTDOWN_SETTINGS: False,
                CONF_SAFETY_MARGIN: 180,
                CONF_ASSUMED_OS_SHUTDOWN: "180",
                CONF_TURN_OFF_UPS: True,
                CONF_COMMAND_FILE: "",
            },
        )


async def test_options_reject_path_like_command_file(
    hass: HomeAssistant, readings: dict[str, str]
) -> None:
    entry = await _loaded_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)

    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_AUTO_APPLY_SHUTDOWN_SETTINGS: False,
                CONF_SAFETY_MARGIN: 180,
                CONF_ASSUMED_OS_SHUTDOWN: "180",
                CONF_TURN_OFF_UPS: True,
                CONF_COMMAND_FILE: "../evil.cmd",
                CONF_ENABLE_SCHEDULED_SELFTEST: False,
                CONF_SELFTEST_INTERVAL_DAYS: 30,
            },
        )


async def test_options_reject_invalid_ping_target(
    hass: HomeAssistant, readings: dict[str, str]
) -> None:
    entry = await _loaded_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)

    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_AUTO_APPLY_SHUTDOWN_SETTINGS: False,
                CONF_SAFETY_MARGIN: 180,
                CONF_ASSUMED_OS_SHUTDOWN: "180",
                CONF_TURN_OFF_UPS: True,
                CONF_COMMAND_FILE: "host-shutdown.cmd",
                CONF_ENABLE_SCHEDULED_SELFTEST: False,
                CONF_SELFTEST_INTERVAL_DAYS: 30,
                CONF_PING_TARGET: "evil;rm",
            },
        )


async def test_recommended_limit_sensor_is_unknown_when_it_cannot_be_written(
    hass: HomeAssistant, readings: dict[str, str]
) -> None:
    """400 s delay + 240 s OS shutdown + 240 s margin exceeds 480 s: no value, no error."""
    readings["os_shutdown_delay"] = "400"
    entry = await _loaded_entry(
        hass, {CONF_SAFETY_MARGIN: 240, CONF_ASSUMED_OS_SHUTDOWN: 240}
    )

    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor",
        DOMAIN,
        f"powerchute_{ENTRY_DATA[CONF_HOST]}_recommended_runtime_limit",
    )
    assert hass.states.get(entity_id).state == STATE_UNKNOWN
    assert entry.state is ConfigEntryState.LOADED


async def test_apply_service_uses_values_read_just_before_the_write(
    hass: HomeAssistant, readings: dict[str, str], applied: list[ShutdownValues]
) -> None:
    entry = await _loaded_entry(hass)
    readings["os_shutdown_delay"] = "60"

    await hass.services.async_call(
        DOMAIN,
        SERVICE_APPLY_RECOMMENDED,
        {"entry_id": entry.entry_id},
        blocking=True,
    )

    # 60 s delay + 180 s OS shutdown + 180 s margin
    assert applied[0].application_delay_seconds == 60
    assert applied[0].runtime_limit == 420


async def test_apply_service_refuses_when_the_device_cannot_be_read(
    hass: HomeAssistant,
    readings: dict[str, str],
    applied: list[ShutdownValues],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = await _loaded_entry(hass)

    async def _unreachable(self: PowerChuteClient) -> dict[str, str]:
        raise PowerChuteError("PowerChute not reachable: offline")

    monkeypatch.setattr(PowerChuteClient, "get_data", _unreachable)

    with pytest.raises(HomeAssistantError, match="could not be read"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_APPLY_RECOMMENDED,
            {"entry_id": entry.entry_id},
            blocking=True,
        )
    assert applied == []


async def test_apply_service_reports_an_unverified_write(
    hass: HomeAssistant,
    readings: dict[str, str],
    applied: list[ShutdownValues],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = await _loaded_entry(hass)

    async def _unverified(self: PowerChuteClient, values: ShutdownValues) -> None:
        raise PowerChuteUnverifiedError(
            "the settings were sent, but reading them back failed"
        )

    monkeypatch.setattr(PowerChuteClient, "async_apply_shutdown_settings", _unverified)

    with pytest.raises(HomeAssistantError, match="could not be verified"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_APPLY_RECOMMENDED,
            {"entry_id": entry.entry_id},
            blocking=True,
        )


async def test_apply_service_is_admin_only(
    hass: HomeAssistant,
    readings: dict[str, str],
    applied: list[ShutdownValues],
    hass_read_only_user: MockUser,
) -> None:
    entry = await _loaded_entry(hass)

    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_APPLY_RECOMMENDED,
            {"entry_id": entry.entry_id},
            blocking=True,
            context=Context(user_id=hass_read_only_user.id),
        )
    assert applied == []
