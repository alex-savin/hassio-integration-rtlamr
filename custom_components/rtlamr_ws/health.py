"""Connectivity check of the add-on's HTTP health endpoint."""

from __future__ import annotations

import logging

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=5)


def health_url(ws_url: str) -> str:
    """Return the health endpoint's URL for a WebSocket URL."""
    http_url = ws_url.replace("wss://", "https://").replace("ws://", "http://")
    return f"{http_url.rsplit('/', 1)[0]}/health"


async def async_check_health(hass: HomeAssistant, ws_url: str) -> bool:
    """Return whether the add-on answers."""
    url = health_url(ws_url)
    try:
        async with async_get_clientsession(hass).get(url, timeout=TIMEOUT) as resp:
            if resp.status == 200:
                return True
            _LOGGER.debug("Health check %s returned HTTP %s", url, resp.status)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        _LOGGER.debug("Health check %s failed: %r", url, err)
    return False
