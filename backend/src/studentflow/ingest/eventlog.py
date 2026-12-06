"""Event-log CSV handling: column mapping, attribute levels, data-quality report.

The quality report returns check ids and numbers, not sentences, so the frontend can
show them in English or German.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from .readers import parse_timestamps

ROLES = ("case_id", "activity", "timestamp", "resource", "document_number", "document_type")
REQUIRED = ("case_id", "activity", "timestamp")

_HINTS: dict[str, list[str]] = {
    "case_id": ["case_id", "caseid", "case", "case:concept:name", "_case_key", "case_key", "fall", "vorgang"],
    "activity": ["activity", "activity_name", "concept:name", "event", "aktivität", "aktivitaet", "activity_en"],
    "timestamp": ["timestamp", "time:timestamp", "eventtime", "event_time", "time", "zeitstempel", "datetime", "date"],
    "resource": ["user", "resource", "org:resource", "ernam", "usnam", "user_name", "benutzer"],
    "document_number": ["document_number", "document", "doc_number", "belnr", "docno", "beleg"],
    "document_type": ["document_type", "doc_type", "blart", "belegtyp"],
}

_NUMERIC_NAME = re.compile(r"(qty|quantity|menge|value|wert|price|preis|amount|betrag|usd|eur|netwr|count|anzahl|duration)", re.I)


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_") or "col"


def suggest_mapping(df: pd.DataFrame) -> dict[str, Any]:
    cols = list(df.columns)
    lower = {c: c.strip().lower() for c in cols}
    used: set[str] = set()
    mapping: dict[str, Any] = {}
    for role in ROLES:
        hit = None
        for hint in _HINTS[role]:
            hit = next((c for c in cols if c not in used and lower[c] == hint), None)
            if hit:
                break
        if hit is None and role == "timestamp":
            # first column that parses as dates for >90% of non-empty values
            for c in cols:
                if c in used:
                    continue
                sample = df[c].dropna().head(200)
                if len(sample) and sample.str.contains(r"\d").mean() > 0.9:
                    parsed, _ = parse_timestamps(sample)
                    if parsed.notna().mean() > 0.9 and sample.str.len().min() >= 8:
                        hit = c
                        break
        mapping[role] = hit
        if hit:
            used.add(hit)
    mapping["attributes"] = [c for c in cols if c not in used]
    return mapping


def validate_mapping(df: pd.DataFrame, mapping: dict[str, Any]) -> list[str]:
    errors = []
    for role in REQUIRED:
        col = mapping.get(role)
        if not col:
            errors.append(f"missing_role:{role}")
        elif col not in df.columns:
            errors.append(f"unknown_column:{col}")
    chosen = [mapping.get(r) for r in ROLES if mapping.get(r)]
    if len(chosen) != len(set(chosen)):
        errors.append("column_used_twice")
    return errors


def _is_numeric(name: str, s: pd.Series) -> bool:
    nn = s.dropna()
    if nn.empty:
        return False
    num = pd.to_numeric(nn, errors="coerce")
    if num.notna().mean() < 0.95:
        return False
    if _NUMERIC_NAME.search(name):
        return True
    # integer-looking columns without a numeric-sounding name are probably IDs
    return bool((num.dropna() % 1 != 0).any())


def attribute_profile(df: pd.DataFrame, case_col: str, attributes: list[str]) -> list[dict[str, Any]]:
    """For each attribute: case- or event-level, numeric or text, distinct values, examples."""
    out = []
    grouped = df.groupby(case_col, sort=False)
    for a in attributes:
        s = df[a]
        nun = grouped[a].nunique(dropna=True)
        const_share = float((nun <= 1).mean()) if len(nun) else 1.0
        out.append(
            {
                "column": a,
                "name": norm(a),
                "level": "case" if const_share >= 0.99 else "event",
                "case_constant_share": round(const_share, 4),
                "type": "number" if _is_numeric(a, s) else "text",
                "distinct": int(s.nunique(dropna=True)),
                "missing": int(s.isna().sum()),
                "examples": [str(v) for v in s.dropna().unique()[:5]],
            }
        )
    return out


@dataclass
class Check:
    id: str
    severity: str  # ok | info | warning | error
    count: int = 0
    affected_cases: int = 0
    examples: list[dict[str, Any]] = field(default_factory=list)


def quality_report(df: pd.DataFrame, mapping: dict[str, Any]) -> dict[str, Any]:
    case_c, act_c, ts_c = mapping["case_id"], mapping["activity"], mapping["timestamp"]
    n = len(df)
    ts, ts_format = parse_timestamps(df[ts_c])
    checks: list[Check] = []

    miss_case = df[case_c].isna()
    miss_act = df[act_c].isna()
    miss_ts = df[ts_c].isna()
    bad_ts = df[ts_c].notna() & ts.isna()

    def ex(mask: pd.Series, k: int = 5) -> list[dict[str, Any]]:
        rows = df.loc[mask].head(k)
        return [
            {"row": int(i) + 2, "case_id": r.get(case_c), "activity": r.get(act_c), "timestamp": r.get(ts_c)}
            for i, r in rows.iterrows()
        ]

    def add(cid: str, mask: pd.Series, sev_if_any: str) -> None:
        cnt = int(mask.sum())
        checks.append(
            Check(
                cid,
                sev_if_any if cnt else "ok",
                cnt,
                int(df.loc[mask, case_c].nunique()) if cnt else 0,
                ex(mask) if cnt else [],
            )
        )

    add("missing_case_id", miss_case, "error")
    add("missing_activity", miss_act, "error")
    add("missing_timestamp", miss_ts, "error")
    add("unparseable_timestamp", bad_ts, "error")

    dup_rows = df.duplicated(keep="first")  # identical in every column
    add("duplicate_rows", dup_rows, "warning")

    valid = ~(miss_case | miss_act | ts.isna())
    work = pd.DataFrame({"case": df[case_c], "act": df[act_c], "ts": ts, "row": range(n)})[valid & ~dup_rows]
    dup_ev = work.duplicated(subset=["case", "act", "ts"], keep="first")
    add("duplicate_events", pd.Series(df.index.isin(work.index[dup_ev]), index=df.index), "warning")

    # events listed in the file before an earlier event of the same case
    prev_ts = work.groupby("case", sort=False)["ts"].shift(1)
    ooo = work.index[(work["ts"] < prev_ts).to_numpy()]
    add("out_of_order", pd.Series(df.index.isin(ooo), index=df.index), "info")

    # ties: same case, same timestamp, different activity -> order is ambiguous
    tie = work.duplicated(subset=["case", "ts"], keep=False) & ~work.duplicated(subset=["case", "act", "ts"], keep=False)
    add("same_timestamp", pd.Series(df.index.isin(work.index[tie]), index=df.index), "info")

    t = work["ts"]
    date_only = (t.dt.hour == 0) & (t.dt.minute == 0) & (t.dt.second == 0) | (
        (t.dt.hour == 23) & (t.dt.minute == 59) & (t.dt.second == 59)
    )
    add("date_only", pd.Series(df.index.isin(work.index[date_only]), index=df.index), "info")

    sizes = work.groupby("case").size()
    single = int((sizes == 1).sum())
    checks.append(Check("single_event_cases", "info" if single else "ok", single, single))

    blocking = any(c.severity == "error" and c.count == n for c in checks)
    return {
        "rows": n,
        "events": int(len(work)),  # exact duplicate rows are dropped on import
        "cases": int(work["case"].nunique()),
        "activities": int(work["act"].nunique()),
        "time_from": None if t.empty else str(t.min()),
        "time_to": None if t.empty else str(t.max()),
        "timestamp_format": ts_format,
        "importable": not blocking and len(work) > 0,
        "checks": [c.__dict__ for c in checks],
    }


def to_standard_frame(
    df: pd.DataFrame,
    mapping: dict[str, Any],
    profile: list[dict[str, Any]],
    drop_duplicates: bool = True,
) -> pd.DataFrame:
    """Rename mapped columns to the standard schema, parse types, drop unusable rows."""
    out = pd.DataFrame(
        {
            "case_id": df[mapping["case_id"]].astype("string"),
            "activity": df[mapping["activity"]].astype("string"),
            "ts": parse_timestamps(df[mapping["timestamp"]])[0],
        }
    )
    for role in ("resource", "document_number", "document_type"):
        col = mapping.get(role)
        out[role] = df[col].astype("string") if col else pd.Series(pd.NA, index=df.index, dtype="string")
    reserved = set(out.columns) | {"eid", "event_idx", "src_row"}
    for p in profile:
        name = p["name"]
        if name in reserved:
            name = f"attr_{name}"
            p["name"] = name
        col = df[p["column"]]
        out[name] = pd.to_numeric(col, errors="coerce") if p["type"] == "number" else col.astype("string")
        reserved.add(name)
    out["src_row"] = range(len(out))
    out = out.dropna(subset=["case_id", "activity", "ts"])
    if drop_duplicates:
        out = out.drop_duplicates(subset=[c for c in out.columns if c != "src_row"])
    return out.reset_index(drop=True)
