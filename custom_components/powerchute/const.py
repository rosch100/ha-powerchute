"""Constants for the PowerChute integration."""

from datetime import timedelta

DOMAIN = "powerchute"
DEFAULT_PORT = 6547
CONF_VERIFY_SSL = "verify_ssl"
# PowerChute ships with a self-signed certificate; users can disable verification
# for their own device in the config flow.
DEFAULT_VERIFY_SSL = True
SCAN_INTERVAL = timedelta(seconds=60)
