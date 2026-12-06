"""Process map and variant endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from .. import filters, mining
from .datasets import ds_or_404

router = APIRouter(prefix="/api/datasets/{ds_id}", tags=["mining"])


@router.get("/dfg")
def dfg(ds_id: str, f: str | None = None, act_pct: float = Query(1.0, ge=0, le=1)) -> dict[str, Any]:
    return mining.dfg(ds_or_404(ds_id), filters.parse(f), act_pct)


@router.get("/variants")
def variants(ds_id: str, f: str | None = None, limit: int = Query(200, ge=1, le=2000)) -> dict[str, Any]:
    return mining.variants(ds_or_404(ds_id), filters.parse(f), limit)
