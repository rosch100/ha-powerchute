"""Writable entities: options written from Home Assistant, and buttons that start the actions."""

from __future__ import annotations

from typing import Any

import pytest
from custom_components.powerchute.client import PowerChuteClient, PowerChuteError
from custom_components.powerchute.const import (
    CONF_ASSUMED_OS_SHUTDOWN,
    CONF_AUTO_APPLY_SHUTDOWN_SETTINGS,
    CONF_COMMAND_FILE,
    CONF_ENABLE_SCHEDULED_SELFTEST,
    CONF_SAFETY_MARGIN,
    CONF_SELFTEST_INTERVAL_DAYS,
    CONF_TURN_OFF_UPS,
    CONF_VERIFY_SSL,
    DOMAIN,
    OS_SHUTDOWN_DEVICE,
)
from custom_components.powerchute.coordinator import PowerChuteCoordinator
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_get_persistent_notifications,
)

from test_entry import SAMPLE_DATA

ENTRY_DATA: dict[str, Any] = {
    CONF_HOST: "pc.example",
    CONF_PORT: 6547,
    CONF_USERNAME: "admin",
    CONF_PASSWORD: "secret",
    CONF_VERIFY_SSL: False,
}


@pytest.fixture
def fake_status(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _get_data(self: PowerChuteClient) -> dict[str, str]:
        return dict(SAMPLE_DATA)

    monkeypatch.setattr(PowerChuteClient, "get_data", _get_data)


async def _setup(
    hass: HomeAssistant, options: dict[str, Any] | None = None
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="PowerChute", data=ENTRY_DATA, options=options or {}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


def _entity_id(hass: HomeAssistant, domain: str, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"powerchute_{ENTRY_DATA[CONF_HOST]}_{key}"
    )
    assert entity_id is not None, key
    return entity_id


@pytest.mark.parametrize(
    ("domain", "key"),
    [
        ("number", "option_safety_margin_seconds"),
        ("number", "option_selftest_interval_days"),
        ("select", "option_assumed_os_shutdown_seconds"),
        ("switch", "option_auto_apply_shutdown_settings"),
        ("switch", "option_enable_scheduled_selftest"),
        ("switch", "option_turn_off_ups_after_os_shutdown"),
        ("text", "option_command_file"),
        ("button", "button_run_battery_selftest"),
        ("button", "button_run_command_file_test"),
    ],
)
async def test_writable_entities_are_in_the_configuration_category(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    fake_status: None,
    domain: str,
    key: str,
) -> None:
    await _setup(hass)

    entity = er.async_get(hass).async_get(_entity_id(hass, domain, key))

    assert entity is not None
    assert entity.entity_category is EntityCategory.CONFIG
    assert entity.disabled_by is None


async def test_safety_margin_is_written_to_the_options(
    hass: HomeAssistant, enable_custom_integrations: None, fake_status: None
) -> None:
    entry = await _setup(hass)

    await hass.services.async_call(
        "number",
        "set_value",
        {
            "entity_id": _entity_id(hass, "number", "option_safety_margin_seconds"),
            "value": 120,
        },
        blocking=True,
    )
    await hass.async_block_till_done()

    assert entry.options[CONF_SAFETY_MARGIN] == 120


async def test_safety_margin_outside_the_range_is_refused(
    hass: HomeAssistant, enable_custom_integrations: None, fake_status: None
) -> None:
    entry = await _setup(hass)

    with pytest.raises(ServiceValidationError, match="range"):
        await hass.services.async_call(
            "number",
            "set_value",
            {
                "entity_id": _entity_id(hass, "number", "option_safety_margin_seconds"),
                "value": 10_000,
            },
            blocking=True,
        )

    assert CONF_SAFETY_MARGIN not in entry.options


async def test_selftest_interval_is_written_in_days(
    hass: HomeAssistant, enable_custom_integrations: None, fake_status: None
) -> None:
    entry = await _setup(hass)

    await hass.services.async_call(
        "number",
        "set_value",
        {
            "entity_id": _entity_id(hass, "number", "option_selftest_interval_days"),
            "value": 14,
        },
        blocking=True,
    )
    await hass.async_block_till_done()

    assert entry.options[CONF_SELFTEST_INTERVAL_DAYS] == 14


async def test_os_shutdown_select_shows_and_writes_the_choice(
    hass: HomeAssistant, enable_custom_integrations: None, fake_status: None
) -> None:
    entry = await _setup(hass)
    entity_id = _entity_id(hass, "select", "option_assumed_os_shutdown_seconds")

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == OS_SHUTDOWN_DEVICE

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id, "option": "60"},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert entry.options[CONF_ASSUMED_OS_SHUTDOWN] == "60"


async def test_switch_writes_the_ups_option(
    hass: HomeAssistant, enable_custom_integrations: None, fake_status: None
) -> None:
    entry = await _setup(hass)
    entity_id = _entity_id(hass, "switch", "option_turn_off_ups_after_os_shutdown")

    assert hass.states.get(entity_id).state == "on"

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": entity_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.options[CONF_TURN_OFF_UPS] is False

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": entity_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.options[CONF_TURN_OFF_UPS] is True


async def test_switch_writes_auto_apply_option(
    hass: HomeAssistant, enable_custom_integrations: None, fake_status: None
) -> None:
    entry = await _setup(hass)
    entity_id = _entity_id(hass, "switch", "option_auto_apply_shutdown_settings")

    assert hass.states.get(entity_id).state == "off"

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": entity_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.options[CONF_AUTO_APPLY_SHUTDOWN_SETTINGS] is True

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": entity_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.options[CONF_AUTO_APPLY_SHUTDOWN_SETTINGS] is False


async def test_switch_writes_scheduled_selftest_option(
    hass: HomeAssistant, enable_custom_integrations: None, fake_status: None
) -> None:
    entry = await _setup(hass)
    entity_id = _entity_id(hass, "switch", "option_enable_scheduled_selftest")

    assert hass.states.get(entity_id).state == "off"

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": entity_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.options[CONF_ENABLE_SCHEDULED_SELFTEST] is True

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": entity_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.options[CONF_ENABLE_SCHEDULED_SELFTEST] is False


async def test_command_file_text_writes_the_name(
    hass: HomeAssistant, enable_custom_integrations: None, fake_status: None
) -> None:
    entry = await _setup(hass)

    await hass.services.async_call(
        "text",
        "set_value",
        {
            "entity_id": _entity_id(hass, "text", "option_command_file"),
            "value": "my-script.cmd",
        },
        blocking=True,
    )
    await hass.async_block_till_done()

    assert entry.options[CONF_COMMAND_FILE] == "my-script.cmd"


async def test_command_file_text_refuses_an_empty_name(
    hass: HomeAssistant, enable_custom_integrations: None, fake_status: None
) -> None:
    entry = await _setup(hass)

    with pytest.raises(ServiceValidationError, match="length"):
        await hass.services.async_call(
            "text",
            "set_value",
            {"entity_id": _entity_id(hass, "text", "option_command_file"), "value": ""},
            blocking=True,
        )

    assert CONF_COMMAND_FILE not in entry.options


async def test_selftest_button_runs_the_battery_self_test(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    fake_status: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def _run(self: PowerChuteCoordinator) -> None:
        calls.append("selftest")

    monkeypatch.setattr(PowerChuteCoordinator, "async_run_selftest", _run)
    await _setup(hass)

    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": _entity_id(hass, "button", "button_run_battery_selftest")},
        blocking=True,
    )

    assert calls == ["selftest"]


async def test_command_file_button_runs_the_test(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    fake_status: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def _run(self: PowerChuteClient) -> str:
        calls.append("command file")
        return "host-shutdown.cmd"

    monkeypatch.setattr(PowerChuteClient, "async_run_command_file_test", _run)
    entry = await _setup(hass)

    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": _entity_id(hass, "button", "button_run_command_file_test")},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert calls == ["command file"]
    assert (
        entry.runtime_data.data["last_command_file_test_result"] == "host-shutdown.cmd"
    )
    assert entry.runtime_data.data.get("last_command_file_test") is not None


async def test_failed_selftest_button_reports_the_reason(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    fake_status: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fail(self: PowerChuteCoordinator) -> None:
        raise PowerChuteError("no mains power")

    monkeypatch.setattr(PowerChuteCoordinator, "async_run_selftest", _fail)
    await _setup(hass)

    with pytest.raises(HomeAssistantError, match="no mains power"):
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": _entity_id(hass, "button", "button_run_battery_selftest")},
            blocking=True,
        )


async def test_failed_command_file_button_reports_the_reason(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    fake_status: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fail(self: PowerChuteClient) -> str:
        raise PowerChuteError("file not found")

    monkeypatch.setattr(PowerChuteClient, "async_run_command_file_test", _fail)
    await _setup(hass)

    with pytest.raises(HomeAssistantError, match="file not found"):
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": _entity_id(hass, "button", "button_run_command_file_test")},
            blocking=True,
        )


async def test_report_tested_device_button_creates_notification(
    hass: HomeAssistant, enable_custom_integrations: None, fake_status: None
) -> None:
    entry = await _setup(hass)
    entity = er.async_get(hass).async_get(
        _entity_id(hass, "button", "button_report_tested_device")
    )
    assert entity is not None
    assert entity.entity_category is EntityCategory.DIAGNOSTIC

    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": _entity_id(hass, "button", "button_report_tested_device")},
        blocking=True,
    )
    await hass.async_block_till_done()

    notifications = async_get_persistent_notifications(hass)
    notification_id = f"powerchute_tested_device_report_{entry.entry_id}"
    assert notification_id in notifications
    message = notifications[notification_id]["message"]
    assert "tested_device.yml" in message
    assert "Back-UPS XS 700U" in message
