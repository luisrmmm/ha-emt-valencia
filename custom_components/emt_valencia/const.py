"""Constantes de la integración EMT Valencia."""

from __future__ import annotations

DOMAIN = "emt_valencia"
MANUFACTURER = "EMT Valencia"

CONF_STOP_ID = "stop_id"
CONF_STOP_NAME = "stop_name"
CONF_LINES = "lines"
CONF_SEARCH = "search"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_SCAN_INTERVAL = 60  # segundos
MIN_SCAN_INTERVAL = 30
MAX_SCAN_INTERVAL = 600

MAX_SEARCH_RESULTS = 50
