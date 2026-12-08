"""Prefill helpers for the GitHub tested-device issue form."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from custom_components.powerchute.tested_device_report import (
    build_issue_url,
    build_report_url,
    integration_version,
    issues_new_url,
    notification_message,
)
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.exceptions import ServiceValidationError


def test_build_issue_url_prefills_known_fields() -> None:
    url = build_issue_url(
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


def test_issues_new_url_and_version_come_from_manifest() -> None:
    assert issues_new_url() == "https://github.com/rosch100/ha-powerchute/issues/new"
    assert integration_version().strip()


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
    url, model = build_report_url(data)
    assert model == "Back-UPS XS 700U"
    query = parse_qs(urlparse(url).query)
    assert query["software_version"] == ["1.6.1.301"]
    assert query["ha-version"] == [HA_VERSION]
    assert query["integration-version"] == [integration_version()]


def test_build_report_url_requires_model() -> None:
    with pytest.raises(ServiceValidationError, match="UPS model"):
        build_report_url({"firmware": "924.Z3"})
