"""The service of the integration has a name and a description in every language."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from custom_components.powerchute.const import SERVICE_APPLY_RECOMMENDED

COMPONENT = Path(__file__).parent.parent / "custom_components" / "powerchute"


@pytest.mark.parametrize(
    "path", ["strings.json", "translations/en.json", "translations/de.json"]
)
def test_service_has_name_description_and_entry_field(path: str) -> None:
    service = json.loads((COMPONENT / path).read_text(encoding="utf-8"))["services"][
        SERVICE_APPLY_RECOMMENDED
    ]
    assert service["name"]
    assert service["description"]
    assert service["fields"]["entry_id"]["name"]
    assert service["fields"]["entry_id"]["description"]
