"""Shared fixtures for the PowerChute integration tests."""

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the custom integration from custom_components in every test."""


@pytest.fixture
def expected_lingering_timers() -> bool:
    """Set-up entries keep their 60 s coordinator refresh timer; that is expected."""
    return True
