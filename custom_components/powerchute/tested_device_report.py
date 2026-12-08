"""Build a prefilled GitHub tested-device issue link (no upload from Home Assistant)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from homeassistant.components import persistent_notification
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .device import text_or_none

_MANIFEST_PATH = Path(__file__).with_name("manifest.json")
_TEMPLATE = "tested_device.yml"
_RESULT_DEFAULT = "works"


def _manifest() -> dict[str, Any]:
    return json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))


def integration_version() -> str:
    """Return the integration version from manifest.json."""
    version = _manifest().get("version")
    if not isinstance(version, str) or not version.strip():
        raise RuntimeError("manifest.json is missing a non-empty version")
    return version.strip()


def issues_new_url() -> str:
    """Return the GitHub new-issue URL derived from the issue tracker."""
    tracker = _manifest().get("issue_tracker")
    if not isinstance(tracker, str) or not tracker.strip():
        raise RuntimeError("manifest.json is missing issue_tracker")
    return f"{tracker.rstrip('/')}/new"


def build_issue_url(
    *,
    manufacturer: str,
    model: str,
    ha_version: str,
    integration_version_value: str,
    software_version: str | None = None,
    firmware: str | None = None,
    hw_version: str | None = None,
    result: str = _RESULT_DEFAULT,
    notes: str | None = None,
) -> str:
    """Return a GitHub issue-form URL with known fields prefilled."""
    fields: dict[str, str] = {
        "template": _TEMPLATE,
        "title": f"[Device]: {model}",
        "labels": "tested-device",
        "manufacturer": manufacturer,
        "model": model,
        "result": result,
        "ha-version": ha_version,
        "integration-version": integration_version_value,
    }
    optional = {
        "software_version": software_version,
        "firmware": firmware,
        "hw_version": hw_version,
        "notes": notes,
    }
    for key, value in optional.items():
        if value:
            fields[key] = value
    return f"{issues_new_url()}?{urlencode(fields)}"


def notification_message(url: str, model: str) -> str:
    """Return the persistent-notification body with the issue link."""
    return (
        f"A GitHub issue form for **{model}** is ready with values from this UPS.\n\n"
        f"[Open the prefilled tested-device form]({url})\n\n"
        "Tick the checklist boxes, add notes if needed, then submit. "
        "Home Assistant does not upload anything; you send the report in the browser."
    )


def build_report_url(data: dict[str, Any]) -> tuple[str, str]:
    """Return (issue_url, model) from the last PowerChute readings."""
    model = text_or_none(data.get("ups_model"))
    if model is None:
        raise ServiceValidationError(
            "UPS model is not available yet; wait for a successful update"
        )
    url = build_issue_url(
        manufacturer="APC",
        model=model,
        software_version=text_or_none(data.get("agent_version")),
        firmware=text_or_none(data.get("firmware")),
        ha_version=HA_VERSION,
        integration_version_value=integration_version(),
    )
    return url, model


async def publish_tested_device_report(
    hass: HomeAssistant, entry_id: str, data: dict[str, Any]
) -> str:
    """Create a persistent notification with the prefilled GitHub link; return the URL."""
    url, model = build_report_url(data)
    persistent_notification.async_create(
        hass,
        notification_message(url, model),
        title="Report tested device",
        notification_id=f"powerchute_tested_device_report_{entry_id}",
    )
    return url
