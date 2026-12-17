"""Config, reauth, reconfigure and options flows."""

import logging
import re
from collections.abc import Mapping
from typing import Any

import probatio
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from lupus import (
    LupusAuthenticationError,
    LupusClient,
    LupusConnectionError,
    LupusPanel,
    LupusResponseError,
)

from .code import hash_code
from .const import (
    CONF_CODE,
    CONF_DEVICE_IDS,
    CONF_HOME1,
    CONF_HOME2,
    CONF_HOME3,
    DEFAULT_HOME_STATES,
    DOMAIN,
    HIDDEN,
    HOME_STATES,
)

_LOGGER = logging.getLogger(__name__)
_CODE = re.compile(r"[0-9]{4,8}", re.ASCII)

STEP_USER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): str,
        probatio.Required(CONF_USERNAME): str,
        probatio.Required(CONF_PASSWORD): str,
        probatio.Required(CONF_SSL, default=False): bool,
        probatio.Required(CONF_VERIFY_SSL, default=False): bool,
    }
)
STEP_REAUTH_SCHEMA = probatio.Schema({probatio.Required(CONF_PASSWORD): str})


def _normalise(host: str) -> str:
    return host.strip().lower()


async def _fingerprint(
    hass: Any, data: Mapping[str, Any]
) -> tuple[str | None, list[str]]:
    """Connect with ``data``; return (error key, sorted device ids)."""
    verify_ssl = data[CONF_VERIFY_SSL]
    client = LupusClient(
        async_get_clientsession(hass, verify_ssl=verify_ssl),
        _normalise(data[CONF_HOST]),
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
        https=data[CONF_SSL],
        verify_ssl=verify_ssl,
    )
    panel = LupusPanel(client)
    try:
        await panel.async_update_fast()
    except LupusAuthenticationError:
        return "invalid_auth", []
    except LupusConnectionError:
        return "cannot_connect", []
    except LupusResponseError:
        return "unknown", []
    except Exception:
        _LOGGER.exception("Unexpected error while testing the connection")
        return "unknown", []
    finally:
        await panel.async_shutdown()
    return None, sorted(panel.devices)


def _same_panel(stored: list[str], found: list[str]) -> bool:
    """D-19: the panel has no unique id, so one shared device id is the fingerprint."""
    return not stored or bool(set(stored) & set(found))


class LupusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the user, reauth and reconfigure steps."""

    VERSION = 1
    MINOR_VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> "LupusOptionsFlow":
        """Create the options flow."""
        return LupusOptionsFlow()

    def _host_in_use(self, host: str, ignore: str | None = None) -> bool:
        wanted = _normalise(host)
        return any(
            entry.entry_id != ignore and _normalise(entry.data[CONF_HOST]) == wanted
            for entry in self._async_current_entries()
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the connection data and test it before creating the entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if self._host_in_use(user_input[CONF_HOST]):
                return self.async_abort(reason="already_configured")
            error, device_ids = await _fingerprint(self.hass, user_input)
            if error is None:
                return self.async_create_entry(
                    title="Lupus Electronics XT",
                    data={
                        **user_input,
                        CONF_HOST: _normalise(user_input[CONF_HOST]),
                        CONF_DEVICE_IDS: device_ids,
                    },
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_SCHEMA, user_input
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication after the panel rejected the credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new password."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, CONF_PASSWORD: user_input[CONF_PASSWORD]}
            error, device_ids = await _fingerprint(self.hass, data)
            if error is not None:
                errors["base"] = error
            elif not _same_panel(entry.data.get(CONF_DEVICE_IDS, []), device_ids):
                return self.async_abort(reason="wrong_panel")
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_REAUTH_SCHEMA,
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change host, scheme or credentials of an existing entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = _normalise(user_input[CONF_HOST])
            if self._host_in_use(host, ignore=entry.entry_id):
                return self.async_abort(reason="already_configured")
            error, device_ids = await _fingerprint(self.hass, user_input)
            if error is not None:
                errors["base"] = error
            elif not _same_panel(entry.data.get(CONF_DEVICE_IDS, []), device_ids):
                return self.async_abort(reason="wrong_panel")
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={**user_input, CONF_HOST: host}
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_SCHEMA, user_input or entry.data
            ),
            errors=errors,
        )


class LupusOptionsFlow(OptionsFlow):
    """Alarm mode mapping and the optional alarm code."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the options."""
        errors: dict[str, str] = {}
        if user_input is not None:
            modes = [user_input[k] for k in (CONF_HOME1, CONF_HOME2, CONF_HOME3)]
            shown = [m for m in modes if m != HIDDEN]
            code = user_input.get(CONF_CODE) or ""
            if len(shown) != len(set(shown)):
                errors["base"] = "duplicate_state"
            elif code and not _CODE.fullmatch(code):
                errors[CONF_CODE] = "invalid_code"
            else:
                options: dict[str, Any] = {
                    k: user_input[k] for k in (CONF_HOME1, CONF_HOME2, CONF_HOME3)
                }
                if code:
                    options[CONF_CODE] = hash_code(code)
                return self.async_create_entry(data=options)
        current = self.config_entry.options
        selector = SelectSelector(
            SelectSelectorConfig(
                options=[*HOME_STATES, HIDDEN],
                translation_key="home_state",
                mode=SelectSelectorMode.DROPDOWN,
            )
        )
        schema = probatio.Schema(
            {
                probatio.Required(
                    key, default=current.get(key, DEFAULT_HOME_STATES[key])
                ): selector
                for key in (CONF_HOME1, CONF_HOME2, CONF_HOME3)
            }
            | {probatio.Optional(CONF_CODE): str}
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
