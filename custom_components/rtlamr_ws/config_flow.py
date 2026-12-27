"""
Config flow for RTLAMR WebSocket integration with connectivity validation.
"""

from __future__ import annotations

from typing import Any

# Home Assistant 2026.10 serves its replacement, probatio, under this name; only the
# type checker sees two different libraries, hence the ignores below.
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback

from .const import (
    CONF_WS_URL,
    DEFAULT_TITLE,
    DEFAULT_WS_URL,
    DOMAIN,
)
from .health import async_check_health


def _schema(url: str) -> vol.Schema:
    """Return the form. The URL may stay empty if there are only ESPHome boards."""
    return vol.Schema(
        {vol.Optional(CONF_WS_URL, description={"suggested_value": url}): str}
    )


async def _async_validate(
    hass: HomeAssistant, user_input: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    """Return the data to store and the errors."""
    url = user_input.get(CONF_WS_URL, "").strip()
    errors = {}
    if url and not await async_check_health(hass, url):
        errors["base"] = "cannot_connect"
    return {CONF_WS_URL: url}, errors


class RtlamrConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for the integration."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            data, errors = await _async_validate(self.hass, user_input)
            if not errors:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=DEFAULT_TITLE, data=data)

        data_schema = _schema((user_input or {}).get(CONF_WS_URL, DEFAULT_WS_URL))

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,  # type: ignore[arg-type]
            errors=errors,
            description_placeholders={
                "default_url": DEFAULT_WS_URL,
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> RtlamrOptionsFlow:
        """Return the options flow."""
        return RtlamrOptionsFlow()


class RtlamrOptionsFlow(config_entries.OptionsFlow):
    """Handle options for an existing entry."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            data, errors = await _async_validate(self.hass, user_input)
            if not errors:
                return self.async_create_entry(title="", data=data)

        # What was entered, else the current config: the options first, then the data
        current = user_input or self.config_entry.options or self.config_entry.data
        data_schema = _schema(current.get(CONF_WS_URL, ""))

        return self.async_show_form(
            step_id="init",
            data_schema=data_schema,  # type: ignore[arg-type]
            errors=errors,
        )
