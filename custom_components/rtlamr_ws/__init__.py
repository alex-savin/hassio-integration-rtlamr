"""
RTLAMR WebSocket Integration for Home Assistant.

Consumes meter readings from the rtlamr-ws Go add-on via WebSocket
and exposes them as sensors with automatic discovery.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
from dataclasses import dataclass, field
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    CONF_WS_URL,
    DOMAIN,
    HEARTBEAT,
    PLATFORMS,
    RECONNECT_DELAY,
    WARN_AFTER_FAILURES,
    signal_connection,
    signal_new_sensor,
    signal_update,
)

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class RtlamrData:
    """What the listener knows; the sensors read it."""

    # The latest message of each meter, by meter ID
    readings: dict[str, dict[str, Any]] = field(default_factory=dict)
    connected: bool = False


type RtlamrConfigEntry = ConfigEntry[RtlamrData]


def _parse_number(value: Any) -> float | None:
    """Return a reading as a number, or None if it is not one."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _parse_message(payload: str) -> dict[str, Any] | None:
    """Parse a WebSocket message and extract meter reading."""
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        _LOGGER.debug("Ignoring non-JSON payload: %s", payload[:100])
        return None

    if not isinstance(data, dict):
        return None

    meter_id = data.get("meter_id") or data.get("id")
    if meter_id is None or data.get("reading") is None:
        _LOGGER.debug("Message missing meter_id or reading: %s", data)
        return None

    # Never replace a bad reading with a number: a meter that seems to drop to 0
    # counts as consumption when it is back.
    reading = _parse_number(data["reading"])
    if reading is None:
        _LOGGER.warning(
            "Ignoring reading of meter %s, which is not a number: %r",
            meter_id,
            data["reading"],
        )
        return None

    return {
        "meter_id": str(meter_id),
        "reading": reading,
        "attributes": data.get("attributes") or {},
        "last_seen": data.get("lastseen") or data.get("last_seen"),
    }


def _handle_reading(
    hass: HomeAssistant, entry: RtlamrConfigEntry, msg: dict[str, Any]
) -> None:
    """Store a meter reading and dispatch it to the sensors."""
    meter_id = msg["meter_id"]
    is_new = meter_id not in entry.runtime_data.readings
    entry.runtime_data.readings[meter_id] = msg

    if is_new:
        async_dispatcher_send(hass, signal_new_sensor(entry.entry_id), meter_id)
    async_dispatcher_send(hass, signal_update(entry.entry_id), meter_id)


def _set_connected(
    hass: HomeAssistant, entry: RtlamrConfigEntry, connected: bool
) -> None:
    """Store whether the add-on is connected and tell the sensors."""
    if entry.runtime_data.connected != connected:
        entry.runtime_data.connected = connected
        async_dispatcher_send(hass, signal_connection(entry.entry_id))


async def _listen_ws(hass: HomeAssistant, entry: RtlamrConfigEntry, url: str) -> None:
    """Persistent WebSocket listener loop with auto-reconnect."""
    session = async_get_clientsession(hass)
    failures = 0

    while True:
        try:
            async with session.ws_connect(url, heartbeat=HEARTBEAT) as websocket:
                _LOGGER.info("Connected to RTLAMR WebSocket at %s", url)
                failures = 0
                _set_connected(hass, entry, True)

                async for message in websocket:
                    if message.type is not aiohttp.WSMsgType.TEXT:
                        continue
                    if parsed := _parse_message(message.data):
                        _handle_reading(hass, entry, parsed)

                _LOGGER.info("WebSocket closed (code=%s)", websocket.close_code)
        except Exception as err:  # noqa: BLE001 - the listener must survive anything
            failures += 1
            # Once, and not while the add-on is only starting or restarting
            level = (
                logging.WARNING if failures == WARN_AFTER_FAILURES else logging.DEBUG
            )
            _LOGGER.log(level, "Cannot connect to the add-on at %s: %r", url, err)
        finally:
            _set_connected(hass, entry, False)

        await asyncio.sleep(RECONNECT_DELAY)


async def async_setup_entry(hass: HomeAssistant, entry: RtlamrConfigEntry) -> bool:
    """Set up a config entry."""
    entry.runtime_data = RtlamrData()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # The options win: they hold a URL that was changed after the setup
    url: str = entry.options.get(CONF_WS_URL) or entry.data[CONF_WS_URL]
    # Home Assistant cancels it when the entry unloads or when it stops itself
    entry.async_create_background_task(
        hass, _listen_ws(hass, entry, url), f"{DOMAIN} listener"
    )

    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


async def async_reload_entry(hass: HomeAssistant, entry: RtlamrConfigEntry) -> None:
    """Reload the config entry when it changed."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: RtlamrConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: RtlamrConfigEntry, device: DeviceEntry
) -> bool:
    """Allow to delete a meter that the add-on no longer reports."""
    return not any(
        domain == DOMAIN and meter_id in entry.runtime_data.readings
        for domain, meter_id in device.identifiers
    )
