"""Datasets: one event table (ev_<id>) and one case table (case_<id>) per imported log."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

import pandas as pd

from .db import cursor, quote

STUDENT_PATTERNS = re.compile(r"^(LEARN|BPRO|GBI|UCC)-\d+$", re.I)

DEFAULT_INSTRUCTORS = ["INSTRUCTOR"]


class NotFound(KeyError):
    pass


def ev(ds_id: str) -> str:
    return quote(f"ev_{ds_id}")


def cs(ds_id: str) -> str:
    return quote(f"case_{ds_id}")


def semester_of(ts: pd.Timestamp) -> str | None:
    """German semester: WS runs October–March, SS April–September."""
    if pd.isna(ts):
        return None
    if ts.month >= 10:
        return f"WS {ts.year}/{str(ts.year + 1)[-2:]}"
    if ts.month <= 3:
        return f"WS {ts.year - 1}/{str(ts.year)[-2:]}"
    return f"SS {ts.year}"


def _infer_settings(df: pd.DataFrame, case_attrs: list[str], process: str | None) -> dict[str, Any]:
    cols = set(df.columns)
    student = None
    if "student" in cols:
        student = "student"
    else:
        best = 0.0
        for c in [*case_attrs, "resource"]:
            if c in cols and df[c].dtype != "float64":
                share = df[c].dropna().astype(str).str.match(STUDENT_PATTERNS).mean() if df[c].notna().any() else 0
                if share > best and share > 0.3:
                    best, student = float(share), c
    last = df.sort_values(["case_id", "ts", "src_row"]).groupby("case_id")["activity"].last()
    end_acts = list(last.value_counts().head(1).index)
    return {
        "student_attr": student or "resource",
        "semester_attr": "semester" if "semester" in cols else None,
        "end_activities": end_acts,
        "required_activities": [],
        "instructor_users": DEFAULT_INSTRUCTORS,
        "instructor_attr": "instructor_case" if "instructor_case" in cols else None,
        "exclude_instructor": False,
        "process": process,
    }


def create_dataset(
    df: pd.DataFrame,
    name: str,
    source: str,
    process: str | None = None,
    meta: dict[str, Any] | None = None,
    case_attrs: list[str] | None = None,
    settings: dict[str, Any] | None = None,
    replace_id: str | None = None,
) -> str:
    """Store a standard-schema frame (case_id, activity, ts, resource, document_*, attrs…).

    replace_id: rebuild an existing dataset in place (pipelines); its name, settings, target model and KPIs stay.
    """
    old = get_dataset(replace_id) if replace_id else None
    ds_id = replace_id or uuid.uuid4().hex[:8]
    meta = dict(meta or {})
    df = df.copy()
    if "src_row" not in df.columns:
        df["src_row"] = range(len(df))
    df = df.sort_values(["case_id", "ts", "src_row"], kind="stable").reset_index(drop=True)
    df["eid"] = range(len(df))
    df["event_idx"] = df.groupby("case_id", sort=False).cumcount()

    std = {"case_id", "activity", "ts", "resource", "document_number", "document_type", "src_row", "eid", "event_idx"}
    attrs = [c for c in df.columns if c not in std]
    if case_attrs is None:
        nun = df.groupby("case_id")[attrs].nunique(dropna=True) if attrs else pd.DataFrame()
        case_attrs = [a for a in attrs if (nun[a] <= 1).mean() >= 0.99]
    event_attrs = [a for a in attrs if a not in case_attrs]
    meta["case_attributes"] = case_attrs
    meta["event_attributes"] = event_attrs
    meta["numeric_attributes"] = [a for a in attrs if pd.api.types.is_numeric_dtype(df[a])]
    s = _infer_settings(df, case_attrs, process)
    if settings:
        s.update(settings)
    if old:
        s = old["settings"]

    with cursor() as cur:
        cur.register("df_in", df)
        cur.execute(f"CREATE OR REPLACE TABLE {ev(ds_id)} AS SELECT * FROM df_in ORDER BY case_id, event_idx")
        cur.unregister("df_in")
        _build_case_table(cur, ds_id, case_attrs, s)
        if old:
            cur.execute("UPDATE datasets SET meta = ? WHERE id = ?", [json.dumps(old["meta"] | meta, default=str), ds_id])
        else:
            cur.execute(
                "INSERT INTO datasets (id, name, source, process, meta, settings) VALUES (?, ?, ?, ?, ?, ?)",
                [ds_id, name, source, process, json.dumps(meta, default=str), json.dumps(s)],
            )
    if old:
        from . import conformance, diagnosis

        diagnosis.invalidate(ds_id)
        if conformance.get_model(ds_id):
            conformance.compute(get_dataset(ds_id))
    return ds_id


def _build_case_table(cur, ds_id: str, case_attrs: list[str], settings: dict[str, Any]) -> None:
    attr_sql = "".join(f", arg_min({quote(a)}, CASE WHEN {quote(a)} IS NULL THEN 1 ELSE 0 END) AS {quote(a)}" for a in case_attrs)
    cur.execute(
        f"""
        CREATE OR REPLACE TABLE {cs(ds_id)} AS
        WITH base AS (
            SELECT case_id,
                   min(ts) AS start_ts, max(ts) AS end_ts, count(*) AS n_events,
                   count(DISTINCT activity) AS n_activities,
                   string_agg(activity, ' → ' ORDER BY event_idx) AS variant,
                   arg_max(activity, event_idx) AS last_activity
                   {attr_sql}
            FROM {ev(ds_id)} GROUP BY case_id
        ), vr AS (
            SELECT variant, row_number() OVER (ORDER BY count(*) DESC, min(start_ts)) AS variant_id
            FROM base GROUP BY variant
        )
        SELECT b.*, date_diff('second', b.start_ts, b.end_ts) AS duration_s, vr.variant_id
        FROM base b JOIN vr USING (variant)
        """
    )
    # derived columns that depend on settings
    cols = {r[0] for r in cur.execute(f"DESCRIBE {cs(ds_id)}").fetchall()}
    for col, typ in (("sf_student", "VARCHAR"), ("sf_semester", "VARCHAR"), ("sf_instructor", "BOOLEAN")):
        if col not in cols:
            cur.execute(f"ALTER TABLE {cs(ds_id)} ADD COLUMN {col} {typ}")
    refresh_derived(cur, ds_id, settings)


def refresh_derived(cur, ds_id: str, s: dict[str, Any]) -> None:
    """Recompute student / semester / instructor columns from the dataset settings."""
    C, E = cs(ds_id), ev(ds_id)
    case_cols = {r[0] for r in cur.execute(f"DESCRIBE {C}").fetchall()}
    ev_cols = {r[0] for r in cur.execute(f"DESCRIBE {E}").fetchall()}

    sa = s.get("student_attr") or "resource"
    if sa in case_cols:
        cur.execute(f"UPDATE {C} SET sf_student = CAST({quote(sa)} AS VARCHAR)")
    elif sa in ev_cols:
        # most frequent non-empty value in the case (e.g. the user who did most steps)
        cur.execute(
            f"""UPDATE {C} SET sf_student = t.v FROM (
                  SELECT case_id, mode(CAST({quote(sa)} AS VARCHAR)) AS v FROM {E}
                  WHERE {quote(sa)} IS NOT NULL GROUP BY case_id) t
                WHERE {C}.case_id = t.case_id"""
        )

    sem = s.get("semester_attr")
    if sem and sem in case_cols:
        cur.execute(f"UPDATE {C} SET sf_semester = CAST({quote(sem)} AS VARCHAR)")
    else:
        cur.execute(
            f"""UPDATE {C} SET sf_semester = CASE
                  WHEN month(start_ts) >= 10 THEN 'WS ' || year(start_ts) || '/' || right(CAST(year(start_ts)+1 AS VARCHAR), 2)
                  WHEN month(start_ts) <= 3 THEN 'WS ' || (year(start_ts)-1) || '/' || right(CAST(year(start_ts) AS VARCHAR), 2)
                  ELSE 'SS ' || year(start_ts) END"""
        )

    users = [u.upper() for u in s.get("instructor_users") or []]
    ia = s.get("instructor_attr")
    parts = []
    if ia and ia in case_cols:
        parts.append(f"lower(CAST({quote(ia)} AS VARCHAR)) IN ('yes','y','true','1','x','ja')")
    if users:
        lst = ", ".join("'" + u.replace("'", "''") + "'" for u in users)
        parts.append(f"upper(coalesce(sf_student, '')) IN ({lst})")
        parts.append(f"case_id IN (SELECT DISTINCT case_id FROM {E} WHERE upper(resource) IN ({lst}))")
    cur.execute(f"UPDATE {C} SET sf_instructor = {' OR '.join(parts) if parts else 'false'}")


def list_datasets() -> list[dict[str, Any]]:
    with cursor() as cur:
        rows = cur.execute("SELECT id, name, source, process, created_at, meta, settings FROM datasets ORDER BY created_at DESC").fetchall()
        out = []
        for r in rows:
            n = cur.execute(f"SELECT count(*), (SELECT count(*) FROM {cs(r[0])}) FROM {ev(r[0])}").fetchone()
            out.append(_row(r) | {"events": n[0], "cases": n[1]})
        return out


def _row(r) -> dict[str, Any]:
    return {
        "id": r[0],
        "name": r[1],
        "source": r[2],
        "process": r[3],
        "created_at": str(r[4]),
        "meta": json.loads(r[5]) if r[5] else {},
        "settings": json.loads(r[6]) if r[6] else {},
    }


def get_dataset(ds_id: str) -> dict[str, Any]:
    with cursor() as cur:
        r = cur.execute("SELECT id, name, source, process, created_at, meta, settings FROM datasets WHERE id = ?", [ds_id]).fetchone()
    if not r:
        raise NotFound(ds_id)
    return _row(r)


def delete_dataset(ds_id: str) -> None:
    get_dataset(ds_id)
    with cursor() as cur:
        cur.execute(f"DROP TABLE IF EXISTS {ev(ds_id)}")
        cur.execute(f"DROP TABLE IF EXISTS {cs(ds_id)}")
        cur.execute("DELETE FROM datasets WHERE id = ?", [ds_id])
        cur.execute("DELETE FROM kpis WHERE dataset_id = ?", [ds_id])
    from .conformance import delete_model
    from .feedback import delete_dataset as delete_feedback

    delete_model(ds_id)
    delete_feedback(ds_id)


def update_dataset(ds_id: str, name: str | None = None, settings: dict[str, Any] | None = None) -> dict[str, Any]:
    d = get_dataset(ds_id)
    with cursor() as cur:
        if name:
            cur.execute("UPDATE datasets SET name = ? WHERE id = ?", [name, ds_id])
        if settings is not None:
            s = d["settings"] | settings
            cur.execute("UPDATE datasets SET settings = ? WHERE id = ?", [json.dumps(s), ds_id])
            refresh_derived(cur, ds_id, s)
    d = get_dataset(ds_id)
    if settings is not None:
        from . import conformance

        if conformance.get_model(ds_id):
            conformance.compute(d)  # e.g. the reversal pattern changed
    return d
