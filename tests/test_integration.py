"""Pruebas del flujo de configuración y los sensores (con la red simulada)."""

from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr

from custom_components.emt_valencia.const import CONF_LINES, CONF_SCAN_INTERVAL, DOMAIN

STOPS_XML = """<?xml version="1.0" encoding="UTF-8"?><findBusStopes><num>3</num><list>
<paradaInfo><id>636</id><denominacion><![CDATA[Fonteta de Sant Lluís (imparell) - Àngel Villena]]></denominacion><mappoint x="-0.368" y="39.448"/></paradaInfo>
<paradaInfo><id>2261</id><denominacion><![CDATA[Xàtiva - Estació del Nord]]></denominacion><mappoint x="-0.37" y="39.46"/></paradaInfo>
<paradaInfo><id>2277</id><denominacion><![CDATA[Xàtiva - Institut Lluís Vives]]></denominacion><mappoint x="-0.37" y="39.46"/></paradaInfo>
</list></findBusStopes>"""

SAE_XML = """<?xml version='1.0' encoding='UTF-8'?><estimacion parada="636"><solo_parada>
<bus><linea>13</linea><destino><![CDATA[Pta.de la Mar]]></destino><minutos>3 min.</minutos><horaLlegada/><error/></bus>
<bus><linea>7</linea><destino><![CDATA[Mercat Central]]></destino><minutos>10 min.</minutos><horaLlegada/><error/></bus>
<bus><linea>13</linea><destino><![CDATA[Pta.de la Mar]]></destino><minutos>25 min.</minutos><horaLlegada/><error/></bus>
</solo_parada><parada_linea/></estimacion>"""


async def _fake_get(self, params):
    return STOPS_XML if params["sec"] == "findParadas" else SAE_XML


@pytest.fixture(autouse=True)
def _setup(enable_custom_integrations):
    with patch("custom_components.emt_valencia.api.EmtValenciaApi._get", _fake_get):
        yield


async def test_flow_by_name_with_line_filter(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"search": "xativa"})
    assert result["step_id"] == "pick"

    # Seleccionamos una parada; aquí el SAE simulado devuelve los datos de 636
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"stop_id": "2261"})
    assert result["step_id"] == "lines"
    assert result["description_placeholders"]["current"] == "7, 13"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_LINES: ["13"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "2261 · Xàtiva - Estació del Nord"
    await hass.async_block_till_done()

    next_bus = hass.states.get("sensor.xativa_estacio_del_nord_proximo_autobus") or hass.states.get(
        "sensor.xativa_estacio_del_nord_next_bus"
    )
    assert next_bus is not None, sorted(hass.states.async_entity_ids())
    assert next_bus.state == "3"
    assert next_bus.attributes["siguiente_minutos"] == 25  # el 7 queda filtrado
    ids = hass.states.async_entity_ids("sensor")
    assert any(i.endswith("13") for i in ids)
    assert not any(i.endswith("_7") for i in ids)

    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "2261")})
    assert device is not None and device.name == "Xàtiva - Estació del Nord"


async def test_flow_by_number_all_lines_and_options(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"search": "636"})
    assert result["step_id"] == "lines"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    states = {s.entity_id: s for s in hass.states.async_all("sensor")}
    board = next(s for e, s in states.items() if "panel" in e or "board" in e)
    assert board.state == "13: 3 min, 25 min · 7: 10 min"
    line_sensors = [e for e in states if e.endswith("_7") or e.endswith("_13")]
    assert len(line_sensors) == 2, list(states)

    # Duplicado
    dup = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    dup = await hass.config_entries.flow.async_configure(dup["flow_id"], {"search": "636"})
    assert dup["type"] is FlowResultType.ABORT and dup["reason"] == "already_configured"

    # Opciones
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    opt = await hass.config_entries.options.async_init(entry.entry_id)
    assert opt["type"] is FlowResultType.FORM
    opt = await hass.config_entries.options.async_configure(
        opt["flow_id"], {CONF_LINES: ["7"], CONF_SCAN_INTERVAL: 120}
    )
    assert opt["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data.lines == ["7"]
    assert entry.runtime_data.update_interval.total_seconds() == 120


async def test_no_results(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"search": "zzz"})
    assert result["errors"] == {"base": "no_results"}


MIXED_SAE_XML = """<?xml version='1.0' encoding='UTF-8'?><estimacion parada="636"><solo_parada>
<bus><linea>7</linea><destino><![CDATA[Mercat Central]]></destino><minutos>23:59:00</minutos><horaLlegada/><error/></bus>
<bus><linea>13</linea><destino><![CDATA[Pta.de la Mar]]></destino><minutos>4 min.</minutos><horaLlegada/><error/></bus>
<bus><linea>31</linea><destino><![CDATA[Est.J.Sorolla]]></destino><error>LÍNEA DESVIADA</error></bus>
</solo_parada><parada_linea/></estimacion>"""


async def test_realtime_vs_scheduled_in_sensors(hass: HomeAssistant) -> None:
    async def fake(self, params):
        return STOPS_XML if params["sec"] == "findParadas" else MIXED_SAE_XML

    with patch("custom_components.emt_valencia.api.EmtValenciaApi._get", fake):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"search": "636"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        await hass.async_block_till_done()

    states = {s.entity_id: s for s in hass.states.async_all("sensor")}
    line7 = next(s for e, s in states.items() if e.endswith("_7"))
    line13 = next(s for e, s in states.items() if e.endswith("_13"))
    line31 = next(s for e, s in states.items() if e.endswith("_31"))

    assert line13.attributes["tiempo_real"] is True
    assert line13.attributes["icon"] == "mdi:bus"
    assert line7.attributes["tiempo_real"] is False
    assert line7.attributes["tipo"] == "programado"
    assert line7.attributes["icon"] == "mdi:calendar-clock"
    assert line7.attributes["texto"] == "23:59 (prog.)"
    assert line31.state == "unknown"
    assert line31.attributes["icon"] == "mdi:bus-alert"
    assert line31.attributes["avisos"] == ["31: LÍNEA DESVIADA"]

    board = next(s for e, s in states.items() if "panel" in e or "board" in e)
    assert "13: 4 min" in board.state
    assert "7: 23:59 (prog.)" in board.state
    assert "31: Línea desviada" in board.state
