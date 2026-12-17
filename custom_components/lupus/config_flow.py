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
    OptionsFlowWithReload,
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
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from lupus import (
    LupusAuthenticationError,
    LupusClient,
    LupusConnectionError,
    LupusPanel,
    LupusResponseError,
    async_fetch_certificate,
    certificate_sha256,
)

from .code import hash_code
from .const import (
    CONF_CERTIFICATE,
    CONF_CODE,
    CONF_DEVICE_IDS,
    CONF_HOME1,
    CONF_HOME2,
    CONF_HOME3,
    CONF_MODEL,
    DEFAULT_HOME_STATES,
    DOMAIN,
    HIDDEN,
    HOME_STATES,
    PANEL_MODELS,
)

_LOGGER = logging.getLogger(__name__)
_CODE = re.compile(r"[0-9]{4,8}", re.ASCII)

CONF_REMOVE_CODE = "remove_code"
_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
_MODEL = SelectSelector(
    SelectSelectorConfig(
        options=list(PANEL_MODELS),
        mode=SelectSelectorMode.DROPDOWN,
        translation_key="model",
    )
)
_HOST_PART = re.compile(r"[a-z0-9.\-_\[\]:]+")
_SCHEME = re.compile(r"^https?://")

STEP_USER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): str,
        probatio.Required(CONF_USERNAME): str,
        probatio.Required(CONF_PASSWORD): _PASSWORD,
        probatio.Required(CONF_SSL, default=True): bool,
        probatio.Required(CONF_VERIFY_SSL, default=False): bool,
        probatio.Required(CONF_MODEL, default="XT2"): _MODEL,
    }
)
# Reconfigure never sends the stored password back; an empty one keeps it.
STEP_RECONFIGURE_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): str,
        probatio.Required(CONF_USERNAME): str,
        probatio.Optional(CONF_PASSWORD): _PASSWORD,
        probatio.Required(CONF_SSL, default=True): bool,
        probatio.Required(CONF_VERIFY_SSL, default=False): bool,
        probatio.Required(CONF_MODEL, default="XT2"): _MODEL,
    }
)
STEP_REAUTH_SCHEMA = probatio.Schema({probatio.Required(CONF_PASSWORD): _PASSWORD})


def _normalise(host: str, ssl: bool = False) -> str | None:
    """Canonical ``host[:port]`` or ``None`` when ``host`` is not a plain host.

    The scheme comes from the ``ssl`` field, so it is dropped here; the default port of
    the chosen scheme is dropped too, so two spellings of one panel compare equal.
    """
    text = _SCHEME.sub("", host.strip().lower()).rstrip("/")
    if not text or not _HOST_PART.fullmatch(text):
        return None
    name, sep, port = text.rpartition(":")
    if sep and "]" not in port and port.isdigit():
        if port == "443" or (port == "80" and not ssl):
            return name or None
        return text
    return text


def _loose(host: str) -> str:
    """Host without a default port, whatever the scheme: duplicates ignore the scheme."""
    return _normalise(host, ssl=False) or host.strip().lower()


async def _fingerprint(
    hass: Any,
    data: Mapping[str, Any],
    *,
    repin: bool = True,
    certificate: str | None = None,
) -> tuple[str | None, list[str], str | None]:
    """Connect with ``data``; return (error key, sorted device ids, pinned certificate).

    Without certificate verification the panel's own certificate is pinned (trust on
    first use) so that later connections accept only it. ``repin`` False keeps the
    stored one (reauth must not silently trust a new certificate). A ``certificate``
    the user already confirmed is used as is.
    """
    verify_ssl = data[CONF_VERIFY_SSL]
    if data[CONF_SSL] and not verify_ssl and certificate is None:
        certificate = data.get(CONF_CERTIFICATE)
        if repin or not certificate:
            try:
                certificate = await async_fetch_certificate(data[CONF_HOST])
            except LupusConnectionError:
                return "cannot_connect", [], None
    client = LupusClient(
        async_get_clientsession(hass, verify_ssl=verify_ssl),
        data[CONF_HOST],
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
        https=data[CONF_SSL],
        verify_ssl=verify_ssl,
        pinned_certificate=certificate,
    )
    panel = LupusPanel(client)
    try:
        await panel.async_update_fast()
    except LupusAuthenticationError:
        return "invalid_auth", [], None
    except LupusConnectionError:
        return "cannot_connect", [], None
    except LupusResponseError:
        return "unknown", [], None
    except Exception:
        _LOGGER.exception("Unexpected error while testing the connection")
        return "unknown", [], None
    finally:
        await panel.async_shutdown()
        await client.logout()
    return None, sorted(panel.devices), certificate


def _same_panel(stored: list[str], found: list[str]) -> bool:
    """D-19: the panel has no unique id, so one shared device id is the fingerprint.

    An empty stored set (a panel without devices at setup) cannot be checked and passes;
    the coordinator fills the set once devices appear (D-27).
    """
    return not stored or bool(set(stored) & set(found))


class LupusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the user, reauth and reconfigure steps."""

    VERSION = 1
    MINOR_VERSION = 1
    _changed: tuple[dict[str, Any], str]

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> "LupusOptionsFlow":
        """Create the options flow."""
        return LupusOptionsFlow()

    def _is_duplicate(
        self, host: str, device_ids: list[str], ignore: str | None = None
    ) -> bool:
        """Another entry has this host, or shares a device with the probed panel."""
        for entry in self._async_current_entries():
            if entry.entry_id == ignore:
                continue
            if _loose(entry.data[CONF_HOST]) == _loose(host):
                return True
            if set(entry.data.get(CONF_DEVICE_IDS, [])) & set(device_ids):
                return True
        return False

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the connection data and test it before creating the entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = _normalise(user_input[CONF_HOST], user_input[CONF_SSL])
            if host is None:
                errors[CONF_HOST] = "invalid_host"
            else:
                self._async_abort_entries_match({CONF_HOST: host})
                data = {**user_input, CONF_HOST: host}
                error, device_ids, certificate = await _fingerprint(self.hass, data)
                if error is not None:
                    errors["base"] = error
                elif self._is_duplicate(host, device_ids):
                    return self.async_abort(reason="already_configured")
                else:
                    pin = {CONF_CERTIFICATE: certificate} if certificate else {}
                    return self.async_create_entry(
                        title="Lupus Electronics",
                        data={**data, **pin, CONF_DEVICE_IDS: device_ids},
                    )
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
            error, device_ids, certificate = await _fingerprint(
                self.hass, data, repin=False
            )
            if error is not None:
                errors["base"] = error
            elif not _same_panel(entry.data.get(CONF_DEVICE_IDS, []), device_ids):
                return self.async_abort(reason="wrong_panel")
            else:
                updates = {CONF_PASSWORD: user_input[CONF_PASSWORD]}
                # Only an entry without a pin gets one; an existing pin never changes here.
                if certificate and CONF_CERTIFICATE not in entry.data:
                    updates[CONF_CERTIFICATE] = certificate
                return self.async_update_reload_and_abort(entry, data_updates=updates)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_REAUTH_SCHEMA,
            errors=errors,
        )

    async def _finish_reconfigure(
        self,
        entry: ConfigEntry,
        updates: dict[str, Any],
        certificate: str | None,
        errors: dict[str, str],
    ) -> ConfigFlowResult | None:
        """Probe the panel with ``updates``; return the result, or None with ``errors``."""
        error, device_ids, pinned = await _fingerprint(
            self.hass, {**entry.data, **updates}, certificate=certificate
        )
        if error is not None:
            errors["base"] = error
            return None
        if not _same_panel(entry.data.get(CONF_DEVICE_IDS, []), device_ids):
            return self.async_abort(reason="wrong_panel")
        # Reconfigure is the explicit act of trusting the panel's certificate.
        return self.async_update_reload_and_abort(
            entry, data_updates={**updates, CONF_CERTIFICATE: pinned}
        )

    async def async_step_confirm_certificate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show both fingerprints when the panel presents another certificate."""
        entry = self._get_reconfigure_entry()
        updates, seen = self._changed
        errors: dict[str, str] = {}
        if user_input is not None:
            result = await self._finish_reconfigure(entry, updates, seen, errors)
            if result is not None:
                return result
        return self.async_show_form(
            step_id="confirm_certificate",
            errors=errors,
            description_placeholders={
                "old": certificate_sha256(entry.data[CONF_CERTIFICATE]),
                "new": certificate_sha256(seen),
            },
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change host, scheme or credentials of an existing entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = _normalise(user_input[CONF_HOST], user_input[CONF_SSL])
            if host is None:
                errors[CONF_HOST] = "invalid_host"
            elif self._is_duplicate(host, [], ignore=entry.entry_id):
                return self.async_abort(reason="already_configured")
            else:
                updates = {**user_input, CONF_HOST: host}
                if not updates.get(CONF_PASSWORD):
                    updates[CONF_PASSWORD] = entry.data[CONF_PASSWORD]
                stored = entry.data.get(CONF_CERTIFICATE)
                if updates[CONF_SSL] and not updates[CONF_VERIFY_SSL] and stored:
                    # Nothing is sent to a panel that now shows another certificate
                    # until the owner has compared the fingerprints.
                    try:
                        seen = await async_fetch_certificate(updates[CONF_HOST])
                    except LupusConnectionError:
                        errors["base"] = "cannot_connect"
                    else:
                        if seen != stored:
                            self._changed = (updates, seen)
                            return await self.async_step_confirm_certificate()
                if "base" not in errors:
                    result = await self._finish_reconfigure(entry, updates, None, errors)
                    if result is not None:
                        return result
        suggested = {
            key: value
            for key, value in (user_input or entry.data).items()
            if key != CONF_PASSWORD
        }
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                STEP_RECONFIGURE_SCHEMA, suggested
            ),
            errors=errors,
        )


class LupusOptionsFlow(OptionsFlowWithReload):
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
                    options[CONF_CODE] = await self.hass.async_add_executor_job(
                        hash_code, code
                    )
                elif not user_input.get(CONF_REMOVE_CODE):
                    # An empty field must not silently remove the stored code.
                    stored = self.config_entry.options.get(CONF_CODE)
                    if stored:
                        options[CONF_CODE] = stored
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
            | {
                probatio.Optional(CONF_CODE): _PASSWORD,
                probatio.Optional(CONF_REMOVE_CODE, default=False): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
