"""Hace importable custom_components/ desde la raíz del repositorio."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
