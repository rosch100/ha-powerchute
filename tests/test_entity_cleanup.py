"""Entities of sensors that PowerChute no longer offers are removed from the registry."""

from __future__ import annotations

import pytest
from custom_components.powerchute.client import PowerChuteClient
from custom_components.powerchute.const import CONF_VERIFY_SSL, DOMAIN
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry


async def test_orphaned_sensor_and_old_button_are_removed(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _get_data(self: PowerChuteClient) -> dict[str, str]:
        return {"os_shutdown_delay": "0"}

    monkeypatch.setattr(PowerChuteClient, "get_data", _get_data)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PowerChute",
        data={
            CONF_HOST: "pc.example",
            CONF_PORT: 6547,
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "secret",
            CONF_VERIFY_SSL: False,
        },
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    host = entry.data[CONF_HOST]
    registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"powerchute_{host}_recommended_runtime_threshold",
        config_entry=entry,
    )
    registry.async_get_or_create(
        "button",
        DOMAIN,
        f"powerchute_{host}_command_file_test",
        config_entry=entry,
    )
    registry.async_get_or_create(
        "button",
        DOMAIN,
        f"powerchute_{host}_run_command_file_test",
        config_entry=entry,
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert (
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"powerchute_{host}_recommended_runtime_threshold"
        )
        is None
    )
    assert (
        registry.async_get_entity_id(
            "button", DOMAIN, f"powerchute_{host}_command_file_test"
        )
        is None
    )
    assert (
        registry.async_get_entity_id(
            "button", DOMAIN, f"powerchute_{host}_run_command_file_test"
        )
        is None
    )


async def test_model_firmware_and_serial_sensors_move_to_device_info(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sensors of earlier versions are removed; the values stay in the device information."""

    async def _get_data(self: PowerChuteClient) -> dict[str, str]:
        return {"ups_model": "Back-UPS XS 700U", "firmware": "924.Z3", "serial": "E1"}

    monkeypatch.setattr(PowerChuteClient, "get_data", _get_data)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PowerChute",
        data={
            CONF_HOST: "pc.example",
            CONF_PORT: 6547,
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "secret",
            CONF_VERIFY_SSL: False,
        },
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    host = entry.data[CONF_HOST]
    keys = ("ups_model", "firmware", "serial")
    for key in keys:
        registry.async_get_or_create(
            "sensor", DOMAIN, f"powerchute_{host}_{key}", config_entry=entry
        )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    for key in keys:
        assert (
            registry.async_get_entity_id("sensor", DOMAIN, f"powerchute_{host}_{key}")
            is None
        ), key
