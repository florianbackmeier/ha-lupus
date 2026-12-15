"""Config flow for the Lupus Electronics XT integration."""

import logging
from typing import Any

import probatio
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from lupus import (
    LupusAuthenticationError,
    LupusClient,
    LupusConnectionError,
    LupusResponseError,
)

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STEP_USER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): str,
        probatio.Required(CONF_USERNAME): str,
        probatio.Required(CONF_PASSWORD): str,
        probatio.Required(CONF_SSL, default=False): bool,
        probatio.Required(CONF_VERIFY_SSL, default=False): bool,
    }
)


class LupusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the user step."""

    VERSION = 1
    MINOR_VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the connection data and test it before creating the entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            verify_ssl = user_input[CONF_VERIFY_SSL]
            client = LupusClient(
                async_get_clientsession(self.hass, verify_ssl=verify_ssl),
                user_input[CONF_HOST],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
                https=user_input[CONF_SSL],
                verify_ssl=verify_ssl,
            )
            try:
                await client.get_json("/action/panelCondGet")
            except LupusAuthenticationError:
                errors["base"] = "invalid_auth"
            except LupusConnectionError:
                errors["base"] = "cannot_connect"
            except LupusResponseError:
                errors["base"] = "unknown"
            except Exception:
                _LOGGER.exception("Unexpected error while testing the connection")
                errors["base"] = "unknown"
            else:
                return self.async_create_entry(
                    title="Lupus Electronics XT", data=user_input
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_SCHEMA, user_input
            ),
            errors=errors,
        )
