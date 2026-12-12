"""Integración EMT Valencia: tiempos de llegada de autobuses en tiempo real."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import EmtValenciaApi
from .const import DOMAIN
from .coordinator import EmtStopCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]

type EmtConfigEntry = ConfigEntry[EmtStopCoordinator]


def get_api(hass: HomeAssistant) -> EmtValenciaApi:
    """API compartida entre todas las paradas (y la caché de paradas)."""
    data = hass.data.setdefault(DOMAIN, {})
    if "api" not in data:
        data["api"] = EmtValenciaApi(async_get_clientsession(hass))
    return data["api"]


async def async_setup_entry(hass: HomeAssistant, entry: EmtConfigEntry) -> bool:
    coordinator = EmtStopCoordinator(hass, entry, get_api(hass))
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: EmtConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: EmtConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
