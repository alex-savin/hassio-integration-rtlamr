"""Tests of the setup and of the options."""

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rtlamr_ws.const import CONF_WS_URL, DOMAIN

from .conftest import FakeAddon, reading, until_state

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
