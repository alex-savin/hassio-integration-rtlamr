"""Tests of the setup and of the options."""

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rtlamr_ws.const import CONF_WS_URL, DOMAIN

from .conftest import (
    ENTITY,
    FakeAddon,
    board_reading,
    reading,
    until,
    until_state,
)

NOTHING_THERE = {CONF_WS_URL: "ws://127.0.0.1:1/ws"}


async def test_setup(hass: HomeAssistant, addon: FakeAddon) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=NOTHING_THERE
    )
    assert result["errors"] == {"base": "cannot_connect"}

    data = {CONF_WS_URL: addon.url}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == data
    await hass.config_entries.async_unload(result["result"].entry_id)


async def test_only_one_entry(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data={CONF_WS_URL: addon.url}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_options_change_the_url(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    hass.config_entries.async_update_entry(entry, data=NOTHING_THERE)
    addon.cached = [reading("5.0")]
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert not addon.sockets

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_WS_URL: addon.url}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await until_state(hass, "5.0")


async def test_setup_without_the_addon(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    # The frontend leaves an empty field out
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_WS_URL: ""}

    board_reading(hass, "5.0")
    await until_state(hass, "5.0")
    await hass.config_entries.async_unload(result["result"].entry_id)


async def test_options_remove_the_addon(
    hass: HomeAssistant, addon: FakeAddon, entry: MockConfigEntry
) -> None:
    addon.cached = [reading("5.0")]
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until_state(hass, "5.0")

    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(result["flow_id"], {})
    await until(hass, lambda: all(ws.closed for ws in addon.sockets))
    await hass.async_block_till_done()
    assert not entry.runtime_data.has_addon
    assert hass.states.get(ENTITY).state == STATE_UNAVAILABLE

    # The sensor goes on with the board
    board_reading(hass, "6.0")
    await until_state(hass, "6.0")
