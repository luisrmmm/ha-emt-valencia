"""Pruebas del parser: tiempo real vs. horario programado vs. avisos."""

from datetime import datetime, timedelta, timezone

from custom_components.emt_valencia.api import (
    SOURCE_NONE,
    SOURCE_REALTIME,
    SOURCE_SCHEDULED,
    parse_estimate,
)

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 12, 19, 34, 20, tzinfo=TZ)

# Formatos reales observados en geoportal.emtvalencia.es
XML = """<?xml version='1.0' encoding='UTF-8'?><estimacion parada="924"><solo_parada>
<bus><linea>23</linea><destino><![CDATA[Forn d'Alcedo]]></destino><minutos>20:59:57</minutos><horaLlegada/><error/></bus>
<bus><linea>9</linea><destino><![CDATA[Forn d'Alcedo]]></destino><minutos>Próximo</minutos><horaLlegada/><error/></bus>
<bus><linea>19</linea><destino><![CDATA[La Malva-rosa]]></destino><minutos>18 min.</minutos><horaLlegada/><error/></bus>
<bus><linea>31</linea><destino><![CDATA[Est.J.Sorolla]]></destino><error>LÍNEA DESVIADA</error></bus>
</solo_parada><parada_linea/></estimacion>"""


def test_sources_are_distinguished() -> None:
    est = parse_estimate(XML, 924, NOW)
    by_line = {a.line: a for a in est.arrivals}
    assert est.message is None

    assert by_line["9"].source == SOURCE_REALTIME and by_line["9"].minutes == 0
    assert by_line["9"].display == "Próximo"

    assert by_line["19"].source == SOURCE_REALTIME and by_line["19"].realtime
    assert by_line["19"].display == "18 min"

    sched = by_line["23"]
    assert sched.source == SOURCE_SCHEDULED and not sched.realtime
    assert sched.minutes == 84  # 19:34:20 -> 20:59
    assert sched.display == "20:59 (prog.)"
    assert sched.as_dict()["tiempo_real"] is False

    dev = by_line["31"]
    assert dev.source == SOURCE_NONE and dev.minutes is None
    assert dev.notice == "LÍNEA DESVIADA" and dev.display == "Línea desviada"

    # Orden: por minutos, sin tiempo al final
    assert [a.line for a in est.arrivals] == ["9", "19", "23", "31"]


def test_stop_level_error() -> None:
    xml = """<estimacion parada="1"><solo_parada><bus><linea /><destino /><minutos />
    <horaLlegada /><error><![CDATA[SIN ESTIMACIONES]]></error></bus></solo_parada></estimacion>"""
    est = parse_estimate(xml, 1, NOW)
    assert est.message == "SIN ESTIMACIONES" and est.arrivals == []


def test_scheduled_after_midnight() -> None:
    xml = """<estimacion parada="1"><solo_parada><bus><linea>N1</linea><destino>X</destino>
    <minutos>00:10:00</minutos><horaLlegada/><error/></bus></solo_parada></estimacion>"""
    est = parse_estimate(xml, 1, datetime(2026, 12, 12, 23, 50, tzinfo=TZ))
    a = est.arrivals[0]
    assert a.source == SOURCE_SCHEDULED and a.minutes == 20
    assert a.arrival_time.day == 13
