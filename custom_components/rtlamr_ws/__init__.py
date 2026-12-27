"""
RTLAMR WebSocket Integration for Home Assistant.

Consumes meter readings from the rtlamr-ws Go add-on via WebSocket and from
ESPHome boards via events, and exposes them as sensors with automatic discovery.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    CONF_WS_URL,
    DOMAIN,
    EVENT_METER_READING,
    HEARTBEAT,
    PLATFORMS,
    RECONNECT_DELAY,
    WARN_AFTER_FAILURES,
    signal_connection,
    signal_new_sensor,
    signal_update,
)
from .meter import Meter, parse_event, parse_message

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class RtlamrData:
    """What the listener knows; the sensors read it."""

    # Whether the add-on is used at all, or only ESPHome boards
    has_addon: bool
    connected: bool = False
    # By meter ID
    meters: dict[str, Meter] = field(default_factory=dict)


type RtlamrConfigEntry = ConfigEntry[RtlamrData]


def _handle_reading(
    hass: HomeAssistant,
    entry: RtlamrConfigEntry,
    message: dict[str, Any],
    from_board: bool,
) -> None:
    """Store a meter reading and dispatch it to the sensors."""
    data = entry.runtime_data
    meter_id = message["meter_id"]
    meter = data.meters.setdefault(meter_id, Meter())
    is_new = not meter.live
    meter.live = True
    if from_board:
        meter.board = message
    else:
        meter.addon = message

    if from_board and data.has_addon and meter.units_differ and not meter.warned:
        meter.warned = True
        _LOGGER.warning(
            "Ignoring the ESPHome board's readings of meter %s: its unit is not the "
            "one in the add-on's options",
            meter_id,
        )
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
                    if parsed := parse_message(message.data):
                        _handle_reading(hass, entry, parsed, from_board=False)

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
    # The options win: they hold a URL that was changed after the setup. It is empty
    # if there are only ESPHome boards.
    url: str | None = entry.options.get(CONF_WS_URL, entry.data.get(CONF_WS_URL))
    entry.runtime_data = RtlamrData(has_addon=bool(url))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def handle_event(event: Event) -> None:
        if message := parse_event(event.data):
            _handle_reading(hass, entry, message, from_board=True)

    entry.async_on_unload(hass.bus.async_listen(EVENT_METER_READING, handle_event))

    if url:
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
    """Allow to delete a meter that is no longer reported."""
    meters = entry.runtime_data.meters
    return not any(
        domain == DOMAIN and meter_id in meters and meters[meter_id].live
        for domain, meter_id in device.identifiers
    )
