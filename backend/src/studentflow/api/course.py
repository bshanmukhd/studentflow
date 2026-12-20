"""Course view endpoints: groups and runs of the make-to-order client, per student, plus discovery and setup."""

from __future__ import annotations

import json
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import config, course, liveload, ordermap, panels, pipeline, rawsets, store

router = APIRouter(prefix="/api/course", tags=["course"])
SAMPLE_ID = "course_sample"
_cache: dict[str, tuple[str, dict[str, Any]]] = {}
_lock = threading.Lock()


def _sources() -> list[dict[str, Any]]:
    out = []
    for s in rawsets.list_sets():
        names = {t["name"] for t in s["tables"]}
        if {"VBAK", "VBAP"} <= names:
            out.append({"id": s["id"], "name": s["name"], "created_at": s["created_at"], "live": s["id"].startswith("live_"),
                        "sample": s["id"] == SAMPLE_ID, "bom": {"MAST", "STPO"} <= names})
    return out


def _analysis(source: str) -> dict[str, Any]:
    try:
        rs = rawsets.get(source)
    except store.NotFound:
        raise HTTPException(404, "Unknown data source") from None
    user, default = (config.DATA_DIR / "groups.yaml", config.CONFIG_DIR / "groups.yaml")
    cfg_file = user if user.exists() else default
    now = pd.Timestamp.now(tz=course.SYS_TZ).tz_localize(None).floor("min")
    key = json.dumps([[t["name"], t["rows"]] for t in rs["tables"]]) + str(cfg_file.stat().st_mtime_ns if cfg_file.exists() else 0) + str(now)
    with _lock:
        hit = _cache.get(source)
        if hit and hit[0] == key:
            return hit[1]
        try:
            cfg = course.load_config()
        except ValueError as e:
            raise HTTPException(422, f"Group configuration: {e}") from None
        res = course.analyse(rawsets.frames(source), cfg, now=now)
        _cache[source] = (key, res)
        return res


@router.get("/sources")
def sources() -> list[dict[str, Any]]:
    return _sources()


@router.post("/sample")
def make_sample() -> dict[str, Any]:
    """(Re)create the synthetic three-group client, with time stamps relative to now."""
    from ..samples import course as synth
    from ..samples.raw import write_zip

    try:
        rawsets.delete(SAMPLE_ID)
    except store.NotFound:
        pass
    from ..db import cursor

    with cursor() as cur:
        cur.execute("INSERT INTO rawsets (id, name, tables) VALUES (?, ?, '[]')", [SAMPLE_ID, "Sample: course groups (synthetic)"])
    with tempfile.TemporaryDirectory() as d:
        z = write_zip(synth.tables(), Path(d) / "course.zip", "SE16N_SAMPLE_COURSE")
        rawsets.add_files(SAMPLE_ID, [("course.zip", z)], Path(d))
    # its event log too, for the process map on the student page (replacing the one of an earlier sample)
    rawsets.build(SAMPLE_ID, pipeline.get_template("mto"), replace_id=_dataset_of(SAMPLE_ID))
    _cache.pop(SAMPLE_ID, None)
    return {"id": SAMPLE_ID}


def _dataset_of(source: str) -> str | None:
    """The event log built from these tables, if any."""
    return next((d["id"] for d in store.list_datasets() if d["meta"].get("pipeline", {}).get("raw_id") == source), None)


@router.get("")
def overview(source: str) -> dict[str, Any]:
    res = _analysis(source)
    return {"groups": res["groups"], "discovery": res["discovery"], "steps": res["steps"], "stuck_days": res["stuck_days"],
            "as_of": res["as_of"], "statuses": list(course.STATUSES), "missing_tables": _missing(source)}


@router.get("/student/{user}")
def student(user: str, source: str) -> dict[str, Any]:
    res = _analysis(source)
    row = res["students"].get(user)
    if not row:
        raise HTTPException(404, f"No student {user} in this data")
    runs = {}
    for run in course.RUNS:
        atts = res["attempts"].get((user, run), [])
        runs[run] = {"summary": row["runs"][run], "attempts": [_attempt(a) for a in reversed(atts)],
                     "master": _master(res, user, run)}
    # the event log built from the same tables: the student page shows its process map per sales order
    dataset = _dataset_of(source)
    return {"student": user, "label": row.get("label"), "group": row["group"], "runs": runs, "steps": res["steps"], "missing_tables": _missing(source),
            "dataset": dataset}


def _missing(source: str) -> list[dict[str, Any]]:
    """Tables of the goods movement and operation panels that are not in this data; `denied`: SAP refused to read them."""
    have = {t["name"] for t in rawsets.get(source)["tables"]}
    denied = liveload.denied_tables(source)
    return [{"table": t, "denied": "authorization" in denied.get(t, "").lower()} for t in (*panels.TABLES, *ordermap.TABLES) if t not in have]


def _attempt(a: dict[str, Any]) -> dict[str, Any]:
    keep = ("sales_order", "material", "number", "current", "status", "done", "total", "next", "steps", "issues", "timeline",
            "tree", "last_activity", "mismatch", "bom_known", "movements", "operations", "map")
    out = {k: a.get(k) for k in keep}
    out["created"] = course._iso(a["created"])
    return out


def _master(res: dict[str, Any], user: str, run: str) -> dict[str, Any]:
    """Materials this user created for the run, with their BOM components and procurement type."""
    g = next(g for g in course.load_config()["groups"] if g["id"] == res["students"][user]["group"])
    pat = g["runs"][run]["material_pattern"]
    mats = sorted(m for m in {*res["texts"], *res["boms"], *res["beskz"]} if course.sid_of(pat, m)
                  and course.sid_of(pat, m) == res["students"][user]["sid"]) if pat else []
    return {"prefix": re.sub(r"\\(.)", r"\1", pat.lstrip("^").split("[")[0]) if pat else None, "materials": [{"material": m, "text": res["texts"].get(m), "beskz": res["beskz"].get(m),
                                                  "components": res["boms"].get(m, [])} for m in mats],
            "boms": sum(1 for m in mats if m in res["boms"])}


class GroupsIn(BaseModel):
    stuck_days: float = 7
    groups: list[dict[str, Any]]


@router.get("/config")
def get_config() -> dict[str, Any]:
    try:
        return course.load_config()
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.put("/config")
def put_config(body: GroupsIn) -> dict[str, Any]:
    try:
        return course.save_config(body.model_dump())
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


class ConfirmIn(BaseModel):
    group: str
    run: str
    prefix: str


@router.post("/confirm")
def confirm(body: ConfirmIn) -> dict[str, Any]:
    try:
        return course.confirm(course.load_config(), body.group, body.run, body.prefix)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
