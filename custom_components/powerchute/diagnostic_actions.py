"""Persisted outcomes of short diagnostic actions (command file test)."""

from __future__ import annotations

import re
from typing import Any, Final

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

DIAGNOSTIC_ACTIONS_STORAGE_VERSION: Final = 1

# Exact status tokens from the device (locale variants). Avoid bare substring "ok"
# so values like "nok" are not treated as success.
_SUCCESS_TOKENS: Final = frozenset(
    {"pass", "passed", "bestand", "bestanden", "ok", "success", "erfolg", "good"}
)
_FAILURE_TOKENS: Final = frozenset(
    {"fail", "failed", "fehl", "fehlgeschlagen", "error", "fehler", "bad", "nok"}
)
_TOKEN_RE: Final = re.compile(r"[a-z0-9äöüß]+", re.IGNORECASE)


def diagnostic_actions_store(
    hass: HomeAssistant, entry_id: str
) -> Store[dict[str, Any]]:
    """Persistent diagnostic-action record for one config entry."""
    return Store(
        hass,
        DIAGNOSTIC_ACTIONS_STORAGE_VERSION,
        f"{DOMAIN}_diagnostic_actions_{entry_id}",
    )


def empty_diagnostic_actions_state() -> dict[str, Any]:
    """Initial store content before any command file test."""
    return {
        "last_command_file_test": None,
        "last_command_file_test_result": None,
    }


def recorded_at() -> str:
    """UTC ISO timestamp for a successful diagnostic action."""
    return dt_util.utcnow().isoformat()


def selftest_status_failed(status: str | None) -> bool:
    """True when the device self-test status text clearly indicates failure."""
    if not isinstance(status, str) or not status.strip():
        return False
    tokens = {match.group(0).casefold() for match in _TOKEN_RE.finditer(status)}
    if tokens & _SUCCESS_TOKENS:
        return False
    return bool(tokens & _FAILURE_TOKENS)
