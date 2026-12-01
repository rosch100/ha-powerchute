"""Constants for the PowerChute integration."""

from datetime import timedelta
from typing import Any

DOMAIN = "powerchute"
DEFAULT_PORT = 6547
CONF_VERIFY_SSL = "verify_ssl"
# PowerChute ships with a self-signed certificate; users can disable verification
# for their own device in the config flow.
DEFAULT_VERIFY_SSL = True
SCAN_INTERVAL = timedelta(seconds=60)

# Options for the automatic shutdown settings (all can be changed by the user).
CONF_SAFETY_MARGIN = "safety_margin_seconds"
CONF_ASSUMED_OS_SHUTDOWN = "assumed_os_shutdown_seconds"
CONF_TURN_OFF_UPS = "turn_off_ups_after_os_shutdown"
CONF_COMMAND_FILE = "command_file"

DEFAULT_SAFETY_MARGIN = 180
DEFAULT_ASSUMED_OS_SHUTDOWN = 180
DEFAULT_TURN_OFF_UPS = True
DEFAULT_COMMAND_FILE = "host-shutdown.cmd"

DEFAULT_OPTIONS: dict[str, Any] = {
    CONF_SAFETY_MARGIN: DEFAULT_SAFETY_MARGIN,
    CONF_ASSUMED_OS_SHUTDOWN: DEFAULT_ASSUMED_OS_SHUTDOWN,
    CONF_TURN_OFF_UPS: DEFAULT_TURN_OFF_UPS,
    CONF_COMMAND_FILE: DEFAULT_COMMAND_FILE,
}

SERVICE_APPLY_RECOMMENDED = "apply_recommended_shutdown_settings"
SERVICE_RUN_COMMAND_FILE_TEST = "run_command_file_test"


def options_with_defaults(options: Any) -> dict[str, Any]:
    """Return the options of an entry, with the default for every option not set yet."""
    return {**DEFAULT_OPTIONS, **options}
