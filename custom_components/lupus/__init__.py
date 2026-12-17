"""The Lupus Electronics XT integration."""

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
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
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from lupus import LupusClient, LupusPanel

from .services import async_setup_services
from .const import CONF_CODE, DOMAIN
from .entity import panel_device_info
from .coordinator import LupusFastCoordinator, LupusSlowCoordinator

PLATFORMS: list[Platform] = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BINARY_SENSOR,
    Platform.EVENT,
    Platform.SENSOR,
]


@dataclass
class LupusData:
    """Runtime data of a config entry."""

    client: LupusClient
    panel: LupusPanel
    fast: LupusFastCoordinator
    slow: LupusSlowCoordinator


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
    )
    panel = LupusPanel(client)
    fast = LupusFastCoordinator(hass, entry, panel)
    slow = LupusSlowCoordinator(hass, entry, panel)
    entry.runtime_data = LupusData(client=client, panel=panel, fast=fast, slow=slow)

    info = panel_device_info(entry.entry_id)
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers=info["identifiers"],
        name=info["name"],
        manufacturer=info["manufacturer"],
    )
    await fast.async_config_entry_first_refresh()
    # The slow cycle reads many forms; it must not delay setup or fail it.
    entry.async_create_background_task(
        hass, slow.async_refresh(), "lupus slow first refresh"
    )
    # A pending write changes what entities show without a poll.
    entry.async_on_unload(
        panel.add_listener(lambda _event: fast.async_update_listeners())
    )
    entry.async_on_unload(entry.add_update_listener(_async_reload))

    _update_code_issue(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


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


async def async_remove_entry(hass: HomeAssistant, entry: LupusConfigEntry) -> None:
    """Remove what the entry created outside its own registries."""
    ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))


async def _async_reload(hass: HomeAssistant, entry: LupusConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: LupusConfigEntry) -> bool:
    """Migrate old entries; only version 1 exists so far."""
    return entry.version == 1


async def async_unload_entry(hass: HomeAssistant, entry: LupusConfigEntry) -> bool:
    """Stop the panel object, then log out; the panel has a small session limit."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))
        await entry.runtime_data.panel.async_shutdown()
        await entry.runtime_data.client.logout()
    return unloaded
