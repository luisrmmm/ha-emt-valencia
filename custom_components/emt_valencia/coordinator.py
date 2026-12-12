"""Coordinador de actualización de una parada."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import Arrival, EmtError, EmtValenciaApi, StopEstimate
from .const import (
    CONF_LINES,
    CONF_SCAN_INTERVAL,
    CONF_STOP_ID,
    CONF_STOP_NAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def entry_lines(entry: ConfigEntry) -> list[str]:
    """Líneas filtradas (vacío = todas). Las opciones mandan sobre los datos."""
    lines = entry.options.get(CONF_LINES, entry.data.get(CONF_LINES, []))
    return [str(line).strip().upper() for line in lines if str(line).strip()]


class EmtStopCoordinator(DataUpdateCoordinator[StopEstimate]):
    """Consulta periódicamente los tiempos de una parada."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: EmtValenciaApi) -> None:
        self.api = api
        self.stop_id: int = int(entry.data[CONF_STOP_ID])
        self.stop_name: str = entry.data.get(CONF_STOP_NAME, f"Parada {self.stop_id}")
        self.lines: list[str] = entry_lines(entry)
        interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{self.stop_id}",
            update_interval=timedelta(seconds=int(interval)),
        )

    async def _async_update_data(self) -> StopEstimate:
        try:
            estimate = await self.api.async_get_estimate(self.stop_id, now=dt_util.now())
        except EmtError as err:
            raise UpdateFailed(str(err)) from err
        if self.lines:
            estimate.arrivals = [a for a in estimate.arrivals if a.line.upper() in self.lines]
        return estimate

    def arrivals_for(self, line: str | None = None) -> list[Arrival]:
        if self.data is None:
            return []
        if line is None:
            return list(self.data.arrivals)
        return [a for a in self.data.arrivals if a.line.upper() == line.upper()]
