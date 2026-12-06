"""Rename SAP field labels ("Entered By") to technical field names (ERNAM) using config/sap_labels.yaml."""

from __future__ import annotations

import re
from typing import Any

import yaml

from . import config

_cache: tuple[float, dict[str, dict[str, str]]] | None = None
TECHNICAL = re.compile(r"^[A-Z][A-Z0-9_/]*$")


def _norm(label: str) -> str:
    # case matters: RESB has both "Mvt" (movement allowed) and "MvT" (movement type)
    return re.sub(r"\s+", " ", str(label).strip())


def mapping() -> dict[str, dict[str, str]]:
    global _cache
    path = config.CONFIG_DIR / "sap_labels.yaml"
    if not path.exists():
        return {}
    mtime = path.stat().st_mtime
    if _cache and _cache[0] == mtime:
        return _cache[1]
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = {str(t).upper(): {_norm(k): str(v).upper() for k, v in (m or {}).items()} for t, m in raw.items()}
    _cache = (mtime, out)
    return out


def looks_like_labels(columns: list[str]) -> bool:
    """True when most headers are labels rather than technical names (mixed case, spaces, dots)."""
    cols = [c for c in columns if not str(c).startswith("Unnamed")]
    return bool(cols) and sum(not TECHNICAL.match(str(c)) for c in cols) > len(cols) / 2


def apply(table: str, columns: list[str]) -> tuple[list[str], int]:
    """New column names for `table` and how many were mapped. Columns with technical names are left alone."""
    if not looks_like_labels(columns):
        return list(columns), 0
    m = mapping().get(table.upper(), {})
    out, n = [], 0
    for c in columns:
        tech = m.get(_norm(c))
        out.append(tech or str(c))
        n += bool(tech)
    return out, n
