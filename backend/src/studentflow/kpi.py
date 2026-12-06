"""KPIs: predefined (config/kpis.yaml) and user-built, with breakdowns and time series."""

from __future__ import annotations

import copy
import json
import re
import uuid
from functools import lru_cache
from typing import Any

import yaml

from . import config, conformance, filters
from .conditions import ConditionError, compile_cond, compile_measure
from .db import cursor, quote
from .queries import _json, semester_key
from .store import cs, ev

AGG = {
    "median": "median({x})",
    "mean": "avg({x})",
    "p90": "quantile_cont({x}, 0.9)",
    "min": "min({x})",
    "max": "max({x})",
}

BREAKDOWN_DERIVED = {"sf_student", "sf_semester", "month", "last_activity", "variant_id"}


@lru_cache(maxsize=1)
def _library_file() -> list[dict[str, Any]]:
    path = config.CONFIG_DIR / "kpis.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")).get("kpis", [])


def reload_library() -> None:
    _library_file.cache_clear()


def _fill(obj: Any, binds: dict[str, str]) -> Any:
    if isinstance(obj, str):
        m = re.fullmatch(r"\{(\w+)\}", obj)
        return binds[m.group(1)] if m and m.group(1) in binds else obj
    if isinstance(obj, list):
        return [_fill(x, binds) for x in obj]
    if isinstance(obj, dict):
        return {k: _fill(v, binds) for k, v in obj.items()}
    return obj


def activities_by_frequency(ds: dict[str, Any]) -> list[str]:
    with cursor() as cur:
        return [r[0] for r in cur.execute(f"SELECT activity FROM {ev(ds['id'])} GROUP BY 1 ORDER BY count(*) DESC").fetchall()]


def predefined(ds: dict[str, Any]) -> list[dict[str, Any]]:
    """Library KPIs whose placeholders all resolve to activities in this dataset."""
    acts = activities_by_frequency(ds)
    out = []
    for k in _library_file():
        binds: dict[str, str] = {}
        ok = True
        for name, pattern in (k.get("bind") or {}).items():
            hit = next((a for a in acts if re.search(pattern, a, re.I)), None)
            if hit is None:
                ok = False
                break
            binds[name] = hit
        if not ok:
            continue
        d = _fill(copy.deepcopy({key: v for key, v in k.items() if key != "bind"}), binds)
        d["source"] = "library"
        d["binds"] = binds
        out.append(d)
    return out


def custom(ds: dict[str, Any]) -> list[dict[str, Any]]:
    with cursor() as cur:
        rows = cur.execute("SELECT id, def FROM kpis WHERE dataset_id = ? ORDER BY created_at", [ds["id"]]).fetchall()
    return [json.loads(r[1]) | {"id": r[0], "source": "custom"} for r in rows]


def save_custom(ds: dict[str, Any], d: dict[str, Any]) -> dict[str, Any]:
    validate(ds, d)
    kid = "c_" + uuid.uuid4().hex[:8]
    d = {k: v for k, v in d.items() if k not in ("id", "source", "value")}
    with cursor() as cur:
        cur.execute("INSERT INTO kpis (id, dataset_id, def) VALUES (?, ?, ?)", [kid, ds["id"], json.dumps(d)])
    return d | {"id": kid, "source": "custom"}


def delete_custom(ds: dict[str, Any], kid: str) -> bool:
    with cursor() as cur:
        n = cur.execute("DELETE FROM kpis WHERE dataset_id = ? AND id = ? RETURNING id", [ds["id"], kid]).fetchall()
    return bool(n)


def all_kpis(ds: dict[str, Any]) -> list[dict[str, Any]]:
    return predefined(ds) + custom(ds)


def find(ds: dict[str, Any], kid: str) -> dict[str, Any] | None:
    return next((k for k in all_kpis(ds) if k["id"] == kid), None)


def validate(ds: dict[str, Any], d: dict[str, Any]) -> None:
    t = d.get("type")
    if t == "share":
        compile_cond(ds, d.get("cond"))
        if d.get("of"):
            compile_cond(ds, d["of"])
    elif t in ("duration", "count"):
        compile_measure(ds, d.get("measure"))
        if d.get("agg", "median") not in AGG:
            raise ConditionError(f"Unknown aggregation {d.get('agg')!r}")
        if d.get("of"):
            compile_cond(ds, d["of"])
    else:
        raise ConditionError("KPI type must be share, duration or count")


def _parts(ds: dict[str, Any], d: dict[str, Any]) -> tuple[str, str, str, str]:
    """(value expr, numerator expr, n expr, extra where) for aggregate queries over cases c."""
    of = compile_cond(ds, d["of"]) if d.get("of") else "true"
    if d["type"] == "share":
        cond = compile_cond(ds, d["cond"])
        return (
            f"avg(CASE WHEN {cond} THEN 1.0 ELSE 0.0 END)",
            f"count(*) FILTER (WHERE {cond})",
            "count(*)",
            of,
        )
    m = compile_measure(ds, d["measure"])
    # durations between two steps only count when the second step comes after the first
    x = f"CASE WHEN ({m}) >= 0 THEN ({m}) END" if d["type"] == "duration" else f"({m})"
    agg = AGG[d.get("agg", "median")].format(x=x)
    return agg, f"count({x})", f"count({x})", of


def value(ds: dict[str, Any], d: dict[str, Any], f: dict[str, Any]) -> dict[str, Any]:
    w, p = filters.where(ds, f)
    val, num, n, of = _parts(ds, d)
    with cursor() as cur:
        r = cur.execute(f"SELECT {val}, {num}, {n} FROM {cs(ds['id'])} c WHERE {w} AND {of}", p).fetchone()
    return {"value": _json(r[0]), "numerator": r[1], "n": r[2]}


def values(ds: dict[str, Any], f: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for k in all_kpis(ds):
        try:
            out.append(k | value(ds, k, f))
        except Exception as e:  # noqa: BLE001 - one broken custom KPI must not break the page
            out.append(k | {"value": None, "numerator": 0, "n": 0, "error": str(e)})
    return out


def _group_expr(ds: dict[str, Any], by: str) -> str:
    if by == "month":
        return "strftime(c.start_ts, '%Y-%m')"
    if by in BREAKDOWN_DERIVED or by in ds["meta"].get("case_attributes", []):
        return f"CAST(c.{quote(by)} AS VARCHAR)"
    raise ConditionError(f"Cannot break down by '{by}' (only case-level attributes).")


def breakdown(ds: dict[str, Any], d: dict[str, Any], by: str, f: dict[str, Any], limit: int = 50) -> dict[str, Any]:
    w, p = filters.where(ds, f)
    val, num, n, of = _parts(ds, d)
    g = _group_expr(ds, by)
    with cursor() as cur:
        rows = cur.execute(
            f"""SELECT {g} AS k, {val} AS v, {num} AS num, {n} AS n, count(*) AS cases
                FROM {cs(ds['id'])} c WHERE {w} AND {of} GROUP BY 1""",
            p,
        ).fetchall()
    groups = [{"key": r[0], "value": _json(r[1]), "numerator": r[2], "n": r[3], "cases": r[4]} for r in rows]
    if by in ("month", "sf_semester"):
        groups.sort(key=lambda x: semester_key(x["key"]) if by == "sf_semester" else (x["key"] or ""))
    else:
        better_low = d.get("better") == "lower"
        # worst groups first, so problems are at the top; ties by size
        groups.sort(key=lambda x: (x["value"] is None, -(x["value"] or 0) if better_low else (x["value"] or 0), -x["cases"]))
    total = len(groups)
    return {"by": by, "groups": groups[:limit], "total_groups": total}


def timeseries(ds: dict[str, Any], d: dict[str, Any], period: str, f: dict[str, Any]) -> dict[str, Any]:
    by = "month" if period == "month" else "sf_semester"
    b = breakdown(ds, d, by, f, limit=10_000)
    return {"period": period, "points": b["groups"]}


# ------------------------------------------------------------------ overview

def overview(ds: dict[str, Any], f: dict[str, Any]) -> dict[str, Any]:
    C, E = cs(ds["id"]), ev(ds["id"])
    w, p = filters.where(ds, f)
    complete = filters.complete_sql(ds["id"], ds["settings"], "c")
    with cursor() as cur:
        r = cur.execute(
            f"""SELECT count(*), count(DISTINCT sf_student), coalesce(sum(n_events), 0),
                       median(duration_s), avg(duration_s),
                       avg(CASE WHEN {complete} THEN 1.0 ELSE 0.0 END),
                       min(start_ts), max(end_ts)
                FROM {C} c WHERE {w}""",
            p,
        ).fetchone()
        months = cur.execute(
            f"""SELECT strftime(start_ts, '%Y-%m') k, count(*), count(DISTINCT sf_student)
                FROM {C} c WHERE {w} GROUP BY 1 ORDER BY 1""",
            p,
        ).fetchall()
        sems = cur.execute(
            f"SELECT sf_semester k, count(*), count(DISTINCT sf_student) FROM {C} c WHERE {w} GROUP BY 1",
            p,
        ).fetchall()
        n_acts = cur.execute(f"SELECT count(DISTINCT activity) FROM {E}").fetchone()[0]
    sems = sorted(sems, key=lambda x: semester_key(x[0]))
    issues = []
    for k in all_kpis(ds):
        if not k.get("issue") or k["type"] != "share":
            continue
        try:
            v = value(ds, k, f)
        except Exception:  # noqa: BLE001
            continue
        if v["numerator"]:
            issues.append({"id": k["id"], "name": k["name"], "cond": k["cond"], "cases": v["numerator"], "share": v["value"]})
    issues.sort(key=lambda x: -x["cases"])
    return {
        "tiles": {
            "cases": r[0],
            "students": r[1],
            "events": int(r[2]),
            "median_throughput_s": _json(r[3]),
            "mean_throughput_s": _json(r[4]),
            "completion_rate": _json(r[5]),
            "conformance_rate": conformance.overview_rate(ds, f),
            "activities": n_acts,
            "first": _json(r[6]),
            "last": _json(r[7]),
        },
        "trend": {
            "month": [{"key": m[0], "cases": m[1], "students": m[2]} for m in months],
            "semester": [{"key": s[0], "cases": s[1], "students": s[2]} for s in sems],
        },
        "top_issues": issues,
    }


def breakdown_attributes(ds: dict[str, Any]) -> list[str]:
    meta = ds["meta"]
    skip = {ds["settings"].get("student_attr"), ds["settings"].get("semester_attr")}
    attrs = [a for a in meta.get("case_attributes", []) if a not in skip and a not in meta.get("numeric_attributes", [])]
    return ["sf_student", "sf_semester", "month", *attrs, "last_activity", "variant_id"]
