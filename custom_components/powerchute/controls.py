"""Writable entities of PowerChute: the options of the shutdown settings and two actions.

An option entity writes the same option as the options flow. Changing it reloads the entry,
so the shutdown settings are calculated again at once. Buttons start the actions that the
services also start.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import options_with_defaults


class PowerChuteControl(Entity):
    """Base of the writable entities: one per PowerChute entry, in the configuration category."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False

    def __init__(
        self,
        entry: ConfigEntry,
        device_info: DeviceInfo,
        unique_suffix: str,
        translation_key: str,
    ) -> None:
        self._entry = entry
        self._attr_device_info = device_info
        self._attr_unique_id = f"powerchute_{entry.data[CONF_HOST]}_{unique_suffix}"
        self._attr_translation_key = translation_key


class PowerChuteOptionControl(PowerChuteControl):
    """Entity that reads and writes one option of the entry."""

    def __init__(
        self,
        entry: ConfigEntry,
        device_info: DeviceInfo,
        option_key: str,
        translation_key: str,
    ) -> None:
        super().__init__(entry, device_info, f"option_{option_key}", translation_key)
        self._option_key = option_key

    @property
    def _current(self) -> Any:
        """The value of the option, with the default if it is not set."""
        return options_with_defaults(self._entry.options)[self._option_key]

    def _store(self, value: Any) -> None:
        """Write the option; the entry reloads and calculates the settings again."""
        self.hass.config_entries.async_update_entry(
            self._entry, options={**self._entry.options, self._option_key: value}
        )
