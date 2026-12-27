"""
Constants for the RTLAMR WebSocket custom integration.
"""

from homeassistant.const import Platform

DOMAIN = "rtlamr_ws"
PLATFORMS = [Platform.SENSOR]
DEFAULT_WS_URL = "ws://homeassistant.local:8080/ws"
DEFAULT_TITLE = "RTLAMR WebSocket"

CONF_WS_URL = "websocket_url"

# Event with a reading, from an ESPHome board
EVENT_METER_READING = "esphome.meter_reading"

# Seconds after a board's last reading until it counts as silent. A board that stays on
# one channel hears a gas meter every 25 minutes, and may miss some messages.
BOARD_TIMEOUT = 2 * 60 * 60

# Reconnection delay in seconds
RECONNECT_DELAY = 10

# Failed attempts in a row before a warning; earlier ones may be a restart
WARN_AFTER_FAILURES = 3

# Seconds between pings, which detect a dead connection
HEARTBEAT = 30


def signal_new_sensor(entry_id: str) -> str:
    """Signal name for newly discovered sensors."""
    return f"{DOMAIN}_new_sensor_{entry_id}"


def signal_update(entry_id: str) -> str:
    """Signal name for sensor updates."""
    return f"{DOMAIN}_update_{entry_id}"


def signal_connection(entry_id: str) -> str:
    """Signal name for a gained or lost connection to the add-on."""
    return f"{DOMAIN}_connection_{entry_id}"
