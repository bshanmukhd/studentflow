"""Target model and conformance endpoints."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from .. import conformance, filters
from ..model import ModelError
from .datasets import ds_or_404

router = APIRouter(prefix="/api/datasets/{ds_id}", tags=["conformance"])

MAX_BPMN = 5 * 1024 * 1024


class Step(BaseModel):
    activity: str
    optional: bool = False


class SequenceIn(BaseModel):
    name: str = "Target model"
    steps: list[Step]
    limits: dict[str, int | None] = {}
    ignore: list[str] = []


class ModelPatch(BaseModel):
    name: str | None = None
    limits: dict[str, int | None] | None = None
    ignore: list[str] | None = None


def _model_call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ModelError as e:
        raise HTTPException(422, str(e)) from None


@router.get("/model")
def get_model(ds_id: str, product: str | None = None) -> dict[str, Any]:
    return {"model": conformance.view(ds_or_404(ds_id), product)}


@router.get("/model/suggest")
def suggest(ds_id: str) -> dict[str, Any]:
    return conformance.suggest(ds_or_404(ds_id))


@router.post("/model/bpmn")
async def upload_bpmn(ds_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    raw = await file.read(MAX_BPMN + 1)
    if len(raw) > MAX_BPMN:
        raise HTTPException(413, "The BPMN file is larger than 5 MB.")
    try:
        xml = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "The file is not UTF-8 text. Export the model as BPMN 2.0 XML.") from None
    name = re.sub(r"\.(bpmn|xml)$", "", file.filename or "", flags=re.I) or "Target model"
    return {"model": _model_call(conformance.save_model, ds, name=name, kind="bpmn", bpmn=xml, filename=file.filename)}


@router.post("/model/sequence")
def save_sequence(ds_id: str, body: SequenceIn) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    return {"model": _model_call(conformance.save_sequence, ds, body.name, [s.model_dump() for s in body.steps], body.limits, body.ignore)}


@router.patch("/model")
def patch_model(ds_id: str, body: ModelPatch) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    return {"model": _model_call(conformance.update_model, ds, name=body.name, limits=body.limits, ignore=body.ignore)}


@router.delete("/model")
def delete_model(ds_id: str) -> dict[str, bool]:
    ds_or_404(ds_id)
    conformance.delete_model(ds_id)
    return {"ok": True}


@router.get("/model.bpmn")
def download(ds_id: str) -> Response:
    ds_or_404(ds_id)
    m = conformance.get_model(ds_id)
    if not m:
        raise HTTPException(404, "No target model")
    fname = re.sub(r"[^\w.-]+", "_", m["filename"] or f"{m['name']}.bpmn")
    if not fname.lower().endswith(".bpmn"):
        fname += ".bpmn"
    return Response(m["bpmn"], media_type="application/xml", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/conformance")
def results(ds_id: str, f: str | None = Query(None)) -> dict[str, Any]:
    return conformance.results(ds_or_404(ds_id), filters.parse(f))
