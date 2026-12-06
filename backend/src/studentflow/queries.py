"""Read queries for case/event tables and filter options."""

from __future__ import annotations

import math
from typing import Any

from . import filters
from .db import cursor, quote
from .store import cs, ev

CASE_BASE_COLS = ["case_id", "sf_student", "sf_semester", "start_ts", "end_ts", "duration_s", "n_events", "variant_id", "last_activity"]


def _rows(cur, sql: str, params: list[Any]) -> list[dict[str, Any]]:
    res = cur.execute(sql, params)
    cols = [d[0] for d in res.description]
    return [{c: _json(v) for c, v in zip(cols, r)} for r in res.fetchall()]


def _json(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if hasattr(v, "isoformat"):
        return v.isoformat(sep=" ") if hasattr(v, "hour") else v.isoformat()
    return v


def list_cases(
    ds: dict[str, Any], f: dict[str, Any], sort: str = "start_ts", desc: bool = False,
    page: int = 0, size: int = 50, search: str | None = None,
) -> dict[str, Any]:
    C = cs(ds["id"])
    w, p = filters.where(ds, f)
    if search:
        w += " AND (c.case_id ILIKE ? OR coalesce(c.sf_student,'') ILIKE ? OR c.variant ILIKE ?)"
        p += [f"%{search}%"] * 3
    case_attrs = ds["meta"].get("case_attributes", [])
    allowed = set(CASE_BASE_COLS) | set(case_attrs) | {"is_complete", "sf_instructor"}
    sort_col = sort if sort in allowed else "start_ts"
    complete = filters.complete_sql(ds["id"], ds["settings"])
    attr_sel = "".join(f", c.{quote(a)}" for a in case_attrs if a not in ("sf_student", "sf_semester"))
    from .conformance import cf, has_results

    conf = has_results(ds["id"])
    if conf:
        allowed |= {"fitness", "n_dev"}
        sort_col = sort if sort in allowed else "start_ts"
    conf_sel = ", k.fitness, k.n_dev" if conf else ""
    conf_join = f"LEFT JOIN {cf(ds['id'])} k ON k.case_id = c.case_id" if conf else ""
    with cursor() as cur:
        total = cur.execute(f"SELECT count(*) FROM {C} c WHERE {w}", p).fetchone()[0]
        rows = _rows(
            cur,
            f"""SELECT * FROM (
                  SELECT {', '.join('c.' + c for c in CASE_BASE_COLS)}, c.sf_instructor,
                         {complete} AS is_complete {attr_sel} {conf_sel}
                  FROM {C} c {conf_join} WHERE {w}) t
                ORDER BY {quote(sort_col)} {'DESC' if desc else 'ASC'} NULLS LAST, case_id
                LIMIT ? OFFSET ?""",
            p + [size, page * size],
        )
    return {"total": total, "page": page, "size": size, "rows": rows, "attributes": case_attrs, "conformance": conf}


def case_detail(ds: dict[str, Any], case_id: str) -> dict[str, Any] | None:
    C, E = cs(ds["id"]), ev(ds["id"])
    complete = filters.complete_sql(ds["id"], ds["settings"])
    with cursor() as cur:
        head = _rows(cur, f"SELECT c.*, {complete} AS is_complete FROM {C} c WHERE c.case_id = ?", [case_id])
        if not head:
            return None
        events = _rows(cur, f"SELECT * EXCLUDE (src_row) FROM {E} WHERE case_id = ? ORDER BY event_idx", [case_id])
    from .conformance import case_deviations

    return {"case": head[0], "events": events, "conformance": case_deviations(ds, case_id)}


def list_events(ds: dict[str, Any], f: dict[str, Any], page: int = 0, size: int = 100, search: str | None = None) -> dict[str, Any]:
    E = ev(ds["id"])
    sub, p = filters.case_subquery(ds, f)
    w = f"e.case_id IN ({sub})"
    if search:
        w += " AND (e.case_id ILIKE ? OR e.activity ILIKE ? OR coalesce(e.document_number,'') ILIKE ? OR coalesce(e.resource,'') ILIKE ?)"
        p += [f"%{search}%"] * 4
    with cursor() as cur:
        total = cur.execute(f"SELECT count(*) FROM {E} e WHERE {w}", p).fetchone()[0]
        rows = _rows(cur, f"SELECT * EXCLUDE (src_row) FROM {E} e WHERE {w} ORDER BY e.ts, e.eid LIMIT ? OFFSET ?", p + [size, page * size])
    return {"total": total, "page": page, "size": size, "rows": rows}


def filter_options(ds: dict[str, Any]) -> dict[str, Any]:
    """Values for the global filter bar."""
    from .conformance import has_results

    C, E = cs(ds["id"]), ev(ds["id"])
    meta = ds["meta"]
    attrs: dict[str, list[Any]] = {}
    with cursor() as cur:
        acts = [r[0] for r in cur.execute(f"SELECT activity FROM {E} GROUP BY 1 ORDER BY count(*) DESC").fetchall()]
        sems = [r[0] for r in cur.execute(f"SELECT DISTINCT sf_semester FROM {C} WHERE sf_semester IS NOT NULL ORDER BY 1").fetchall()]
        studs = [r[0] for r in cur.execute(f"SELECT DISTINCT sf_student FROM {C} WHERE sf_student IS NOT NULL ORDER BY 1").fetchall()]
        rng = cur.execute(f"SELECT min(start_ts)::DATE, max(start_ts)::DATE FROM {C}").fetchone()
        for a in meta.get("case_attributes", []) + meta.get("event_attributes", []):
            if a in meta.get("numeric_attributes", []):
                continue
            tbl = C if a in meta.get("case_attributes", []) else E
            vals = cur.execute(
                f"SELECT CAST({quote(a)} AS VARCHAR) v, count(*) n FROM {tbl} WHERE {quote(a)} IS NOT NULL GROUP BY 1 ORDER BY n DESC LIMIT 201"
            ).fetchall()
            if 1 < len(vals) <= 200:
                attrs[a] = [v[0] for v in vals]
        variants = cur.execute(f"SELECT variant_id, count(*) FROM {C} GROUP BY 1 ORDER BY 1 LIMIT 500").fetchall()
    return {
        "activities": acts,
        "semesters": sorted(sems, key=semester_key),
        "students": studs,
        "date_min": _json(rng[0]),
        "date_max": _json(rng[1]),
        "attributes": attrs,
        "variants": [{"id": v[0], "cases": v[1]} for v in variants],
        "has_model": has_results(ds["id"]),
    }


def semester_key(label: str) -> tuple:
    """Chronological order: SS 2024 < WS 2024/25 < SS 2025."""
    parts = str(label).split()
    if len(parts) == 2 and parts[0] in ("WS", "SS") and parts[1][:4].isdigit():
        return (int(parts[1][:4]), 1 if parts[0] == "WS" else 0, "")
    return (9999, 9, str(label))


def summary(ds: dict[str, Any], f: dict[str, Any]) -> dict[str, Any]:
    """Small headline numbers, used by the Data page and the filter bar."""
    C, E = cs(ds["id"]), ev(ds["id"])
    w, p = filters.where(ds, f)
    with cursor() as cur:
        r = cur.execute(
            f"""SELECT count(*), count(DISTINCT sf_student), coalesce(sum(n_events),0),
                       (SELECT count(*) FROM {C}), (SELECT count(*) FROM {E})
                FROM {C} c WHERE {w}""",
            p,
        ).fetchone()
    return {"cases": r[0], "students": r[1], "events": int(r[2]), "cases_total": r[3], "events_total": r[4]}
