# EMT Valencia para Home Assistant

Integración personalizada que muestra en tiempo real cuánto falta para que llegue
cada autobús de la **EMT de Valencia** a las paradas que elijas.

- Buscador de paradas por **número** (el del poste) o por **nombre** (sin importar acentos).
- Cada parada se crea como un **dispositivo** con sus sensores.
- Opcionalmente, limita la parada a **una o varias líneas**.
- Se configura todo desde la interfaz, sin YAML.

## Instalación

### Con HACS (repositorio personalizado)
1. Sube esta carpeta a un repositorio de GitHub.
2. HACS → menú ⋮ → *Repositorios personalizados* → pega la URL, tipo **Integración**.
3. Instala «EMT Valencia» y reinicia Home Assistant.

### Manual
1. Copia `custom_components/emt_valencia` dentro de la carpeta `config/custom_components/` de tu Home Assistant.
2. Reinicia Home Assistant.

## Añadir una parada
*Ajustes → Dispositivos y servicios → Añadir integración → EMT Valencia*

1. **Buscar**: escribe el número de parada (p. ej. `636`) o parte del nombre (`xativa`, `blasco ibanez`).
   Los nombres están en valenciano tal como los publica la EMT (p. ej. «Ajuntament», no «Ayuntamiento»).
2. **Elegir** la parada de la lista (si buscaste por número exacto se salta este paso).
3. **Líneas** (opcional): déjalo vacío para ver todas, o elige/escribe una o varias.
   Se sugieren las líneas que tienen estimación en ese momento, pero puedes escribir otras
   (útil de noche, cuando no hay buses).

Repite el proceso para cada parada. Desde **Configurar** en cada parada puedes cambiar
las líneas y el intervalo de actualización (60 s por defecto, de 30 a 600 s).

## Entidades por parada

| Entidad | Estado | Atributos útiles |
|---|---|---|
| **Próximo autobús** | minutos hasta el siguiente bus (de las líneas filtradas) | `linea`, `destino`, `tiempo_real`, `tipo`, `hora_llegada`, `siguiente_minutos`, `siguiente_tiempo_real`, `avisos`, `llegadas` |
| **Panel** | texto tipo visor: `13: 3 min, 25 min · 7: 20:59 (prog.)` | `llegadas` |
| **Línea X** (una por línea) | minutos hasta el próximo bus de esa línea | `destino`, `tiempo_real`, `tipo`, `siguiente_minutos`, `avisos`, `llegadas` |

Si no filtras líneas, los sensores «Línea X» se van creando solos conforme aparecen
buses de nuevas líneas en la parada. Cuando no hay estimación el estado queda en
*desconocido* y el atributo `mensaje` explica el motivo (p. ej. `SIN ESTIMACIONES`).

### Tiempo real o programado

La EMT da tres tipos de dato, y la integración los distingue:

| La EMT devuelve | Significa | `tipo` | `tiempo_real` | Icono | En el panel |
|---|---|---|---|---|---|
| `5 min.` / `Próximo` | estimación por GPS del bus en ruta | `tiempo_real` | `true` | 🚌 `mdi:bus` / `mdi:bus-clock` | `5 min` / `Próximo` |
| `20:59:57` (una hora) | hora del horario: el bus aún no ha salido de cabecera | `programado` | `false` | 📅 `mdi:calendar-clock` | `20:59 (prog.)` |
| `LÍNEA DESVIADA` | aviso de la EMT para esa línea, sin tiempo | `sin_estimacion` | `false` | ⚠️ `mdi:bus-alert` | `Línea desviada` |

El estado del sensor siempre son minutos (en el programado, los que faltan hasta esa
hora); mira el icono o el atributo `tiempo_real` para saber de qué tipo es.

`llegadas` es una lista con `linea`, `destino`, `minutos`, `tiempo_real`, `tipo`,
`texto` (como en el panel), `texto_emt` (el original), `aviso` y `hora`.

## Tarjeta de ejemplo (visor de parada)

Cambia `sensor.mi_parada_panel` por el identificador de tu sensor «Panel».

```yaml
type: markdown
title: 🚌 Mi parada
content: |
  {% set s = 'sensor.mi_parada_panel' %}
  {% set llegadas = state_attr(s, 'llegadas') or [] %}
  {% if llegadas %}
  | Línea | Destino | Llega | |
  |:---:|---|---:|:---:|
  {% for b in llegadas %}| **{{ b.linea }}** | {{ b.destino }} | {{ b.texto }} | {{ '📡' if b.tiempo_real else ('📅' if b.tipo == 'programado' else '⚠️') }} |
  {% endfor %}

  📡 tiempo real · 📅 programado · ⚠️ aviso
  {% else %}
  {{ state_attr(s, 'mensaje') or 'Sin estimaciones' }}
  {% endif %}
```

Tarjeta compacta con entidades:

```yaml
type: entities
title: Parada 636
entities:
  - entity: sensor.mi_parada_proximo_autobus
  - entity: sensor.mi_parada_linea_7
  - entity: sensor.mi_parada_linea_13
```

## Automatización de ejemplo

```yaml
alias: Aviso bus 7
triggers:
  - trigger: numeric_state
    entity_id: sensor.mi_parada_linea_7
    below: 6
conditions:
  - condition: time
    after: "07:30:00"
    before: "08:30:00"
    weekday: [mon, tue, wed, thu, fri]
actions:
  - action: notify.notify
    data:
      message: "El 7 llega en {{ states('sensor.mi_parada_linea_7') }} min"
```

## De dónde salen los datos

Usa los mismos servicios públicos que el visor web
[geoportal.emtvalencia.es](https://geoportal.emtvalencia.es/visor?lang=es):

- `MapUtilsPetitions.php?sec=findParadas` → listado de paradas (se guarda en caché 24 h).
- `MapUtilsPetitions.php?sec=getSAE&parada=N` → estimaciones en tiempo real.

No es una API oficial documentada: si la EMT la cambia, la integración puede dejar de
funcionar hasta que se adapte. Usa un intervalo razonable (≥ 30 s).

## Pruebas (desarrollo)

Requiere Linux/WSL y Python 3.13+:

```bash
pip install pytest-homeassistant-custom-component
pytest
```
