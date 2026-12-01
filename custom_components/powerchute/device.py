"""Device information shared by the PowerChute platforms."""

from __future__ import annotations

from typing import Any

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.device_registry import DeviceInfo

from .client import base_url
from .const import DOMAIN


def text_or_none(value: Any) -> str | None:
    """Return the text value; placeholders such as '---' or empty strings become None."""
    if value is None:
        return None
    text = str(value).strip()
    return text if text and text != "---" else None


def device_info(entry: Any, data: dict[str, Any]) -> DeviceInfo:
    """Device page information from PowerChute: model, firmware, and serial number."""
    host = entry.data[CONF_HOST]
    model = text_or_none(data.get("ups_model"))
    return DeviceInfo(
        identifiers={(DOMAIN, host)},
        manufacturer="APC",
        # Same pattern as PowerMaster+: product name followed by the UPS model.
        name=f"PowerChute {model}" if model else "PowerChute",
        model=model,
        # Firmware and serial number are shown in the device information, as NUT does
        # (ups.firmware, ups.serial). PowerChute has no separate hardware version.
        sw_version=text_or_none(data.get("firmware")),
        serial_number=text_or_none(data.get("serial")),
        configuration_url=base_url(host, entry.data[CONF_PORT]),
    )
