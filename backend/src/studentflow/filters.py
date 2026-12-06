"""Global filter spec -> SQL WHERE clause on the case table (alias c).

Filter spec (JSON, every key optional):
    from, to          case start date range (YYYY-MM-DD)
    semesters         list of semester labels
    students          list of student values
    variants          list of variant ids
    has / not_has     activities the case must / must not contain
    attrs             {attribute: [values]} (case- or event-level)
    cases             explicit case ids
    edge              [A, B]: case contains A directly followed by B
    instructor        'exclude' | 'only'
    status            'complete' | 'incomplete'
    conformance       'fit' | 'deviating' (needs a target model)
    min_duration_s / max_duration_s
    conds             [{label, cond}] KPI/issue conditions (see conditions.py)
    kpi_of            [{label, cond}] same, used when drilling into a KPI's denominator
"""

from __future__ import annotations

import json
from typing import Any

from .db import quote
from .store import cs, ev


def parse(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        f = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return f if isinstance(f, dict) else {}


def complete_sql(ds_id: str, settings: dict[str, Any], alias: str = "c") -> str:
    """SQL boolean: the case counts as complete under the dataset's settings."""
    E = ev(ds_id)
    ends = settings.get("end_activities") or []
    req = settings.get("required_activities") or []
    parts = []
    if ends:
        lst = ", ".join(_lit(a) for a in ends)
        parts.append(f"EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = {alias}.case_id AND e.activity IN ({lst}))")
    for a in req:
        parts.append(f"EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = {alias}.case_id AND e.activity = {_lit(a)})")
    return "(" + " AND ".join(parts) + ")" if parts else "true"


def _lit(v: Any) -> str:
    return "'" + str(v).replace("'", "''") + "'"


def where(ds: dict[str, Any], f: dict[str, Any], alias: str = "c") -> tuple[str, list[Any]]:
    ds_id = ds["id"]
    E = ev(ds_id)
    a = alias
    clauses: list[str] = []
    params: list[Any] = []
    meta = ds.get("meta", {})
    case_attrs = set(meta.get("case_attributes", []))
    event_attrs = set(meta.get("event_attributes", [])) | {"resource", "document_type"}

    if f.get("from"):
        clauses.append(f"{a}.start_ts >= CAST(? AS TIMESTAMP)")
        params.append(f["from"])
    if f.get("to"):
        clauses.append(f"{a}.start_ts < CAST(? AS DATE) + INTERVAL 1 DAY")
        params.append(f["to"])
    for key, col in (("semesters", "sf_semester"), ("students", "sf_student"), ("variants", "variant_id"), ("cases", "case_id")):
        vals = f.get(key)
        if vals:
            clauses.append(f"{a}.{col} IN ({', '.join('?' for _ in vals)})")
            params.extend(vals)
    for act in f.get("has") or []:
        clauses.append(f"EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = {a}.case_id AND e.activity = ?)")
        params.append(act)
    for act in f.get("not_has") or []:
        clauses.append(f"NOT EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = {a}.case_id AND e.activity = ?)")
        params.append(act)
    for attr, vals in (f.get("attrs") or {}).items():
        if not vals:
            continue
        ph = ", ".join("?" for _ in vals)
        if attr in case_attrs:
            clauses.append(f"CAST({a}.{quote(attr)} AS VARCHAR) IN ({ph})")
        elif attr in event_attrs:
            clauses.append(f"EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = {a}.case_id AND CAST(e.{quote(attr)} AS VARCHAR) IN ({ph}))")
        else:
            continue
        params.extend(str(v) for v in vals)
    edge = f.get("edge")
    if edge and len(edge) == 2:
        clauses.append(
            f"""EXISTS (SELECT 1 FROM {E} e1 JOIN {E} e2 ON e1.case_id = e2.case_id AND e2.event_idx = e1.event_idx + 1
                 WHERE e1.case_id = {a}.case_id AND e1.activity = ? AND e2.activity = ?)"""
        )
        params.extend(edge)
    if f.get("instructor") == "exclude" or (f.get("instructor") is None and ds["settings"].get("exclude_instructor")):
        clauses.append(f"NOT coalesce({a}.sf_instructor, false)")
    elif f.get("instructor") == "only":
        clauses.append(f"coalesce({a}.sf_instructor, false)")
    if f.get("status") in ("complete", "incomplete"):
        expr = complete_sql(ds_id, ds["settings"], a)
        clauses.append(expr if f["status"] == "complete" else f"NOT {expr}")
    if f.get("conformance") in ("fit", "deviating"):
        from .conformance import cf, has_results

        if has_results(ds_id):
            op = "=" if f["conformance"] == "fit" else ">"
            clauses.append(f"{a}.case_id IN (SELECT k.case_id FROM {cf(ds_id)} k WHERE k.n_dev {op} 0)")
    if f.get("min_duration_s") is not None:
        clauses.append(f"{a}.duration_s >= ?")
        params.append(f["min_duration_s"])
    if f.get("max_duration_s") is not None:
        clauses.append(f"{a}.duration_s <= ?")
        params.append(f["max_duration_s"])
    for item in (f.get("conds") or []) + (f.get("kpi_of") or []):
        from .conditions import compile_cond

        cond = item.get("cond") if isinstance(item, dict) else None
        if cond is not None:
            expr = compile_cond(ds, cond)  # written against alias c
            if a != "c":
                expr = f"(SELECT {expr} FROM {cs(ds_id)} c WHERE c.case_id = {a}.case_id)"
            clauses.append(expr)
    return (" AND ".join(clauses) if clauses else "true"), params


def case_subquery(ds: dict[str, Any], f: dict[str, Any]) -> tuple[str, list[Any]]:
    """SELECT case_id FROM the filtered case set, for joining event queries."""
    w, p = where(ds, f)
    return f"SELECT c.case_id FROM {cs(ds['id'])} c WHERE {w}", p
