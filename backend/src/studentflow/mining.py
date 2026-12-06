"""Discovery: directly-follows graph (frequency + performance), happy path, variants.

Everything is one SQL pass over the filtered events, so a filter change stays well
under a second at 100k events.
"""

from __future__ import annotations

from typing import Any

from . import filters
from .db import cursor
from .queries import _rows
from .store import cs, ev

START, END = "__start__", "__end__"


def _kept_activities(cur, E: str, sub: str, p: list[Any], act_pct: float) -> tuple[list[dict[str, Any]], set[str]]:
    """Activities sorted by frequency; keep the most frequent until act_pct of events are covered."""
    rows = cur.execute(
        f"""SELECT activity, count(*) n, count(DISTINCT case_id) c FROM {E}
            WHERE case_id IN ({sub}) GROUP BY 1 ORDER BY n DESC, activity""",
        p,
    ).fetchall()
    total = sum(r[1] for r in rows) or 1
    kept: set[str] = set()
    cum = 0
    out = []
    for i, (a, n, c) in enumerate(rows):
        keep = i < 2 or cum / total < act_pct - 1e-9
        if keep:
            kept.add(a)
            cum += n
        out.append({"activity": a, "events": n, "cases": c, "kept": keep})
    return out, kept


def dfg(ds: dict[str, Any], f: dict[str, Any], act_pct: float = 1.0) -> dict[str, Any]:
    """Directly-follows graph over the filtered cases, projected onto the kept activities.

    Hidden activities are removed before edges are computed, so A -> (hidden B) -> C shows as A -> C.
    """
    E = ev(ds["id"])
    sub, p = filters.case_subquery(ds, f)
    act_pct = min(max(act_pct, 0.0), 1.0)
    with cursor() as cur:
        acts, kept = _kept_activities(cur, E, sub, p, act_pct)
        if not kept:
            return {"activities": [], "nodes": [], "edges": [], "happy_path": [], "cases": 0}
        kept_list = sorted(kept)
        ph = ", ".join("?" for _ in kept_list)
        base = f"""
            WITH fe AS (
                SELECT case_id, activity, ts, event_idx FROM {E}
                WHERE case_id IN ({sub}) AND activity IN ({ph})
            ), seq AS (
                SELECT case_id, activity, ts,
                       lag(activity)  OVER w AS prv,
                       lead(activity) OVER w AS nxt,
                       lead(ts)       OVER w AS nts
                FROM fe WINDOW w AS (PARTITION BY case_id ORDER BY event_idx)
            )"""
        params = p + kept_list
        nodes = _rows(
            cur,
            base + """
            SELECT activity AS id, count(*) AS events, count(DISTINCT case_id) AS cases,
                   count(*) FILTER (WHERE prv IS NULL) AS starts,
                   count(*) FILTER (WHERE nxt IS NULL) AS ends
            FROM seq GROUP BY 1 ORDER BY events DESC""",
            params,
        )
        edges = _rows(
            cur,
            base + """
            SELECT activity AS source, nxt AS target, count(*) AS count, count(DISTINCT case_id) AS cases,
                   median(epoch(nts) - epoch(ts)) AS median_s, avg(epoch(nts) - epoch(ts)) AS mean_s
            FROM seq WHERE nxt IS NOT NULL GROUP BY 1, 2 ORDER BY count DESC""",
            params,
        )
        n_cases = cur.execute(f"SELECT count(*) FROM ({sub})", p).fetchone()[0]
        happy = _happy_path(cur, ds, sub, p, kept_list)
    for n in nodes:
        if n["starts"]:
            edges.append({"source": START, "target": n["id"], "count": n["starts"], "cases": n["starts"], "median_s": None, "mean_s": None})
        if n["ends"]:
            edges.append({"source": n["id"], "target": END, "count": n["ends"], "cases": n["ends"], "median_s": None, "mean_s": None})
    return {"activities": acts, "nodes": nodes, "edges": edges, "happy_path": happy, "cases": n_cases}


def _happy_path(cur, ds: dict[str, Any], sub: str, p: list[Any], kept: list[str]) -> list[str]:
    """Most frequent sequence after collapsing repeats (RFQ, RFQ, RFQ -> RFQ), each activity once.

    Prefers complete, non-instructor cases; falls back to all filtered cases.
    """
    E, C = ev(ds["id"]), cs(ds["id"])
    ph = ", ".join("?" for _ in kept)
    complete = filters.complete_sql(ds["id"], ds["settings"], "c")
    for extra in (f"AND {complete} AND NOT coalesce(c.sf_instructor, false)", ""):
        r = cur.execute(
            f"""
            WITH fe AS (
                SELECT e.case_id, e.activity, e.event_idx,
                       lag(e.activity) OVER (PARTITION BY e.case_id ORDER BY e.event_idx) AS prv
                FROM {E} e JOIN {C} c ON c.case_id = e.case_id
                WHERE e.case_id IN ({sub}) AND e.activity IN ({ph}) {extra}
            ), v AS (
                SELECT case_id, string_agg(activity, '\x1f' ORDER BY event_idx) AS seq
                FROM fe WHERE prv IS NULL OR prv <> activity GROUP BY 1
            )
            SELECT seq FROM v GROUP BY seq ORDER BY count(*) DESC, length(seq) LIMIT 1""",
            p + kept,
        ).fetchone()
        if r:
            # each activity once, in order of first occurrence: the loop GR -> invoice -> GR
            # (partial deliveries) is still drawn in the map, but the happy path stays a simple path
            return list(dict.fromkeys(r[0].split("\x1f")))
    return []


def variants(ds: dict[str, Any], f: dict[str, Any], limit: int = 200) -> dict[str, Any]:
    C = cs(ds["id"])
    w, p = filters.where(ds, f)
    complete = filters.complete_sql(ds["id"], ds["settings"], "c")
    with cursor() as cur:
        total = cur.execute(f"SELECT count(*), count(DISTINCT variant_id) FROM {C} c WHERE {w}", p).fetchone()
        rows = _rows(
            cur,
            f"""SELECT variant_id AS id, any_value(variant) AS variant, count(*) AS cases,
                       median(duration_s) AS median_s, avg(duration_s) AS mean_s, any_value(n_events) AS events,
                       count(DISTINCT sf_student) AS students,
                       avg(CASE WHEN {complete} THEN 1.0 ELSE 0.0 END) AS complete_share
                FROM {C} c WHERE {w} GROUP BY variant_id ORDER BY cases DESC, variant_id LIMIT ?""",
            p + [limit],
        )
    n = total[0] or 1
    cum = 0
    for r in rows:
        r["activities"] = r.pop("variant").split(" → ")
        r["share"] = r["cases"] / n
        cum += r["cases"]
        r["cumulative_share"] = cum / n
    return {"cases": total[0], "variant_count": total[1], "variants": rows}
