"""Build a prefilled GitHub tested-device issue link (no upload from Home Assistant)."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from homeassistant.components import persistent_notification
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .device import text_or_none

_TEMPLATE = "tested_device.yml"
_RESULT_DEFAULT = "works"


def build_issue_url(
    *,
    issues_new_url: str,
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
    return f"{issues_new_url}?{urlencode(fields)}"


def notification_message(url: str, model: str) -> str:
    """Return the persistent-notification body with the issue link."""
    return (
        f"A GitHub issue form for **{model}** is ready with values from this UPS.\n\n"
        f"[Open the prefilled tested-device form]({url})\n\n"
        "Tick the checklist boxes, add notes if needed, then submit. "
        "Home Assistant does not upload anything; you send the report in the browser."
    )


def build_report_url(
    data: dict[str, Any],
    *,
    integration_version_value: str,
    issues_new_url: str,
) -> tuple[str, str]:
    """Return (issue_url, model) from the last PowerChute readings."""
    model = text_or_none(data.get("ups_model"))
    if model is None:
        raise ServiceValidationError(
            "UPS model is not available yet; wait for a successful update"
        )
    url = build_issue_url(
        issues_new_url=issues_new_url,
        manufacturer="APC",
        model=model,
        software_version=text_or_none(data.get("agent_version")),
        firmware=text_or_none(data.get("firmware")),
        ha_version=HA_VERSION,
        integration_version_value=integration_version_value,
    )
    return url, model


def _issues_new_url_from_integration(integration: Any) -> str:
    """Derive the GitHub new-issue URL from a loaded Home Assistant integration."""
    tracker = getattr(integration, "issue_tracker", None)
    if not isinstance(tracker, str) or not tracker.strip():
        tracker = integration.manifest.get("issue_tracker")
    if not isinstance(tracker, str) or not tracker.strip():
        raise RuntimeError("integration manifest is missing issue_tracker")
    return f"{tracker.rstrip('/')}/new"


async def publish_tested_device_report(
    hass: HomeAssistant, entry_id: str, data: dict[str, Any]
) -> str:
    """Create a persistent notification with the prefilled GitHub link; return the URL."""
    integration = await async_get_integration(hass, DOMAIN)
    version = integration.version
    if version is None or not str(version).strip():
        raise RuntimeError("integration is missing a non-empty version")
    url, model = build_report_url(
        data,
        integration_version_value=str(version).strip(),
        issues_new_url=_issues_new_url_from_integration(integration),
    )
    persistent_notification.async_create(
        hass,
        notification_message(url, model),
        title="Report tested device",
        notification_id=f"powerchute_tested_device_report_{entry_id}",
    )
    return url
