"""Sensores de una parada de EMT Valencia.

Por cada parada (dispositivo) se crean:
  * "Próximo autobús": minutos hasta el próximo bus (de las líneas filtradas).
  * "Panel": texto tipo visor de parada, p. ej. "13: 2 min · 7: 9 min".
  * "Línea X": minutos hasta el próximo bus de esa línea (uno por línea).
    Si no se filtró ninguna línea, se crean según van apareciendo en la parada.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import EmtConfigEntry
from .api import Arrival
from .const import DOMAIN, MANUFACTURER
from .coordinator import EmtStopCoordinator

LINE_PREFIX = "line_"
MAX_STATE_LEN = 255


async def async_setup_entry(
    hass: HomeAssistant, entry: EmtConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    base = f"{coordinator.stop_id}"

    entities: list[SensorEntity] = [
        NextBusSensor(coordinator),
        BoardSensor(coordinator),
    ]

    known: set[str] = set()
    if coordinator.lines:
        known.update(coordinator.lines)
    else:
        # Recuperar las líneas ya descubiertas en arranques anteriores.
        registry = er.async_get(hass)
        for reg in er.async_entries_for_config_entry(registry, entry.entry_id):
            prefix = f"{base}_{LINE_PREFIX}"
            if reg.unique_id.startswith(prefix):
                known.add(reg.unique_id[len(prefix):])
        known.update(a.line.upper() for a in coordinator.arrivals_for())
    entities.extend(LineSensor(coordinator, line) for line in sorted(known))
    async_add_entities(entities)

    if coordinator.lines:
        return

    @callback
    def _discover_lines() -> None:
        new = {a.line.upper() for a in coordinator.arrivals_for()} - known
        if new:
            known.update(new)
            async_add_entities(LineSensor(coordinator, line) for line in sorted(new))

    entry.async_on_unload(coordinator.async_add_listener(_discover_lines))


def _arrival_list(arrivals: list[Arrival]) -> list[dict[str, Any]]:
    return [a.as_dict() for a in arrivals]


class EmtBaseSensor(CoordinatorEntity[EmtStopCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_attribution = "Datos proporcionados por EMT Valencia"

    def __init__(self, coordinator: EmtStopCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.stop_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(coordinator.stop_id))},
            name=coordinator.stop_name,
            manufacturer=MANUFACTURER,
            model=f"Parada {coordinator.stop_id}",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://geoportal.emtvalencia.es/visor?lang=es",
        )

    def _common_attrs(self) -> dict[str, Any]:
        entry = self.coordinator.config_entry
        attrs: dict[str, Any] = {
            "parada": self.coordinator.stop_id,
            "nombre_parada": self.coordinator.stop_name,
        }
        if entry and entry.data.get("latitude") is not None:
            attrs["latitud"] = entry.data["latitude"]
            attrs["longitud"] = entry.data["longitude"]
        if self.coordinator.lines:
            attrs["lineas_filtradas"] = self.coordinator.lines
        if self.coordinator.data and self.coordinator.data.message:
            attrs["mensaje"] = self.coordinator.data.message
        return attrs


class _MinutesSensor(EmtBaseSensor):
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:bus-clock"

    _line: str | None = None

    def _arrivals(self) -> list[Arrival]:
        return self.coordinator.arrivals_for(self._line)

    @property
    def native_value(self) -> int | None:
        for arrival in self._arrivals():
            if arrival.minutes is not None:
                return arrival.minutes
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        arrivals = self._arrivals()
        attrs = self._common_attrs()
        if arrivals:
            first = arrivals[0]
            attrs.update(
                linea=first.line,
                destino=first.destination,
                hora_llegada=first.arrival_time.isoformat() if first.arrival_time else None,
                texto=first.raw,
            )
        if len(arrivals) > 1:
            attrs["siguiente_minutos"] = arrivals[1].minutes
            attrs["siguiente_linea"] = arrivals[1].line
            attrs["siguiente_destino"] = arrivals[1].destination
        attrs["llegadas"] = _arrival_list(arrivals)
        return attrs


class NextBusSensor(_MinutesSensor):
    _attr_translation_key = "next_bus"

    def __init__(self, coordinator: EmtStopCoordinator) -> None:
        super().__init__(coordinator, "next")


class LineSensor(_MinutesSensor):
    _attr_translation_key = "line"
    _attr_icon = "mdi:bus"

    def __init__(self, coordinator: EmtStopCoordinator, line: str) -> None:
        super().__init__(coordinator, f"{LINE_PREFIX}{line}")
        self._line = line
        self._attr_translation_placeholders = {"line": line}


class BoardSensor(EmtBaseSensor):
    """Visor de parada en texto."""

    _attr_translation_key = "board"
    _attr_icon = "mdi:sign-direction"

    def __init__(self, coordinator: EmtStopCoordinator) -> None:
        super().__init__(coordinator, "board")

    @property
    def native_value(self) -> str:
        arrivals = self.coordinator.arrivals_for()
        if not arrivals:
            data = self.coordinator.data
            return (data.message if data and data.message else "Sin estimaciones")[:MAX_STATE_LEN]
        per_line: dict[str, list[str]] = {}
        for a in arrivals:
            per_line.setdefault(a.line, []).append(
                f"{a.minutes} min" if a.minutes is not None else a.raw
            )
        text = " · ".join(f"{line}: {', '.join(times[:2])}" for line, times in per_line.items())
        return text[:MAX_STATE_LEN]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs = self._common_attrs()
        attrs["llegadas"] = _arrival_list(self.coordinator.arrivals_for())
        return attrs
