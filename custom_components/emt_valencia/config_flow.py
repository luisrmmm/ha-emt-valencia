"""Config flow: buscador de paradas + selección opcional de líneas."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from . import get_api
from .api import EmtError, Stop
from .const import (
    CONF_LINES,
    CONF_SCAN_INTERVAL,
    CONF_SEARCH,
    CONF_STOP_ID,
    CONF_STOP_NAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MAX_SEARCH_RESULTS,
    MIN_SCAN_INTERVAL,
)
from .coordinator import entry_lines

_LOGGER = logging.getLogger(__name__)


def _lines_selector(options: list[str]) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=options,
            multiple=True,
            custom_value=True,  # permite escribir líneas que ahora no tienen estimación
            mode=SelectSelectorMode.DROPDOWN,
            sort=True,
        )
    )


async def _current_lines(hass, stop_id: int) -> list[str]:
    """Líneas que tienen estimación ahora mismo en la parada (para sugerirlas)."""
    try:
        estimate = await get_api(hass).async_get_estimate(stop_id)
    except EmtError:
        return []
    return sorted({a.line for a in estimate.arrivals}, key=lambda x: (len(x), x))


class EmtValenciaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Alta de una parada como dispositivo."""

    VERSION = 1

    def __init__(self) -> None:
        self._results: list[Stop] = []
        self._stop: Stop | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Paso 1: buscar parada por número o nombre."""
        errors: dict[str, str] = {}
        if user_input is not None:
            query = user_input[CONF_SEARCH].strip()
            try:
                self._results = await get_api(self.hass).async_search_stops(
                    query, MAX_SEARCH_RESULTS
                )
            except EmtError as err:
                _LOGGER.warning("Error buscando paradas: %s", err)
                errors["base"] = "cannot_connect"
            else:
                if not self._results:
                    errors["base"] = "no_results"
                elif query.isdigit() and self._results[0].id == int(query):
                    self._stop = self._results[0]
                    return await self.async_step_lines()
                elif len(self._results) == 1:
                    self._stop = self._results[0]
                    return await self.async_step_lines()
                else:
                    return await self.async_step_pick()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_SEARCH): TextSelector()}),
            errors=errors,
        )

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Paso 2: elegir una de las paradas encontradas."""
        if user_input is not None:
            stop_id = int(user_input[CONF_STOP_ID])
            self._stop = next(s for s in self._results if s.id == stop_id)
            return await self.async_step_lines()

        options = [SelectOptionDict(value=str(s.id), label=s.label) for s in self._results]
        return self.async_show_form(
            step_id="pick",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_STOP_ID): SelectSelector(
                        SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
                    )
                }
            ),
            description_placeholders={"count": str(len(self._results))},
        )

    async def async_step_lines(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Paso 3: (opcional) limitar a una o varias líneas."""
        assert self._stop is not None
        stop = self._stop
        await self.async_set_unique_id(str(stop.id))
        self._abort_if_unique_id_configured()

        if user_input is not None:
            lines = [str(x).strip().upper() for x in user_input.get(CONF_LINES, []) if str(x).strip()]
            return self.async_create_entry(
                title=f"{stop.id} · {stop.name}",
                data={
                    CONF_STOP_ID: stop.id,
                    CONF_STOP_NAME: stop.name,
                    "latitude": stop.latitude,
                    "longitude": stop.longitude,
                },
                options={CONF_LINES: lines, CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL},
            )

        current = await _current_lines(self.hass, stop.id)
        return self.async_show_form(
            step_id="lines",
            data_schema=vol.Schema(
                {vol.Optional(CONF_LINES, default=[]): _lines_selector(current)}
            ),
            description_placeholders={
                "stop": stop.label,
                "current": ", ".join(current) if current else "—",
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return EmtValenciaOptionsFlow()


class EmtValenciaOptionsFlow(OptionsFlow):
    """Cambiar líneas y frecuencia de actualización."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.config_entry
        if user_input is not None:
            lines = [str(x).strip().upper() for x in user_input.get(CONF_LINES, []) if str(x).strip()]
            return self.async_create_entry(
                data={
                    CONF_LINES: lines,
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                }
            )

        selected = entry_lines(entry)
        current = await _current_lines(self.hass, int(entry.data[CONF_STOP_ID]))
        options = sorted(set(current) | set(selected), key=lambda x: (len(x), x))
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_LINES, default=selected): _lines_selector(options),
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL,
                            max=MAX_SCAN_INTERVAL,
                            step=10,
                            unit_of_measurement="s",
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                }
            ),
        )
