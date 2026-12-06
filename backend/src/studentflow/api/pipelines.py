"""Raw SAP tables -> event log: raw sets, process templates, preview, build and rebuild."""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from .. import config, pipeline, rawsets, store

router = APIRouter(prefix="/api", tags=["pipelines"])
_SAFE = re.compile(r"[^A-Za-z0-9._()\- ]+")


def _guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except store.NotFound:
        raise HTTPException(404, "Not found") from None
    except (pipeline.TemplateError, rawsets.RawError) as e:
        raise HTTPException(422, str(e)) from None


# --------------------------------------------------------------------------- templates

@router.get("/pipelines/templates")
def list_templates() -> list[dict[str, Any]]:
    return [pipeline.summary(t) for t in pipeline.templates()]


@router.get("/pipelines/templates/{tid}/source", response_class=PlainTextResponse)
def template_source(tid: str) -> str:
    for t in pipeline.templates():
        if t["id"] == tid:
            return Path(t["_file"]).read_text(encoding="utf-8")
    raise HTTPException(404, "No such template")


class TemplateBody(BaseModel):
    text: str


@router.post("/pipelines/templates")
def save_template(body: TemplateBody) -> dict[str, Any]:
    return pipeline.summary(_guard(pipeline.save_user_template, body.text))


@router.post("/pipelines/templates/check")
def check_template(body: TemplateBody) -> dict[str, Any]:
    try:
        t = pipeline.parse_template(body.text)
    except pipeline.TemplateError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "id": t.get("id")}


@router.delete("/pipelines/templates/{tid}")
def delete_template(tid: str) -> dict[str, Any]:
    _guard(pipeline.delete_user_template, tid)
    return {"deleted": tid}


# --------------------------------------------------------------------------- raw sets

async def _stage(files: list[UploadFile], workdir: Path) -> list[tuple[str, Path]]:
    out = []
    for i, f in enumerate(files):
        name = _SAFE.sub("_", Path(f.filename or f"file{i}").name)
        dest = workdir / f"{i}_{name}"
        with open(dest, "wb") as fh:
            shutil.copyfileobj(f.file, fh)
        out.append((name, dest))
    return out


def _with_detection(rs: dict[str, Any]) -> dict[str, Any]:
    return {**rs, "templates": pipeline.detect([t["name"] for t in rs["tables"]])}


@router.get("/rawsets")
def list_rawsets() -> list[dict[str, Any]]:
    return rawsets.list_sets()


@router.post("/rawsets")
async def create_rawset(files: list[UploadFile] = File(...), name: str | None = Form(None)) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(dir=config.UPLOAD_DIR) as d:
        staged = await _stage(files, Path(d))
        rs = _guard(rawsets.add_files, None, staged, Path(d), name or _default_name(staged))
    return _with_detection(rs)


def _default_name(staged: list[tuple[str, Path]]) -> str:
    if len(staged) == 1:
        return Path(staged[0][0]).stem
    return "SAP tables"


@router.post("/rawsets/from-upload/{uid}")
def from_upload(uid: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Take files already staged by the upload wizard (no second upload)."""
    from .uploads import _dir

    d = _dir(uid)
    staged = [(p.name, p) for p in sorted(d.iterdir()) if p.is_file()]
    with tempfile.TemporaryDirectory(dir=config.UPLOAD_DIR) as w:
        rs = _guard(rawsets.add_files, None, staged, Path(w), (body or {}).get("name") or _default_name(staged))
    return _with_detection(rs)


RAW_SAMPLES = {
    "p2p": ("Sample SAP tables: P2P (synthetic)", "sample_p2p_sap_tables.zip"),
    "mto": ("Sample SAP tables: make-to-order (synthetic)", "sample_mto_sap_tables.zip"),
    "o2c": ("Sample SAP tables: order-to-cash (synthetic)", "sample_o2c_sap_tables.zip"),
    "mts": ("Sample SAP tables: make-to-stock (synthetic)", "sample_mts_sap_tables.zip"),
}


@router.post("/rawsets/sample/{key}")
def load_raw_sample(key: str) -> dict[str, Any]:
    """Synthetic SE16N-style exports behind the sample logs, so the pipeline can be tried without real data."""
    if key not in RAW_SAMPLES:
        raise HTTPException(404, "Unknown sample")
    name, fname = RAW_SAMPLES[key]
    path = config.SAMPLES_DIR / fname
    if not path.exists():
        from ..samples import raw

        raw.write_all(config.SAMPLES_DIR)
    with tempfile.TemporaryDirectory(dir=config.UPLOAD_DIR) as w:
        rs = _guard(rawsets.add_files, None, [(fname, path)], Path(w), name)
    return _with_detection(rs)


@router.get("/rawsets/{rid}")
def get_rawset(rid: str) -> dict[str, Any]:
    return _with_detection(_guard(rawsets.get, rid))


@router.post("/rawsets/{rid}/files")
async def add_files(rid: str, files: list[UploadFile] = File(...)) -> dict[str, Any]:
    _guard(rawsets.get, rid)
    with tempfile.TemporaryDirectory(dir=config.UPLOAD_DIR) as d:
        staged = await _stage(files, Path(d))
        rs = _guard(rawsets.add_files, rid, staged, Path(d))
    return _with_detection(rs)


class RawPatch(BaseModel):
    name: str | None = None
    rename: dict[str, str] | None = None
    remove: list[str] | None = None


@router.patch("/rawsets/{rid}")
def patch_rawset(rid: str, body: RawPatch) -> dict[str, Any]:
    return _with_detection(_guard(rawsets.rename, rid, body.name, body.rename, body.remove))


@router.delete("/rawsets/{rid}")
def delete_rawset(rid: str) -> dict[str, Any]:
    _guard(rawsets.delete, rid)
    return {"deleted": rid}


@router.get("/rawsets/{rid}/tables/{table}")
def table_preview(rid: str, table: str, limit: int = 50) -> dict[str, Any]:
    return _guard(rawsets.table_preview, rid, table, min(max(limit, 1), 500))


class BuildBody(BaseModel):
    template: str
    name: str | None = None
    template_text: str | None = None  # try an edited template without saving it


def _template(body: BuildBody) -> dict[str, Any]:
    if body.template_text:
        t = pipeline.parse_template(body.template_text)
        t.setdefault("id", body.template)
        return t
    return pipeline.get_template(body.template)


@router.post("/rawsets/{rid}/preview")
def preview(rid: str, body: BuildBody) -> dict[str, Any]:
    return _guard(lambda: rawsets.preview(rid, _template(body)))


@router.post("/rawsets/{rid}/build")
def build(rid: str, body: BuildBody) -> dict[str, Any]:
    return _guard(lambda: rawsets.build(rid, _template(body), body.name))


@router.post("/datasets/{ds_id}/rebuild")
def rebuild(ds_id: str) -> dict[str, Any]:
    return _guard(rawsets.rebuild, ds_id)
