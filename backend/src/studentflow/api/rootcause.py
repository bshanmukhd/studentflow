"""Root cause analysis endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import filters, rootcause
from ..conditions import ConditionError
from .datasets import ds_or_404

router = APIRouter(prefix="/api/datasets/{ds_id}/rootcause", tags=["rootcause"])


@router.get("/issues")
def issues(ds_id: str, f: str | None = None) -> list[dict[str, Any]]:
    return rootcause.issues(ds_or_404(ds_id), filters.parse(f))


class Body(BaseModel):
    issue: str | None = None   # key from /issues
    cond: Any = None           # or any condition
    f: str | None = None
    activities: bool = False
    min_n: int = rootcause.MIN_N


@router.post("")
def analyse(ds_id: str, body: Body) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    f = filters.parse(body.f)
    try:
        cond = rootcause.resolve_issue(ds, f, body.issue, body.cond)
        return {**rootcause.analyse(ds, f, cond, body.activities, max(1, body.min_n)), "cond": cond}
    except ConditionError as e:
        raise HTTPException(422, str(e)) from e
