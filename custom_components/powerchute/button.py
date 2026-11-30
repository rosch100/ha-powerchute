"""PowerChute button that runs the selected command file (the "Test" button of the web UI)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import CONF_HOST, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PowerChuteConfigEntry
from .client import PowerChuteError
from .coordinator import PowerChuteCoordinator
from .device import device_info

# Each press runs the command file. A host shutdown in that file really shuts the host down,
# so the button is disabled in the entity registry by default and must be enabled on purpose.
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerChuteConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the command file test button and drop buttons that are no longer offered."""
    coordinator = entry.runtime_data
    host = entry.data[CONF_HOST]
    valid_ids = {f"powerchute_{host}_run_command_file_test"}
    registry = er.async_get(hass)
    for registry_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (
            registry_entry.domain == "button"
            and registry_entry.unique_id not in valid_ids
        ):
            registry.async_remove(registry_entry.entity_id)
    async_add_entities(
        [
            PowerChuteRunCommandFileTestButton(
                coordinator,
                entry.data[CONF_HOST],
                device_info(entry, coordinator.data),
            )
        ]
    )


class PowerChuteRunCommandFileTestButton(
    CoordinatorEntity[PowerChuteCoordinator], ButtonEntity
):
    """Runs the command file that is selected on the PowerChute shutdown page."""

    _attr_has_entity_name = True
    _attr_translation_key = "run_command_file_test"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: PowerChuteCoordinator,
        host: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"powerchute_{host}_run_command_file_test"
        self._attr_device_info = device_info

    async def async_press(self) -> None:
        """Run the selected command file on the UPS host."""
        try:
            await self.coordinator.client.async_run_command_file_test()
        except PowerChuteError as err:
            raise HomeAssistantError(f"Command file test failed: {err}") from err
