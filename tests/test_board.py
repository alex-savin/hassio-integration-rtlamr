"""Tests of the readings from ESPHome boards, alone and together with the add-on."""

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    mock_restore_cache_with_extra_data,
)

from custom_components.rtlamr_ws.const import (
    BOARD_TIMEOUT,
    CONF_WS_URL,
    EVENT_METER_READING,
)

from .conftest import ENTITY, FakeAddon, board_reading, reading, until, until_state
from .test_sensor import register, setup


def ago(**delta: float) -> str:
    return (dt_util.now() - timedelta(**delta)).isoformat(timespec="seconds")


def boards_only(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    hass.config_entries.async_update_entry(entry, data={CONF_WS_URL: ""})


async def test_board_alone(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    boards_only(hass, entry)
    await setup(hass, entry)
    board_reading(hass, "99029.5")
    await until_state(hass, "99029.5")

    attributes = dict(hass.states.get(ENTITY).attributes)
    assert dt_util.parse_datetime(attributes.pop("last_seen"))
    assert attributes == {
        "friendly_name": "Water Meter (1)",
        "meter_name": "water",
        "protocol": "r900",
        "device_class": "water",
        "state_class": "total_increasing",
        "unit_of_measurement": "gal",
        "receiver": "water-meter",
        "Leak": 1,
        "LeakNow": 0,
        "BackFlow": 0,
    }


@pytest.mark.parametrize("bad", ["", "nan", "unknown", None])
async def test_bad_board_reading_is_ignored(
    hass: HomeAssistant, entry: MockConfigEntry, bad: Any
) -> None:
    boards_only(hass, entry)
    await setup(hass, entry)
    board_reading(hass, "100.0")
    await until_state(hass, "100.0")
    board_reading(hass, bad)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "100.0"


async def test_board_updates_the_sensor_of_the_addon(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    options = {"icon": "mdi:cup-water", "meter_name": "garden", "NoUse": 33}
    addon.cached = [reading("100.0", last_seen=ago(minutes=5), Leak=0, **options)]
    await setup(hass, entry)
    entity = "sensor.garden_meter_1"
    await until_state(hass, "100.0", entity)

    board_reading(hass, "101.0")
    await until_state(hass, "101.0", entity)
    assert len(hass.states.async_all("sensor")) == 1
    attributes = hass.states.get(entity).attributes
    assert attributes["icon"] == "mdi:cup-water"
    assert attributes["meter_name"] == "garden"
    assert attributes["receiver"] == "water-meter"
    assert attributes["Leak"] == 1
    assert dt_util.parse_datetime(attributes["last_seen"]) > (
        dt_util.utcnow() - timedelta(minutes=1)
    )

    await addon.send(reading("102.0", last_seen=ago(seconds=-1), **options))
    await until_state(hass, "102.0", entity)
    assert "receiver" not in hass.states.get(entity).attributes


async def test_late_message_of_the_addon_does_not_go_back(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    old = reading("100.0", last_seen=ago(minutes=5), force_update=True)
    addon.cached = [old]
    await setup(hass, entry)
    await until_state(hass, "100.0")
    board_reading(hass, "101.0")
    await until_state(hass, "101.0")

    changes = async_capture_events(hass, "state_changed")
    # Held back by the add-on, and then sent again after a restart
    await addon.send(reading("100.5", last_seen=ago(minutes=1), force_update=True))
    await addon.stop()
    await addon.start()
    await until(hass, lambda: len(addon.sockets) == 2)
    await addon.send(reading("7.0", meter="2"))
    await until_state(hass, "7.0", "sensor.water_meter_2")
    states = [
        e.data["new_state"].state for e in changes if e.data["entity_id"] == ENTITY
    ]
    assert set(states) == {"101.0"}


async def test_board_keeps_the_sensor_available(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    addon.cached = [reading("100.0", last_seen=ago(minutes=5))]
    await setup(hass, entry)
    await until_state(hass, "100.0")
    board_reading(hass, "101.0")
    await until_state(hass, "101.0")

    addon.cached = []
    await addon.stop()
    await until(hass, lambda: not entry.runtime_data.connected)
    assert hass.states.get(ENTITY).state == "101.0"

    now = dt_util.utcnow()
    async_fire_time_changed(hass, now + timedelta(seconds=BOARD_TIMEOUT - 60))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "101.0"
    async_fire_time_changed(hass, now + timedelta(seconds=BOARD_TIMEOUT + 60))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == STATE_UNAVAILABLE

    # Connected again, the last reading holds, whoever sent it
    await addon.start()
    await until_state(hass, "101.0")


@pytest.mark.parametrize(
    ("age", "state"), [({"minutes": 30}, "101.0"), ({"hours": 3}, STATE_UNAVAILABLE)]
)
async def test_restart_restores_the_reading_of_a_board(
    hass: HomeAssistant, entry: MockConfigEntry, age: dict[str, float], state: str
) -> None:
    boards_only(hass, entry)
    register(hass, entry)
    stored = {
        "message": reading("100.0", last_seen=ago(days=1), icon="mdi:cup-water")
        | {"reading": 100.0},
        "board": reading("101.0", last_seen=ago(**age), receiver="water-meter")
        | {"reading": 101.0},
    }
    mock_restore_cache_with_extra_data(
        hass, [(State(ENTITY, STATE_UNAVAILABLE), stored)]
    )
    await setup(hass, entry)
    assert hass.states.get(ENTITY).state == state

    board_reading(hass, "102.0")
    await until_state(hass, "102.0")
    assert hass.states.get(ENTITY).attributes["icon"] == "mdi:cup-water"


async def test_reload_keeps_the_reading_of_a_board(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    addon.cached = [reading("100.0", last_seen=ago(minutes=5))]
    await setup(hass, entry)
    await until_state(hass, "100.0")
    board_reading(hass, "101.0")
    await until_state(hass, "101.0")

    assert await hass.config_entries.async_reload(entry.entry_id)
    await until(hass, lambda: entry.runtime_data.connected)
    assert hass.states.get(ENTITY).state == "101.0"
    assert hass.bus.async_listeners()[EVENT_METER_READING] == 1


async def test_other_unit(
    hass: HomeAssistant,
    addon: FakeAddon,
    entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    addon.cached = [reading("100.0", last_seen=ago(minutes=5))]
    await setup(hass, entry)
    await until_state(hass, "100.0")
    for value in ("0.4", "0.5"):
        board_reading(hass, value, unit_of_measurement="m³")
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "100.0"
    assert caplog.text.count("its unit is not the one") == 1

    # Such a board does not keep the sensor available either
    await addon.send(reading("100.1", last_seen=ago(minutes=1)))
    await until_state(hass, "100.1")
    await addon.stop()
    await until_state(hass, STATE_UNAVAILABLE)


async def test_other_unit_without_the_addon(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    boards_only(hass, entry)
    await setup(hass, entry)
    board_reading(hass, "100.0")
    await until_state(hass, "100.0")
    # The board has a new configuration
    board_reading(hass, "13.4", unit_of_measurement="CCF")
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).attributes["unit_of_measurement"] == "CCF"
