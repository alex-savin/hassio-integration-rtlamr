"""A fake add-on that the integration talks to over HTTP and a websocket."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Callable
from typing import Any

import pytest
from aiohttp import web
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.rtlamr_ws as integration
from custom_components.rtlamr_ws.const import (
    CONF_WS_URL,
    DOMAIN,
    EVENT_METER_READING,
)

ENTITY = "sensor.water_meter_1"


def reading(value: Any, meter: str = "1", **attributes: Any) -> dict[str, Any]:
    """Return a message like those of the add-on."""
    return {
        "meter_id": meter,
        "reading": value,
        "last_seen": attributes.pop("last_seen", None),
        "attributes": {
            "meter_name": "water",
            "unit_of_measurement": "gal",
            "device_class": "water",
            "state_class": "total_increasing",
            **attributes,
        },
    }


def board_reading(
    hass: HomeAssistant, value: Any, meter: str = "1", **data: str
) -> None:
    """Fire an event like those of an ESPHome board, in which all values are text."""
    hass.bus.async_fire(
        EVENT_METER_READING,
        {
            "device_id": "abc",
            "receiver": "water-meter",
            "meter_id": meter,
            "reading": value,
            "protocol": "r900",
            "meter_name": "water",
            "device_class": "water",
            "unit_of_measurement": "gal",
            "Leak": "1",
            "LeakNow": "0",
            "BackFlow": "0",
            "TamperPhy": "0",
            "TamperEnc": "0",
            **data,
        },
    )


class FakeAddon:
    """Sends its cached messages to each new client, like the add-on."""

    def __init__(self) -> None:
        self.cached: list[dict[str, Any]] = []
        self.sockets: list[web.WebSocketResponse] = []
        self.port = 0
        self._runner: web.AppRunner | None = None

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}/ws"

    async def _ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        for message in self.cached:
            await ws.send_json(message)
        self.sockets.append(ws)
        async for _ in ws:
            pass
        return ws

    async def _health(self, request: web.Request) -> web.Response:
        return web.Response(text="ok")

    async def start(self) -> None:
        """Start, on the same port as before if there was one."""
        app = web.Application()
        app.router.add_get("/ws", self._ws)
        app.router.add_get("/health", self._health)
        self._runner = web.AppRunner(app, shutdown_timeout=0.1)
        await self._runner.setup()
        await web.TCPSite(self._runner, "127.0.0.1", self.port).start()
        self.port = self._runner.addresses[0][1]

    async def stop(self) -> None:
        if self._runner:
            await self._runner.cleanup()
            self._runner = None

    async def send(self, message: dict[str, Any]) -> None:
        await self.sockets[-1].send_json(message)


async def until(hass: HomeAssistant, condition: Callable[[], bool]) -> None:
    """Wait for something that arrives over a real socket."""
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)
    await hass.async_block_till_done()


async def until_state(hass: HomeAssistant, state: str, entity: str = ENTITY) -> None:
    """Wait for the state of a sensor."""
    await until(
        hass, lambda: (s := hass.states.get(entity)) is not None and s.state == state
    )


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components."""


@pytest.fixture(autouse=True)
def _reconnect_quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(integration, "RECONNECT_DELAY", 0.05)


@pytest.fixture
async def addon(socket_enabled: None) -> AsyncGenerator[FakeAddon]:
    fake = FakeAddon()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def entry(
    hass: HomeAssistant, addon: FakeAddon
) -> AsyncGenerator[MockConfigEntry]:
    config_entry = MockConfigEntry(
        domain=DOMAIN, unique_id=DOMAIN, data={CONF_WS_URL: addon.url}
    )
    config_entry.add_to_hass(hass)
    yield config_entry
    if config_entry.state.recoverable:
        await hass.config_entries.async_unload(config_entry.entry_id)
