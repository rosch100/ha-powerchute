"""Prefill helpers for the GitHub tested-device issue form."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from custom_components.powerchute.tested_device_report import (
    build_issue_url,
    build_report_url,
    notification_message,
    publish_tested_device_report,
)
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

ISSUES_NEW_URL = "https://github.com/rosch100/ha-powerchute/issues/new"
INTEGRATION_VERSION = "0.5.1"


def test_build_issue_url_prefills_known_fields() -> None:
    url = build_issue_url(
        issues_new_url=ISSUES_NEW_URL,
        manufacturer="APC",
        model="Back-UPS XS 700U",
        software_version="1.6.1.301",
        firmware="924.Z3",
        ha_version="2026.12.0",
        integration_version_value="0.4.4",
    )

    parsed = urlparse(url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "github.com"
    assert parsed.path == "/rosch100/ha-powerchute/issues/new"
    query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
    assert query["template"] == "tested_device.yml"
    assert query["title"] == "[Device]: Back-UPS XS 700U"
    assert query["labels"] == "tested-device"
    assert query["manufacturer"] == "APC"
    assert query["model"] == "Back-UPS XS 700U"
    assert query["software_version"] == "1.6.1.301"
    assert query["firmware"] == "924.Z3"
    assert query["result"] == "works"
    assert query["ha-version"] == "2026.12.0"
    assert query["integration-version"] == "0.4.4"
    assert "hw_version" not in query
    assert "notes" not in query


def test_notification_message_contains_link_and_no_upload_claim() -> None:
    message = notification_message("https://example.test/issue", "Back-UPS XS 700U")
    assert "https://example.test/issue" in message
    assert "Back-UPS XS 700U" in message
    assert "does not upload" in message


def test_build_report_url_from_coordinator_data() -> None:
    data: dict[str, Any] = {
        "ups_model": "Back-UPS XS 700U",
        "agent_version": "1.6.1.301",
        "firmware": "924.Z3",
    }
    url, model = build_report_url(
        data,
        integration_version_value=INTEGRATION_VERSION,
        issues_new_url=ISSUES_NEW_URL,
    )
    assert model == "Back-UPS XS 700U"
    query = parse_qs(urlparse(url).query)
    assert query["software_version"] == ["1.6.1.301"]
    assert query["ha-version"] == [HA_VERSION]
    assert query["integration-version"] == [INTEGRATION_VERSION]


def test_build_report_url_requires_model() -> None:
    with pytest.raises(ServiceValidationError, match="UPS model"):
        build_report_url(
            {"firmware": "924.Z3"},
            integration_version_value=INTEGRATION_VERSION,
            issues_new_url=ISSUES_NEW_URL,
        )


async def test_publish_tested_device_report_uses_loaded_integration(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    notifications: list[tuple[str, str]] = []

    async def _fake_integration(_hass: HomeAssistant, domain: str) -> Any:
        assert domain == "powerchute"
        return SimpleNamespace(
            version=INTEGRATION_VERSION,
            manifest={
                "issue_tracker": "https://github.com/rosch100/ha-powerchute/issues"
            },
            issue_tracker=None,
        )

    def _fake_create(_hass: HomeAssistant, message: str, **kwargs: Any) -> None:
        notifications.append((message, kwargs["notification_id"]))

    monkeypatch.setattr(
        "custom_components.powerchute.tested_device_report.async_get_integration",
        _fake_integration,
    )
    monkeypatch.setattr(
        "custom_components.powerchute.tested_device_report.persistent_notification.async_create",
        _fake_create,
    )

    url = await publish_tested_device_report(
        hass,
        "entry-1",
        {
            "ups_model": "Back-UPS XS 700U",
            "agent_version": "1.6.1.301",
            "firmware": "924.Z3",
        },
    )

    query = parse_qs(urlparse(url).query)
    assert query["integration-version"] == [INTEGRATION_VERSION]
    assert len(notifications) == 1
    assert "Back-UPS XS 700U" in notifications[0][0]
    assert notifications[0][1] == "powerchute_tested_device_report_entry-1"
