"""The Lupus Electronics XT integration."""

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from lupus import LupusAuthenticationError, LupusClient, LupusError

PLATFORMS: list[str] = []


@dataclass
class LupusData:
    """Runtime data of a config entry."""

    client: LupusClient


type LupusConfigEntry = ConfigEntry[LupusData]


async def async_setup_entry(hass: HomeAssistant, entry: LupusConfigEntry) -> bool:
    """Connect to the panel and keep the client for the platforms."""
    verify_ssl = entry.data[CONF_VERIFY_SSL]
    client = LupusClient(
        async_get_clientsession(hass, verify_ssl=verify_ssl),
        entry.data[CONF_HOST],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        https=entry.data[CONF_SSL],
        verify_ssl=verify_ssl,
    )
    try:
        await client.get_json("/action/panelCondGet")
    except LupusAuthenticationError as err:
        raise ConfigEntryAuthFailed("The panel rejected the credentials") from err
    except LupusError as err:
        raise ConfigEntryNotReady("The panel is not reachable") from err
    entry.runtime_data = LupusData(client=client)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LupusConfigEntry) -> bool:
    """Log out; the panel has a small session limit."""
    await entry.runtime_data.client.logout()
    return True
