"""Actions of the integration: ``send_sms`` (admin only, rate limited)."""

import time
from collections import deque
from datetime import timedelta
from enum import StrEnum

import probatio
from homeassistant.components.switch import SwitchDeviceClass
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import (
    async_register_admin_service,
    async_register_platform_entity_service,
)
from lupus import LupusError, SmsProvider
from lupus.commands import validate_sms_number, validate_sms_text

from .const import AUTO_OFF_MAX_MINUTES, DOMAIN

# D-25: an SMS costs money and reaches people. One per 10 s and five per hour, per entry.
SMS_COOLDOWN = 10.0
SMS_HOURLY_CAP = 5
SMS_WINDOW = 3600.0


class LupusService(StrEnum):
    """Action names."""

    SEND_SMS = "send_sms"
    TURN_ON_FOR = "turn_on_for"


class LupusServiceArgument(StrEnum):
    """Action field names."""

    CONFIG_ENTRY_ID = "config_entry_id"
    NUMBER = "number"
    MESSAGE = "message"
    PROVIDER = "provider"
    DURATION = "duration"


SEND_SMS_SCHEMA = probatio.Schema(
    {
        probatio.Required(LupusServiceArgument.CONFIG_ENTRY_ID): str,
        probatio.Required(LupusServiceArgument.NUMBER): str,
        probatio.Required(LupusServiceArgument.MESSAGE): str,
        probatio.Optional(LupusServiceArgument.PROVIDER, default=SmsProvider.SIM): (
            probatio.In([provider.value for provider in SmsProvider])
        ),
    }
)

TURN_ON_FOR_SCHEMA = cv.make_entity_service_schema({
    probatio.Required(LupusServiceArgument.DURATION): probatio.All(
        cv.time_period,
        probatio.Range(min=timedelta(seconds=1), max=timedelta(minutes=AUTO_OFF_MAX_MINUTES)),
    )
})


def _refuse(key: str) -> ServiceValidationError:
    # Never put the number or the text into the error (D-25).
    return ServiceValidationError(translation_domain=DOMAIN, translation_key=key)


def _check_rate(hass: HomeAssistant, entry_id: str) -> None:
    sent: deque[float] = hass.data.setdefault(DOMAIN, {}).setdefault(entry_id, deque())
    now = time.monotonic()
    while sent and now - sent[0] >= SMS_WINDOW:
        sent.popleft()
    if (sent and now - sent[-1] < SMS_COOLDOWN) or len(sent) >= SMS_HOURLY_CAP:
        raise _refuse("sms_rate_limited")
    # A failed send counts too: the panel may have sent it before it answered.
    sent.append(now)


async def _async_send_sms(call: ServiceCall) -> ServiceResponse:
    hass = call.hass
    entry = hass.config_entries.async_get_entry(
        call.data[LupusServiceArgument.CONFIG_ENTRY_ID]
    )
    if entry is None or entry.domain != DOMAIN:
        raise _refuse("entry_not_found")
    if entry.state is not ConfigEntryState.LOADED:
        raise _refuse("entry_not_loaded")
    try:
        number = validate_sms_number(call.data[LupusServiceArgument.NUMBER])
    except (TypeError, ValueError):
        raise _refuse("invalid_number") from None
    try:
        text = validate_sms_text(call.data[LupusServiceArgument.MESSAGE])
    except (TypeError, ValueError):
        raise _refuse("invalid_message") from None
    provider = SmsProvider(call.data[LupusServiceArgument.PROVIDER])
    _check_rate(hass, entry.entry_id)
    try:
        await entry.runtime_data.panel.async_send_sms(provider, number, text)
    except LupusError:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="command_failed"
        ) from None
    return {"result": "sent", "provider": provider.value}


def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions; called from ``async_setup``."""
    async_register_admin_service(
        hass,
        DOMAIN,
        LupusService.SEND_SMS,
        _async_send_sms,
        SEND_SMS_SCHEMA,
        SupportsResponse.OPTIONAL,
    )
    async_register_platform_entity_service(
        hass,
        DOMAIN,
        LupusService.TURN_ON_FOR,
        entity_domain="switch",
        entity_device_classes=[SwitchDeviceClass.OUTLET],
        schema=TURN_ON_FOR_SCHEMA,
        func="async_turn_on_for",
    )
