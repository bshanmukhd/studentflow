"""KPI, breakdown and overview endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from .. import filters, kpi
from ..conditions import ConditionError
from .datasets import ds_or_404

router = APIRouter(prefix="/api/datasets/{ds_id}", tags=["kpis"])


def _guard(fn, *a):
    try:
        return fn(*a)
    except ConditionError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/overview")
def overview(ds_id: str, f: str | None = None) -> dict[str, Any]:
    return kpi.overview(ds_or_404(ds_id), filters.parse(f))


@router.get("/kpis")
def kpis(ds_id: str, f: str | None = None) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    return {"kpis": kpi.values(ds, filters.parse(f)), "breakdown_attributes": kpi.breakdown_attributes(ds)}


class KpiBody(BaseModel):
    kpi: dict[str, Any]
    f: dict[str, Any] | None = None


class BreakdownBody(KpiBody):
    by: str
    limit: int = 50


class SeriesBody(KpiBody):
    period: str = "month"


@router.post("/kpis/preview")
def preview(ds_id: str, body: KpiBody) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    _guard(kpi.validate, ds, body.kpi)
    return _guard(kpi.value, ds, body.kpi, body.f or {})


@router.post("/kpis/breakdown")
def breakdown(ds_id: str, body: BreakdownBody) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    _guard(kpi.validate, ds, body.kpi)
    return _guard(kpi.breakdown, ds, body.kpi, body.by, body.f or {}, body.limit)


@router.post("/kpis/timeseries")
def timeseries(ds_id: str, body: SeriesBody) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    _guard(kpi.validate, ds, body.kpi)
    return _guard(kpi.timeseries, ds, body.kpi, body.period, body.f or {})


@router.post("/kpis")
def create(ds_id: str, body: KpiBody) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    if not str(body.kpi.get("name", "")).strip():
        raise HTTPException(422, "Give the KPI a name.")
    return _guard(kpi.save_custom, ds, body.kpi)


@router.delete("/kpis/{kid}")
def delete(ds_id: str, kid: str) -> dict[str, str]:
    if not kpi.delete_custom(ds_or_404(ds_id), kid):
        raise HTTPException(404, "Only your own KPIs can be deleted.")
    return {"status": "deleted"}
