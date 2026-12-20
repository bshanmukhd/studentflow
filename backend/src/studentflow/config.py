"""Paths and runtime settings. Everything stays on the local machine."""

from __future__ import annotations

import os
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)  # the packaged app (PyInstaller): read-only files in the bundle


def app_data() -> Path:
    """Per-user folder for the packaged app's data, so an update never overwrites it."""
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "StudentFlow"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "StudentFlow"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "studentflow"


ROOT = Path(getattr(sys, "_MEIPASS", "")) if FROZEN else Path(__file__).resolve().parents[3]  # repo root (…/backend/src/studentflow -> …)
DATA_DIR = Path(os.environ.get("SF_DATA_DIR", app_data() if FROZEN else ROOT / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = Path(os.environ.get("SF_DB", DATA_DIR / "studentflow.duckdb"))
CONFIG_DIR = Path(os.environ.get("SF_CONFIG_DIR", ROOT / "config"))
SAMPLES_DIR = Path(os.environ.get("SF_SAMPLES_DIR", ROOT / "samples"))
FRONTEND_DIST = ROOT / "frontend" / "dist"

for d in (DATA_DIR, UPLOAD_DIR):
    d.mkdir(parents=True, exist_ok=True)
