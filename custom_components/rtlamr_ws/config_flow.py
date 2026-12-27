"""
Config flow for RTLAMR WebSocket integration with connectivity validation.
"""

from __future__ import annotations

from typing import Any

# Home Assistant 2026.10 serves its replacement, probatio, under this name; only the
# type checker sees two different libraries, hence the ignores below.
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback

from .const import (
    CONF_WS_URL,
    DEFAULT_TITLE,
    DEFAULT_WS_URL,
    DOMAIN,
)
from .health import async_check_health


class RtlamrConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for the integration."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            ws_url = user_input[CONF_WS_URL]

            # Validate connectivity
            if not await async_check_health(self.hass, ws_url):
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=DEFAULT_TITLE, data=user_input)

        data_schema = vol.Schema(
            {
                vol.Required(CONF_WS_URL, default=DEFAULT_WS_URL): str,
            }
        )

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
            ws_url = user_input[CONF_WS_URL]

            # Validate connectivity
            if not await async_check_health(self.hass, ws_url):
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(title="", data=user_input)

        # Get current config from options first, fall back to data
        current_config = self.config_entry.options or self.config_entry.data
        data_schema = vol.Schema(
            {
                vol.Required(
                    CONF_WS_URL, default=current_config.get(CONF_WS_URL, DEFAULT_WS_URL)
                ): str,
            }
        )

        return self.async_show_form(
            step_id="init",
            data_schema=data_schema,  # type: ignore[arg-type]
            errors=errors,
        )
