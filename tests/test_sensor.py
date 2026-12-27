"""Tests of the listener and of the sensors."""

import logging
from datetime import timedelta
from typing import Any

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    mock_restore_cache,
    mock_restore_cache_with_extra_data,
)

from custom_components.rtlamr_ws import async_remove_config_entry_device
from custom_components.rtlamr_ws.const import DOMAIN

from .conftest import ENTITY, FakeAddon, reading, until, until_state


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def register(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Register the meter, as an earlier run did."""
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{DOMAIN}_1",
        config_entry=entry,
        original_name="Water Meter (1)",
        suggested_object_id="water_meter_1",
    )


async def test_reading(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    addon.cached = [reading("99018.7", icon="mdi:cup-water", last_seen="2026-01-01")]
    await setup(hass, entry)
    await until_state(hass, "99018.7")

    attributes = hass.states.get(ENTITY).attributes
    assert attributes["friendly_name"] == "Water Meter (1)"
    assert attributes["unit_of_measurement"] == "gal"
    assert attributes["device_class"] == "water"
    assert attributes["state_class"] == "total_increasing"
    assert attributes["icon"] == "mdi:cup-water"
    assert attributes["last_seen"] == "2026-01-01"

    await addon.send(reading(99019, meter="1"))
    await until_state(hass, "99019.0")


@pytest.mark.parametrize("bad", ["<nil>", "", "nan", None, [1]])
async def test_bad_reading_is_ignored(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry, bad: Any
) -> None:
    addon.cached = [reading("100.0")]
    await setup(hass, entry)
    await until_state(hass, "100.0")

    changes = async_capture_events(hass, "state_changed")
    await addon.send(reading(bad))
    await addon.send(reading("101.0"))
    await until_state(hass, "101.0")
    assert [event.data["new_state"].state for event in changes] == ["101.0"]


async def test_unavailable_without_the_addon(
    hass: HomeAssistant,
    addon: FakeAddon,
    entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    addon.cached = [reading("100.0")]
    await setup(hass, entry)
    await until_state(hass, "100.0")

    def warnings() -> list[str]:
        return [
            record.message
            for record in caplog.records
            if record.levelno >= logging.WARNING and DOMAIN in record.name
        ]

    await addon.stop()
    await until_state(hass, STATE_UNAVAILABLE)
    await until(hass, lambda: bool(warnings()))

    # The add-on has nothing cached after its restart, but the reading still holds
    addon.cached = []
    await addon.start()
    await until_state(hass, "100.0")
    assert len(warnings()) == 1


async def test_expire_after(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    now = dt_util.utcnow()
    old = (now - timedelta(hours=2)).isoformat()
    addon.cached = [
        reading("100.0", expire_after=3600, last_seen=now.isoformat()),
        reading("7.0", meter="2", expire_after=3600, last_seen=old),
    ]
    await setup(hass, entry)
    await until_state(hass, "100.0")
    await until_state(hass, STATE_UNAVAILABLE, "sensor.water_meter_2")

    async_fire_time_changed(hass, now + timedelta(seconds=3500))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "100.0"
    async_fire_time_changed(hass, now + timedelta(seconds=3700))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == STATE_UNAVAILABLE

    await addon.send(reading("100.0", expire_after=3600))
    await until_state(hass, "100.0")


@pytest.mark.parametrize(("force_update", "changes"), [(True, 2), (False, 1)])
async def test_force_update(
    hass: HomeAssistant,
    addon: FakeAddon,
    entry: MockConfigEntry,
    force_update: bool,
    changes: int,
) -> None:
    addon.cached = [reading("100.0", force_update=force_update)]
    await setup(hass, entry)
    await until_state(hass, "100.0")

    events = async_capture_events(hass, "state_changed")
    await addon.send(reading("100.0", force_update=force_update))
    await addon.send(reading("101.0", force_update=force_update))
    await until_state(hass, "101.0")
    assert len(events) == changes


async def test_restart_restores_the_reading(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    register(hass, entry)
    stored = {"message": reading("100.5") | {"reading": 100.5}}
    # Unavailable when Home Assistant stopped, so only the extra data has it
    mock_restore_cache_with_extra_data(
        hass, [(State(ENTITY, STATE_UNAVAILABLE), stored)]
    )
    await setup(hass, entry)
    await until_state(hass, "100.5")
    assert hass.states.get(ENTITY).attributes["device_class"] == "water"

    await addon.send(reading("101.0"))
    await until_state(hass, "101.0")


async def test_restart_after_an_update_from_1_0(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    register(hass, entry)
    attributes = reading("", friendly_name="Water Meter (1)")["attributes"]
    mock_restore_cache(hass, [State(ENTITY, "100.5", attributes)])
    await setup(hass, entry)
    await until_state(hass, "100.5")

    restored = hass.states.get(ENTITY).attributes
    assert restored["unit_of_measurement"] == "gal"
    assert restored["friendly_name"] == "Water Meter (1)"


async def test_restart_without_a_known_reading(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    register(hass, entry)
    await setup(hass, entry)
    await until(hass, lambda: bool(addon.sockets))
    assert hass.states.get(ENTITY).state == STATE_UNAVAILABLE

    await addon.send(reading("1.0"))
    await until_state(hass, "1.0")


async def test_reload_leaves_nothing_behind(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    addon.cached = [reading("100.0")]
    await setup(hass, entry)
    await until_state(hass, "100.0")

    before = hass.bus.async_listeners().get(EVENT_HOMEASSISTANT_STOP)
    for _ in range(3):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await until_state(hass, "100.0")
    assert hass.bus.async_listeners().get(EVENT_HOMEASSISTANT_STOP) == before
    await until(hass, lambda: sum(not ws.closed for ws in addon.sockets) == 1)


async def test_only_a_silent_meter_can_be_deleted(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    addon.cached = [reading("100.0")]
    await setup(hass, entry)
    await until_state(hass, "100.0")

    devices = dr.async_get(hass)
    active = devices.async_get(er.async_get(hass).async_get(ENTITY).device_id)
    silent = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "2")}
    )
    assert not await async_remove_config_entry_device(hass, entry, active)
    assert await async_remove_config_entry_device(hass, entry, silent)
