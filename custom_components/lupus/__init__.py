"""The Lupus Electronics XT integration."""

from dataclasses import dataclass, field

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from lupus import LupusClient, LupusPanel
from lupus.models import DeviceType

from .code import CodeLock
from .const import CONF_CERTIFICATE, CONF_CODE, DOMAIN, MANUFACTURER
from .stale import may_remove
from .coordinator import LupusFastCoordinator, LupusSlowCoordinator
from .entity import PANEL_NAME, panel_identifier
from .services import async_setup_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.CLIMATE,
    Platform.COVER,
    Platform.EVENT,
    Platform.LIGHT,
    Platform.LOCK,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


@dataclass
class LupusData:
    """Runtime data of a config entry."""

    client: LupusClient
    panel: LupusPanel
    fast: LupusFastCoordinator
    slow: LupusSlowCoordinator
    code_lock: CodeLock = field(default_factory=CodeLock)
    unsupported_types: set[int] = field(default_factory=set)
    # Minutes per device, set by the auto-off number and used by the next switch-on.
    auto_off: dict[str, int] = field(default_factory=dict)


type LupusConfigEntry = ConfigEntry[LupusData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions once, so they exist before any entry is loaded."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LupusConfigEntry) -> bool:
    """Connect to the panel; the fast coordinator's first refresh gates setup."""
    verify_ssl = entry.data[CONF_VERIFY_SSL]
    client = LupusClient(
        async_get_clientsession(hass, verify_ssl=verify_ssl),
        entry.data[CONF_HOST],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        https=entry.data[CONF_SSL],
        verify_ssl=verify_ssl,
        pinned_certificate=None if verify_ssl else entry.data.get(CONF_CERTIFICATE),
    )
    panel = LupusPanel(client)
    fast = LupusFastCoordinator(hass, entry, panel)
    slow = LupusSlowCoordinator(hass, entry, panel)
    entry.runtime_data = LupusData(client=client, panel=panel, fast=fast, slow=slow)

    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={panel_identifier(entry.entry_id)},
        name=PANEL_NAME,
        manufacturer=MANUFACTURER,
    )
    try:
        await fast.async_config_entry_first_refresh()
    except BaseException:
        # HA retries setup; without this every attempt would leave a panel session open.
        await panel.async_shutdown()
        await client.logout()
        raise
    # The slow cycle reads many forms; it must not delay setup or fail it.
    entry.async_create_background_task(
        hass, slow.async_refresh(), "lupus slow first refresh"
    )
    # A pending write changes what entities show without a poll.
    entry.async_on_unload(
        panel.add_listener(lambda _event: fast.async_update_listeners())
    )
    # Coordinators only poll while listened to, and every slow-cycle entity can be
    # disabled (the log event is by default).
    entry.async_on_unload(slow.async_add_listener(lambda: None))
    # Forms and logs read by the slow cycle change entities of the fast one.
    entry.async_on_unload(slow.async_add_listener(fast.push))

    _update_code_issue(hass, entry)
    _update_unsupported_issues(hass, entry)
    entry.async_on_unload(
        fast.async_add_listener(lambda: _update_unsupported_issues(hass, entry))
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: LupusConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Let the user delete a device the panel no longer reports (never a live one)."""
    if entry.state is not ConfigEntryState.LOADED:
        return False
    return may_remove(entry.entry_id, entry.runtime_data.panel, device_entry.identifiers)


def _issue_id(entry: LupusConfigEntry) -> str:
    return f"no_alarm_code_{entry.entry_id}"


def _update_code_issue(hass: HomeAssistant, entry: LupusConfigEntry) -> None:
    """Warn while no HA-side code is set: the panel itself checks none (D-7)."""
    if entry.options.get(CONF_CODE):
        ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        _issue_id(entry),
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="no_alarm_code",
    )


def _unsupported_id(entry: LupusConfigEntry, raw_type: int) -> str:
    return f"unsupported_type_{entry.entry_id}_{raw_type}"


def _update_unsupported_issues(hass: HomeAssistant, entry: LupusConfigEntry) -> None:
    """One repair issue per device type this integration does not know (device-mapping §7)."""
    data = entry.runtime_data
    present = {
        device.type_raw
        for device in data.fast.data.devices.values()
        if device.type is DeviceType.UNKNOWN
    }
    for raw_type in present - data.unsupported_types:
        ir.async_create_issue(
            hass,
            DOMAIN,
            _unsupported_id(entry, raw_type),
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="unsupported_device_type",
            translation_placeholders={"type": str(raw_type)},
        )
    for raw_type in data.unsupported_types - present:
        ir.async_delete_issue(hass, DOMAIN, _unsupported_id(entry, raw_type))
    data.unsupported_types = present


async def async_remove_entry(hass: HomeAssistant, entry: LupusConfigEntry) -> None:
    """Remove what the entry created outside its own registries."""
    ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))
    hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)


async def async_migrate_entry(hass: HomeAssistant, entry: LupusConfigEntry) -> bool:
    """Migrate old entries; only version 1 exists so far."""
    return entry.version == 1


async def async_unload_entry(hass: HomeAssistant, entry: LupusConfigEntry) -> bool:
    """Stop the panel object, then log out; the panel has a small session limit."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))
        for raw_type in entry.runtime_data.unsupported_types:
            ir.async_delete_issue(hass, DOMAIN, _unsupported_id(entry, raw_type))
        await entry.runtime_data.panel.async_shutdown()
        await entry.runtime_data.client.logout()
    return unloaded
