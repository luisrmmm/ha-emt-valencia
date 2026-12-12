"""Cliente asíncrono para los servicios del geoportal de EMT Valencia.

No depende de Home Assistant, para poder probarlo de forma aislada.

Servicios usados (los mismos que usa https://geoportal.emtvalencia.es/visor):
  * sec=findParadas  -> listado completo de paradas (id, nombre, coordenadas)
  * sec=getSAE       -> estimaciones de llegada en tiempo real de una parada
"""

from __future__ import annotations

import asyncio
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import aiohttp

BASE_URL = "https://geoportal.emtvalencia.es/EMT/mapfunctions/MapUtilsPetitions.php"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (HomeAssistant; emt_valencia)",
    "Accept": "application/xml, text/xml, */*",
    "Referer": "https://geoportal.emtvalencia.es/visor?lang=es",
}
TIMEOUT = aiohttp.ClientTimeout(total=20)
STOPS_CACHE_TTL = 24 * 3600

_MIN_RE = re.compile(r"(\d+)\s*min", re.IGNORECASE)
_HOUR_RE = re.compile(r"(\d{1,2}):(\d{2})")


class EmtError(Exception):
    """Error genérico al hablar con EMT."""


class EmtConnectionError(EmtError):
    """No se pudo contactar con EMT."""


@dataclass(slots=True)
class Stop:
    """Parada de autobús."""

    id: int
    name: str
    latitude: float | None = None
    longitude: float | None = None

    @property
    def label(self) -> str:
        return f"{self.id} · {self.name}"


SOURCE_REALTIME = "tiempo_real"  # "N min." / "Próximo": estimación por GPS
SOURCE_SCHEDULED = "programado"  # "HH:MM:SS": hora teórica (bus aún sin salir)
SOURCE_NONE = "sin_estimacion"  # p. ej. "LÍNEA DESVIADA"


@dataclass(slots=True)
class Arrival:
    """Próxima llegada estimada de un autobús."""

    line: str
    destination: str
    minutes: int | None
    raw: str
    arrival_time: datetime | None = None
    source: str = SOURCE_REALTIME
    notice: str | None = None  # aviso de la EMT para esta línea, p. ej. "LÍNEA DESVIADA"

    @property
    def realtime(self) -> bool:
        return self.source == SOURCE_REALTIME

    @property
    def display(self) -> str:
        """Texto corto como en un panel: '5 min', 'Próximo', '20:59 (prog.)'."""
        if self.source == SOURCE_SCHEDULED and self.arrival_time:
            return f"{self.arrival_time:%H:%M} (prog.)"
        if self.source == SOURCE_REALTIME and self.minutes is not None:
            return "Próximo" if self.minutes == 0 else f"{self.minutes} min"
        return (self.notice or self.raw or "—").capitalize()

    def as_dict(self) -> dict:
        return {
            "linea": self.line,
            "destino": self.destination,
            "minutos": self.minutes,
            "tiempo_real": self.realtime,
            "tipo": self.source,
            "texto": self.display,
            "texto_emt": self.raw,
            "aviso": self.notice,
            "hora": self.arrival_time.isoformat() if self.arrival_time else None,
        }


@dataclass(slots=True)
class StopEstimate:
    """Resultado de consultar una parada."""

    stop_id: int
    arrivals: list[Arrival] = field(default_factory=list)
    message: str | None = None  # p. ej. "SIN ESTIMACIONES"


def normalize(text: str) -> str:
    """Minúsculas y sin acentos, para búsquedas tolerantes."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower().strip()


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def parse_stops(xml_text: str) -> list[Stop]:
    root = ET.fromstring(xml_text)
    stops: list[Stop] = []
    for info in root.iter("paradaInfo"):
        try:
            stop_id = int(_clean(info.findtext("id")))
        except ValueError:
            continue
        name = _clean(info.findtext("denominacion")) or _clean(
            info.findtext("denominacion_ca")
        )
        lat = lon = None
        point = info.find("mappoint")
        if point is not None:
            try:
                lon = float(point.get("x"))
                lat = float(point.get("y"))
            except (TypeError, ValueError):
                pass
        stops.append(Stop(stop_id, name or f"Parada {stop_id}", lat, lon))
    stops.sort(key=lambda s: s.id)
    return stops


def parse_estimate(
    xml_text: str, stop_id: int, now: datetime | None = None
) -> StopEstimate:
    """Convierte el XML de getSAE en un StopEstimate."""
    root = ET.fromstring(xml_text)
    now = now or datetime.now().astimezone()
    result = StopEstimate(stop_id=stop_id)

    for container_name in ("solo_parada", "parada_linea"):
        container = root.find(container_name)
        if container is None:
            continue
        for bus in container.findall("bus"):
            error = _clean(bus.findtext("error"))
            line = _clean(bus.findtext("linea"))
            if not line:
                # Error de toda la parada, p. ej. "SIN ESTIMACIONES"
                if error:
                    result.message = error
                continue
            destination = _clean(bus.findtext("destino"))
            if error:
                # Aviso de una línea concreta, p. ej. "LÍNEA DESVIADA"
                result.arrivals.append(
                    Arrival(line, destination, None, error, source=SOURCE_NONE, notice=error)
                )
                continue
            minutes_txt = _clean(bus.findtext("minutos"))
            hour_txt = _clean(bus.findtext("horaLlegada"))
            minutes, arrival_time, source = _parse_time(minutes_txt, hour_txt, now)
            result.arrivals.append(
                Arrival(
                    line=line,
                    destination=destination,
                    minutes=minutes,
                    raw=minutes_txt or hour_txt,
                    arrival_time=arrival_time,
                    source=source,
                )
            )

    result.arrivals.sort(key=lambda a: (a.minutes is None, a.minutes or 0))
    return result


def _parse_time(
    minutes_txt: str, hour_txt: str, now: datetime
) -> tuple[int | None, datetime | None, str]:
    """Devuelve (minutos, hora de llegada, tipo de estimación)."""
    if m := _MIN_RE.search(minutes_txt):
        minutes = int(m.group(1))
        at = (now + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
        return minutes, at, SOURCE_REALTIME
    low = normalize(minutes_txt)
    if low and any(k in low for k in ("prox", "llegando", "arribant", "imminent", "inminente")):
        return 0, now.replace(second=0, microsecond=0), SOURCE_REALTIME
    # Una hora de reloj (en <minutos> o <horaLlegada>) es el horario programado.
    for txt in (hour_txt, minutes_txt):
        if h := _HOUR_RE.search(txt):
            at = now.replace(hour=int(h.group(1)), minute=int(h.group(2)), second=0, microsecond=0)
            if at < now - timedelta(minutes=5):
                at += timedelta(days=1)
            return max(0, int((at - now).total_seconds() // 60)), at, SOURCE_SCHEDULED
    return None, None, SOURCE_NONE


class EmtValenciaApi:
    """Cliente para el geoportal de EMT Valencia."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session
        self._stops: list[Stop] | None = None
        self._stops_ts = 0.0
        self._lock = asyncio.Lock()

    async def _get(self, params: dict[str, str]) -> str:
        try:
            async with self._session.get(
                BASE_URL, params=params, headers=HEADERS, timeout=TIMEOUT
            ) as resp:
                resp.raise_for_status()
                return await resp.text(encoding="utf-8", errors="replace")
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise EmtConnectionError(f"Error conectando con EMT: {err}") from err

    async def async_get_stops(self, force: bool = False) -> list[Stop]:
        """Listado completo de paradas (cacheado 24 h)."""
        async with self._lock:
            if (
                not force
                and self._stops is not None
                and time.monotonic() - self._stops_ts < STOPS_CACHE_TTL
            ):
                return self._stops
            text = await self._get({"sec": "findParadas", "sCoordenadas": "4326"})
            try:
                stops = parse_stops(text)
            except ET.ParseError as err:
                raise EmtError(f"Respuesta de paradas no válida: {err}") from err
            if not stops:
                raise EmtError("EMT no ha devuelto ninguna parada")
            self._stops, self._stops_ts = stops, time.monotonic()
            return stops

    async def async_search_stops(self, query: str, limit: int = 50) -> list[Stop]:
        """Busca por número de parada o por texto del nombre (sin acentos)."""
        stops = await self.async_get_stops()
        query = query.strip()
        if not query:
            return []
        if query.isdigit():
            exact = [s for s in stops if s.id == int(query)]
            partial = [s for s in stops if query in str(s.id) and s.id != int(query)]
            return (exact + partial)[:limit]
        words = normalize(query).split()
        return [s for s in stops if all(w in normalize(s.name) for w in words)][:limit]

    async def async_get_estimate(
        self, stop_id: int, now: datetime | None = None
    ) -> StopEstimate:
        """Tiempos de llegada en tiempo real de una parada."""
        text = await self._get(
            {"sec": "getSAE", "parada": str(stop_id), "adaptados": "false", "idioma": "es"}
        )
        try:
            return parse_estimate(text, stop_id, now)
        except ET.ParseError as err:
            raise EmtError(f"Respuesta de estimación no válida: {err}") from err
