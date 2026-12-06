"""Paths and runtime settings. Everything stays on the local machine."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # repo root (…/backend/src/studentflow -> …)
DATA_DIR = Path(os.environ.get("SF_DATA_DIR", ROOT / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = Path(os.environ.get("SF_DB", DATA_DIR / "studentflow.duckdb"))
CONFIG_DIR = Path(os.environ.get("SF_CONFIG_DIR", ROOT / "config"))
SAMPLES_DIR = Path(os.environ.get("SF_SAMPLES_DIR", ROOT / "samples"))
FRONTEND_DIST = ROOT / "frontend" / "dist"

for d in (DATA_DIR, UPLOAD_DIR):
    d.mkdir(parents=True, exist_ok=True)
