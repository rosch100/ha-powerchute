"""Diagnostic action outcomes visible in Home Assistant."""

from __future__ import annotations

from custom_components.powerchute.client import PowerChuteSelftestFailed
from custom_components.powerchute.diagnostic_actions import selftest_status_failed


def test_selftest_status_failed_detects_locale_variants() -> None:
    assert selftest_status_failed("Failed") is True
    assert selftest_status_failed("Fehlgeschlagen") is True
    assert selftest_status_failed("Bestanden") is False
    assert selftest_status_failed("Passed") is False
    assert selftest_status_failed("Unbekannt") is False
    assert selftest_status_failed(None) is False
    assert selftest_status_failed("") is False
    # Substring trap: "ok" must not match inside "nok"
    assert selftest_status_failed("nok") is True


def test_selftest_failed_is_a_powerchute_error() -> None:
    err = PowerChuteSelftestFailed("battery self test finished with status: Failed")
    assert isinstance(err, Exception)
    assert "Failed" in str(err)
