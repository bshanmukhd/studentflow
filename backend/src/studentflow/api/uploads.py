"""Upload wizard: stage files, preview, map columns, check quality, import."""

from __future__ import annotations

import re
import shutil
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from .. import config, store
from ..ingest import eventlog
from ..ingest.readers import ReadError, read_table

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

SAP_TABLES = {
    "EKKO", "EKPO", "EBAN", "EKBE", "EKKN", "EKET", "CDHDR", "CDPOS", "BSAK", "BSAD", "BSIK", "BKPF", "RBKP", "RSEG",
    "LFA1", "VBAK", "VBAP", "VBFA", "LIKP", "LIPS", "VBRK", "VBRP", "AFPO", "AFKO", "AUFK", "JCDS", "AFRU", "MATDOC",
    "MSEG", "MKPF", "MARA", "MARC", "KNA1", "KNB1", "PLAF",
}

_cache: OrderedDict[tuple[str, str], pd.DataFrame] = OrderedDict()
_SAFE = re.compile(r"[^A-Za-z0-9._()\- ]+")


def _dir(uid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", uid):
        raise HTTPException(404, "Unknown upload")
    d = config.UPLOAD_DIR / uid
    if not d.exists():
        raise HTTPException(404, "This upload has expired. Please upload the file again.")
    return d


def _frame(uid: str, name: str) -> pd.DataFrame:
    key = (uid, name)
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    path = _dir(uid) / Path(name).name
    if not path.exists():
        raise HTTPException(404, f"File '{name}' is not part of this upload.")
    try:
        df = read_table(path)
    except ReadError as e:
        raise HTTPException(422, str(e)) from e
    _cache[key] = df
    while len(_cache) > 6:
        _cache.popitem(last=False)
    return df


def sap_table_name(filename: str, columns: list[str]) -> str | None:
    stem = Path(filename).stem.upper()
    for tok in re.split(r"[^A-Z0-9]+", stem):
        if tok in SAP_TABLES:
            return tok
    return None


def _describe(uid: str, name: str) -> dict[str, Any]:
    df = _frame(uid, name)
    sap = sap_table_name(name, list(df.columns))
    mapping = eventlog.suggest_mapping(df)
    looks_like_log = all(mapping.get(r) for r in eventlog.REQUIRED)
    return {
        "name": name,
        "rows": len(df),
        "columns": list(df.columns),
        "kind": "eventlog" if looks_like_log and not sap else ("sap_table" if sap else "unknown"),
        "sap_table": sap,
        "suggested_mapping": mapping,
        "preview": df.head(25).astype(object).where(df.head(25).notna(), None).to_dict(orient="records"),
    }


@router.post("")
async def upload(files: list[UploadFile] = File(...)) -> dict[str, Any]:
    uid = uuid.uuid4().hex[:12]
    d = config.UPLOAD_DIR / uid
    d.mkdir(parents=True)
    described = []
    errors = []
    for f in files:
        name = _SAFE.sub("_", Path(f.filename or "upload.csv").name)
        with open(d / name, "wb") as out:
            shutil.copyfileobj(f.file, out)
        try:
            described.append(_describe(uid, name))
        except HTTPException as e:
            errors.append({"name": name, "error": e.detail})
    if not described:
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(422, errors[0]["error"] if errors else "No file received.")
    return {"upload_id": uid, "files": described, "errors": errors}


class MappingBody(BaseModel):
    file: str
    mapping: dict[str, Any]


class ImportBody(MappingBody):
    name: str
    process: str | None = None
    attribute_levels: dict[str, str] | None = None  # column -> 'case' | 'event'
    drop_duplicates: bool = True


@router.post("/{uid}/analyze")
def analyze(uid: str, body: MappingBody) -> dict[str, Any]:
    df = _frame(uid, body.file)
    errs = eventlog.validate_mapping(df, body.mapping)
    if errs:
        return {"errors": errs}
    attrs = [a for a in body.mapping.get("attributes", []) if a in df.columns]
    return {
        "errors": [],
        "quality": eventlog.quality_report(df, body.mapping),
        "attributes": eventlog.attribute_profile(df, body.mapping["case_id"], attrs),
    }


@router.post("/{uid}/import")
def do_import(uid: str, body: ImportBody) -> dict[str, Any]:
    df = _frame(uid, body.file)
    errs = eventlog.validate_mapping(df, body.mapping)
    if errs:
        raise HTTPException(422, {"errors": errs})
    return import_frame(df, body.mapping, body.name, body.process, body.attribute_levels, body.drop_duplicates, source="eventlog", filename=body.file)


def import_frame(
    df: pd.DataFrame, mapping: dict[str, Any], name: str, process: str | None,
    levels: dict[str, str] | None = None, drop_duplicates: bool = True, source: str = "eventlog",
    filename: str | None = None, settings: dict[str, Any] | None = None,
    meta_extra: dict[str, Any] | None = None, replace_id: str | None = None,
) -> dict[str, Any]:
    attrs = [a for a in mapping.get("attributes", []) if a in df.columns]
    profile = eventlog.attribute_profile(df, mapping["case_id"], attrs)
    for p in profile:
        if levels and p["column"] in levels:
            p["level"] = levels[p["column"]]
    quality = eventlog.quality_report(df, mapping)
    if not quality["importable"]:
        raise HTTPException(422, "No usable events: every row is missing a case, activity or valid timestamp.")
    std = eventlog.to_standard_frame(df, mapping, profile, drop_duplicates)
    case_attrs = [p["name"] for p in profile if p["level"] == "case"]
    meta = {
        "filename": filename,
        "mapping": mapping,
        "quality": quality,
        "attribute_labels": {p["name"]: p["column"] for p in profile},
        **(meta_extra or {}),
    }
    ds_id = store.create_dataset(std, name, source, process, meta=meta, case_attrs=case_attrs, settings=settings, replace_id=replace_id)
    _warm(ds_id)
    return {"dataset_id": ds_id, "events": len(std), "cases": int(std["case_id"].nunique())}


def _warm(ds_id: str) -> None:
    """Run the full diagnosis once in the background so the first student/cohort view is fast."""
    import os
    import threading

    from .. import diagnosis

    if os.environ.get("SF_NO_WARM"):
        return

    def run() -> None:
        try:
            diagnosis.evaluate_full(store.get_dataset(ds_id))
        except Exception:  # noqa: BLE001 - warming is best effort; the request path recomputes
            pass

    threading.Thread(target=run, daemon=True, name=f"warm-{ds_id}").start()
