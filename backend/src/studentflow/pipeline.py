"""Build an event log from raw SAP tables with a YAML process template.

A template (config/pipelines/*.yaml) says which table is the case, how other tables link to it, and which rows
become which activity. It is compiled to DuckDB SQL over the raw tables; time zones, "first/last per document",
"only before activity X" and derived case attributes are applied afterwards in pandas.
See config/pipelines/README.md for the format.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import yaml

from . import config

TEMPLATE_DIRS = (config.CONFIG_DIR / "pipelines", config.DATA_DIR / "pipelines")
USER_TEMPLATE_DIR = config.DATA_DIR / "pipelines"

MACROS = r"""
CREATE OR REPLACE MACRO norm(x) AS nullif(ltrim(trim(CAST(x AS VARCHAR)), '0'), '');
CREATE OR REPLACE MACRO sapdate(x) AS CAST(coalesce(
    try_strptime(trim(CAST(x AS VARCHAR)), '%Y-%m-%d %H:%M:%S'),
    try_strptime(trim(CAST(x AS VARCHAR)), '%Y-%m-%d'),
    try_strptime(trim(CAST(x AS VARCHAR)), '%d.%m.%Y'),
    try_strptime(trim(CAST(x AS VARCHAR)), '%Y%m%d'),
    try_strptime(trim(CAST(x AS VARCHAR)), '%m/%d/%Y')) AS DATE);
CREATE OR REPLACE MACRO num(x) AS (
    CASE WHEN trim(CAST(x AS VARCHAR)) LIKE '%-' THEN -1 ELSE 1 END *
    try_cast(CASE
        WHEN regexp_matches(trim(CAST(x AS VARCHAR)), '^-?[0-9.]*,[0-9]+-?$')
            THEN replace(replace(replace(trim(CAST(x AS VARCHAR)), '.', ''), ',', '.'), '-', '')
        ELSE replace(replace(trim(CAST(x AS VARCHAR)), ',', ''), '-', '') END AS DOUBLE));
CREATE OR REPLACE MACRO title(x) AS array_to_string(
    list_transform(string_split(lower(CAST(x AS VARCHAR)), ' '), lambda w: upper(left(w, 1)) || substr(w, 2)), ' ');
"""


class TemplateError(Exception):
    """A template that cannot be read or run; the message says where and why in plain language."""


# --------------------------------------------------------------------------- templates

def _load_file(p: Path) -> dict[str, Any]:
    try:
        t = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise TemplateError(f"{p.name}: not valid YAML ({e})") from None
    if not isinstance(t, dict):
        raise TemplateError(f"{p.name}: the file must describe one template")
    t.setdefault("id", p.stem)
    t["_file"] = str(p)
    t["_user"] = p.parent == USER_TEMPLATE_DIR
    validate(t)
    return t


def templates() -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for d in TEMPLATE_DIRS:
        if d.exists():
            for p in sorted(d.glob("*.y*ml")):
                try:
                    t = _load_file(p)
                except TemplateError as e:
                    out[p.stem] = {"id": p.stem, "name": {"en": p.stem, "de": p.stem}, "error": str(e), "_file": str(p), "tables": {}}
                    continue
                out[t["id"]] = t
    return list(out.values())


def get_template(tid: str) -> dict[str, Any]:
    for t in templates():
        if t["id"] == tid:
            if t.get("error"):
                raise TemplateError(t["error"])
            return t
    raise TemplateError(f"No template “{tid}”")


def parse_template(text: str) -> dict[str, Any]:
    try:
        t = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise TemplateError(f"Not valid YAML: {e}") from None
    if not isinstance(t, dict):
        raise TemplateError("The file must describe one template")
    validate(t)
    return t


def save_user_template(text: str) -> dict[str, Any]:
    t = parse_template(text)
    tid = str(t.get("id") or "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", tid):
        raise TemplateError("The template needs an `id` of lower-case letters, digits, '-' or '_' (e.g. o2c)")
    USER_TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
    (USER_TEMPLATE_DIR / f"{tid}.yaml").write_text(text, encoding="utf-8")
    return get_template(tid)


def delete_user_template(tid: str) -> None:
    p = USER_TEMPLATE_DIR / f"{tid}.yaml"
    if not p.exists():
        raise TemplateError("Only templates you uploaded can be deleted")
    p.unlink()


def _t(v: Any) -> dict[str, str]:
    if isinstance(v, dict):
        return {"en": str(v.get("en") or v.get("de") or ""), "de": str(v.get("de") or v.get("en") or "")}
    return {"en": str(v or ""), "de": str(v or "")}


def summary(t: dict[str, Any]) -> dict[str, Any]:
    tables = t.get("tables") or {}
    return {
        "id": t["id"], "name": _t(t.get("name") or t["id"]), "description": _t(t.get("description")),
        "process": t.get("process"), "error": t.get("error"), "user": bool(t.get("_user")),
        "tables": [{"name": n, "required": bool((v or {}).get("required")), "label": (v or {}).get("label")} for n, v in tables.items()],
        "activities": [e.get("activity") for e in t.get("events") or []],
    }


_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate(t: dict[str, Any]) -> None:
    def need(cond: bool, msg: str):
        if not cond:
            raise TemplateError(f"Template “{t.get('id', '?')}”: {msg}")

    need(isinstance(t.get("tables"), dict) and t["tables"], "`tables` must list the SAP tables it reads")
    c = t.get("case")
    need(isinstance(c, dict), "`case` is missing")
    need(bool(c.get("from")), "`case.from` must name the table with one row per case")
    need(bool(c.get("id")), "`case.id` must say how the case ID is built, e.g. \"{EBELN}-{EBELP}\"")
    keys = c.get("keys") or {}
    need(isinstance(keys, dict), "`case.keys` must map key names to columns")
    for k in keys:
        need(bool(_KEY.match(str(k))), f"key name “{k}” may only contain letters, digits and _")
    lookups = c.get("lookups") or {}
    names = set(keys)
    for ln, lk in lookups.items():
        need(isinstance(lk, dict) and lk.get("from") and lk.get("match") and lk.get("value"), f"lookup “{ln}” needs from, match and value")
        for _, ref in lk["match"].items():
            need(ref in names, f"lookup “{ln}” matches on “{ref}”, which is not a case key or an earlier lookup")
        names.add(ln)
    evs = t.get("events")
    need(isinstance(evs, list) and evs, "`events` must list at least one activity")
    for i, e in enumerate(evs, 1):
        where = f"event {i} ({e.get('activity', '?')})"
        need(isinstance(e, dict), f"{where} must be a mapping")
        need(bool(e.get("activity")), f"{where} has no `activity`")
        need(bool(e.get("from")), f"{where} has no `from` table")
        need(isinstance(e.get("match"), dict) and e["match"], f"{where} needs `match` (source column → case key)")
        for _, ref in e["match"].items():
            need(ref in names, f"{where} matches on “{ref}”, which is not a case key or lookup ({', '.join(sorted(names))})")
        tm = e.get("time")
        need(isinstance(tm, dict) and (tm.get("date") or tm.get("datetime")), f"{where} needs `time` with `date` (and `time`) or `datetime`")
        if e.get("pick"):
            need(e["pick"].get("keep") in ("first", "last", "all"), f"{where}: pick.keep must be first, last or all")
        if tm.get("time_fallback") is not None:
            need(bool(_FIXED_TIME.fullmatch(str(tm["time_fallback"]))), f"{where}: time_fallback must be a time like \"23:59:58\"")
        if e.get("unless_case_has"):
            earlier = {str(x.get("activity")) for x in evs[: i - 1]}
            need(e["unless_case_has"] in earlier, f"{where}: unless_case_has “{e['unless_case_has']}” must be an activity defined above it")
    for d, spec in (t.get("derived") or {}).items():
        need(isinstance(spec, dict) and any(k in spec for k in ("first", "semester_of", "attribute", "has")), f"derived “{d}” is not understood")
    for s in _all_sql(t):
        need(";" not in s, f"expressions may not contain ';' ({s[:40]}…)")


def _all_sql(t: dict[str, Any]):
    c = t["case"]
    yield str(c.get("where") or "")
    yield from (str(v) for v in (c.get("attributes") or {}).values())
    yield from (str(v) for v in (c.get("keys") or {}).values())
    for lk in (c.get("lookups") or {}).values():
        yield str(lk.get("where") or "")
    for e in t["events"]:
        yield str(e.get("where") or "")
        yield str(e.get("activity"))
        yield str(e.get("document") or "")
    for ch in t.get("checks") or []:
        yield str(ch.get("where") or "")
        yield str(ch.get("expect") or "")


def detect(table_names: list[str]) -> list[dict[str, Any]]:
    """Rank templates by how well the imported tables fit them."""
    have = {n.upper() for n in table_names}
    out = []
    for t in templates():
        if t.get("error"):
            continue
        tabs = t.get("tables") or {}
        req = [n for n, v in tabs.items() if (v or {}).get("required")]
        opt = [n for n in tabs if n not in req]
        miss_req = [n for n in req if n not in have]
        miss_opt = [n for n in opt if n not in have]
        score = (0 if miss_req else 1) * 100 + (len(opt) - len(miss_opt)) / max(len(opt), 1) * 50 + len(set(tabs) & have)
        out.append({**summary(t), "missing_required": miss_req, "missing_optional": miss_opt, "usable": not miss_req, "score": round(score, 1)})
    return sorted(out, key=lambda r: -r["score"])


# --------------------------------------------------------------------------- SQL helpers

def q(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


_PH = re.compile(r"\{([^{}]+)\}")


def tpl_sql(s: Any, case_prefix: str = "__case_") -> str:
    """'{EBELN}-{EBELP}' -> SQL string expression; placeholders are SQL expressions, {case.key} a case key."""
    s = str(s)
    parts, pos = [], 0
    for m in _PH.finditer(s):
        if m.start() > pos:
            parts.append("'" + s[pos:m.start()].replace("'", "''") + "'")
        expr = m.group(1).strip()
        if expr.startswith("case."):
            expr = q(case_prefix + expr[5:])
        elif _KEY.match(expr):
            expr = q(expr)
        parts.append(f"coalesce(CAST(({expr}) AS VARCHAR), '')")
        pos = m.end()
    if pos < len(s):
        parts.append("'" + s[pos:].replace("'", "''") + "'")
    return " || ".join(parts) if parts else "''"


def col_or_expr(v: Any) -> str:
    v = str(v)
    return q(v) if _KEY.match(v) else f"({v})"


@dataclass
class Run:
    template: dict[str, Any]
    con: duckdb.DuckDBPyConnection
    have: set[str]
    columns: dict[str, list[str]]
    warnings: list[str] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)


def _source(run: Run, table: str, joins: list[dict[str, Any]] | None, where: str | None, label: str) -> str:
    """SQL for a table with its lookup joins (first matching row each) and filter."""
    table = table.upper()
    sql = f"SELECT * FROM {q(table)}"
    for j in joins or []:
        jt = str(j["table"]).upper()
        on = j.get("match") or j.get("on") or j.get(True) or {}
        if not on:
            raise TemplateError(f"{label}: join with {jt} needs `match` (column in {jt} → column here)")
        cols = j.get("columns") or {}
        if isinstance(cols, list):
            cols = {c: c for c in cols}
        if jt not in run.have:
            run.warnings.append(f"{label}: table {jt} is not imported, so {', '.join(cols.values())} stay empty")
            sel = ", ".join(f"CAST(NULL AS VARCHAR) AS {q(a)}" for a in cols.values())
            sql = f"SELECT s.*, {sel} FROM ({sql}) s"
            continue
        for c in list(on) + list(cols):
            if c.upper() not in {x.upper() for x in run.columns[jt]}:
                raise TemplateError(f"{label}: table {jt} has no column {c}")
        keys = ", ".join(f"norm({q(c)}) AS __k{i}" for i, c in enumerate(on))
        aggs = ", ".join(f"first({q(c)}) AS {q(a)}" for c, a in cols.items())
        grp = ", ".join(str(i + 1) for i in range(len(on)))
        # right side: a column here, or an SQL expression over them (BKPF-AWKEY = "MBLNR || MJAHR")
        cond = " AND ".join(f"j.__k{i} = norm({_src_ref(src)})" for i, src in enumerate(on.values()))
        sel = ", ".join(f"j.{q(a)}" for a in cols.values())
        sql = f"SELECT s.*, {sel} FROM ({sql}) s LEFT JOIN (SELECT {keys}, {aggs} FROM {q(jt)} GROUP BY {grp}) j ON {cond}"
    if where:
        sql = f"SELECT * FROM ({sql}) WHERE ({where})"
    return sql


def _src_ref(src: Any) -> str:
    return f"s.{q(str(src))}" if _IDENT.fullmatch(str(src)) else f"({src})"


_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _exec(run: Run, sql: str, label: str) -> pd.DataFrame:
    try:
        return run.con.execute(sql).df()
    except duckdb.Error as e:
        msg = str(e).split("\n")[0]
        m = re.search(r'Referenced column "?([^"\s]+)"? not found', msg)
        if m:
            msg = f"column {m.group(1)} does not exist"
        raise TemplateError(f"{label}: {msg}") from None


# --------------------------------------------------------------------------- time

_DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d.%m.%Y", "%Y%m%d", "%m/%d/%Y", "%d.%m.%Y %H:%M:%S")


def parse_dates(s: pd.Series) -> pd.Series:
    s = s.astype("string").str.strip()
    best, n = None, -1
    for f in _DATE_FORMATS:
        p = pd.to_datetime(s, format=f, errors="coerce")
        if p.notna().sum() > n:
            best, n = p, p.notna().sum()
    if n <= 0:
        return pd.to_datetime(s, errors="coerce", format="mixed")
    return best.dt.normalize()


def parse_times(s: pd.Series) -> pd.Series:
    s = s.astype("string").str.strip().str.replace(r"^(\d\d)(\d\d)(\d\d)$", r"\1:\2:\3", regex=True)
    s = s.str.extract(r"(\d{1,2}:\d{2}(?::\d{2})?)$", expand=False)
    return pd.to_timedelta(s.where(s.str.count(":") == 2, s + ":00"), errors="coerce")


def to_zone(ts: pd.Series, zone: str, out_zone: str) -> pd.Series:
    if zone == out_zone or ts.isna().all():
        return ts
    loc = ts.dt.tz_localize(zone, ambiguous=False, nonexistent="shift_forward")
    return loc.dt.tz_convert(out_zone).dt.tz_localize(None)


def _semester(ts: pd.Timestamp, summer_from: str = "04-01", winter_from: str = "10-01") -> str | None:
    """German semesters; boundaries as MM-DD (default: SS April–September, WS October–March)."""
    if pd.isna(ts):
        return None
    md = ts.strftime("%m-%d")
    y = ts.year
    if md >= winter_from:
        return f"WS {y}/{str(y + 1)[2:]}"
    if md < summer_from:
        return f"WS {y - 1}/{str(y)[2:]}"
    return f"SS {y}"


# --------------------------------------------------------------------------- run

def run(template: dict[str, Any], frames: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Build the event log. frames: TABLE -> raw data (strings). Returns events, cases and a report."""
    t = template
    validate(t)
    con = duckdb.connect()
    con.execute(MACROS)
    for n, v in (t.get("tables") or {}).items():  # columns an export may lack: empty instead of an error
        if n in frames and (lacking := [c for c in (v or {}).get("optional_columns", []) if c not in frames[n]]):
            frames = {**frames, n: frames[n].assign(**{c: pd.Series(dtype="string") for c in lacking})}
    for n, df in frames.items():
        con.register(n.upper(), df)
    r = Run(t, con, {n.upper() for n in frames}, {n.upper(): list(df.columns) for n, df in frames.items()})
    sys_zone = t.get("system_timezone") or "Europe/Berlin"
    out_zone = t.get("output_timezone") or sys_zone
    tabs = t.get("tables") or {}
    missing_req = [n for n, v in tabs.items() if (v or {}).get("required") and n.upper() not in r.have]
    if missing_req:
        raise TemplateError(f"Missing required table(s): {', '.join(missing_req)}")

    # ---- cases
    c = t["case"]
    label = f"case table {c['from']}"
    src = _source(r, c["from"], c.get("join"), c.get("where"), label)
    keys = c.get("keys") or {}
    attrs = c.get("attributes") or {}
    sel = [f"{tpl_sql(c['id'])} AS case_id"]
    sel += [f"CAST({col_or_expr(v)} AS VARCHAR) AS {q('__case_' + k)}" for k, v in keys.items()]
    sel += [f"{col_or_expr(v)} AS {q('a__' + k)}" for k, v in attrs.items()]
    if c.get("time"):
        sel += _time_sql(c["time"])
    checks = t.get("checks") or []
    for i, ch in enumerate(checks):
        sel.append(f"CASE WHEN ({ch.get('where') or 'TRUE'}) THEN coalesce(({ch['expect']}), FALSE) END AS {q(f'__check{i}')}")
    cases = _exec(r, f"SELECT {', '.join(sel)} FROM ({src})", label)
    n_rows = len(cases)
    cases = cases.drop_duplicates("case_id")
    cases["__start"] = _parse_time(cases, c["time"], sys_zone, out_zone) if c.get("time") else pd.NaT
    cases = cases.drop(columns=[x for x in ("__d", "__t", "__dt") if x in cases.columns])
    r.steps.append({"kind": "case", "table": c["from"].upper(), "rows": n_rows, "cases": len(cases)})
    con.register("__cases_df", cases)
    con.execute("CREATE TEMP TABLE __cases AS SELECT * FROM __cases_df")
    ctx = {"keys": keys, "lookups": {}, "cases": cases, "sys": sys_zone, "out": out_zone}

    # ---- lookups: (case_id, value)
    lookups: dict[str, str] = ctx["lookups"]
    for ln, lk in (c.get("lookups") or {}).items():
        lt = str(lk["from"]).upper()
        tbl = "__lk_" + ln
        if lt not in r.have:
            r.warnings.append(f"lookup {ln}: table {lt} is not imported")
            con.execute(f"CREATE TEMP TABLE {q(tbl)} (case_id VARCHAR, value VARCHAR)")
            lookups[ln] = tbl
            continue
        lab = f"lookup {ln}"
        s = _source(r, lt, lk.get("join"), lk.get("where"), lab)
        _exec(r, f"CREATE OR REPLACE TEMP TABLE __src AS SELECT *, row_number() OVER () AS __row FROM ({s})", lab)
        pairs = _link(r, lk["match"], lk.get("otherwise"), ctx, lab)
        con.register("__pairs", pairs)
        _exec(r, f"""CREATE TEMP TABLE {q(tbl)} AS SELECT DISTINCT p.case_id, CAST({col_or_expr(lk['value'])} AS VARCHAR) AS value
                    FROM __pairs p JOIN __src s USING (__row) WHERE ({col_or_expr(lk['value'])}) IS NOT NULL""", lab)
        con.unregister("__pairs")
        lookups[ln] = tbl

    # ---- events
    evs = []
    for i, e in enumerate(t["events"], 1):
        label = f"event “{e.get('label') or e['activity']}”"
        if e.get("unless_table") and str(e["unless_table"]).upper() in r.have:
            continue  # an alternative source for exports without that table (e.g. MSEG + BKPF instead of MATDOC)
        tables_needed = [str(e["from"]).upper()]
        if tables_needed[0] not in r.have:
            if e.get("unless_case_has"):
                continue  # an optional fallback source; nothing is lost without it
            if any(str(x.get("unless_table", "")).upper() == tables_needed[0] and str(x["from"]).upper() in r.have for x in t["events"]):
                continue  # another event reads the same activity from an alternative table that is here
            r.warnings.append(f"{label}: table {tables_needed[0]} is not imported, so this activity is left out")
            r.steps.append({"kind": "event", "activity": e["activity"], "table": tables_needed[0], "skipped": True, "events": 0})
            continue
        s = _source(r, e["from"], e.get("join"), e.get("where"), label)
        _exec(r, f"CREATE OR REPLACE TEMP TABLE __src AS SELECT *, row_number() OVER () AS __row FROM ({s})", label)
        n_src = int(_exec(r, "SELECT count(*) AS n FROM __src", label)["n"].iloc[0])
        tm = dict(e["time"])
        src_cols = {c.upper() for c in _exec(r, "SELECT * FROM __src LIMIT 0", label).columns}
        tv = tm.get("time")
        if tm.get("time_fallback") is not None and tv and not _FIXED_TIME.fullmatch(str(tv)) and str(tv).upper() not in src_cols:
            tm["__time_missing"] = True
            r.warnings.append(f"{label}: table {tables_needed[0]} has no column {tv}; times are set to {tm['time_fallback']} and flagged date_only")
        pick = e.get("pick") or {}
        per = [str(x) for x in pick.get("per") or []]
        ea = e.get("attributes") or {}
        sel = _time_sql(tm)
        sel.append(f"{tpl_sql(e['activity'])} AS __activity")
        sel.append(f"CAST({col_or_expr(e['user'])} AS VARCHAR) AS __user" if e.get("user") else "CAST(NULL AS VARCHAR) AS __user")
        sel.append(f"{tpl_sql(e['document'])} AS __doc2" if e.get("document") else "CAST(NULL AS VARCHAR) AS __doc2")
        sel += [f"CAST({col_or_expr(p)} AS VARCHAR) AS {q('__p' + str(j))}" for j, p in enumerate(per)]
        sel += [f"CAST({col_or_expr(e2)} AS VARCHAR) AS {q('__dist' + str(j))}" for j, e2 in enumerate(e.get("distinct") or [])]
        sel += [f"{col_or_expr(v)} AS {q('e__' + k)}" for k, v in ea.items()]
        pairs = _link(r, e["match"], e.get("otherwise"), ctx, label)
        con.register("__pairs", pairs)
        case_cols = "".join(f", c.{q('__case_' + k)}" for k in keys)
        df = _exec(r, f"""SELECT p.case_id AS __case_id{case_cols}, s.__row, {', '.join(sel)}
                          FROM __pairs p JOIN __src s USING (__row) JOIN __cases c ON c.case_id = p.case_id""", label)
        con.unregister("__pairs")
        step = {"kind": "event", "activity": e["activity"], "table": tables_needed[0], "source_rows": n_src, "linked": len(df)}
        if df.empty:
            step["events"] = 0
            r.steps.append(step)
            continue
        df["__ts"] = _parse_time(df, tm, sys_zone, out_zone)
        bad = int(df["__ts"].isna().sum())
        if bad:
            r.warnings.append(f"{label}: {bad} rows without a readable date were skipped")
            df = df[df["__ts"].notna()]
        # pick first/last per document (on source rows, before linking to cases)
        if per and pick.get("keep") in ("first", "last"):
            u = df.drop_duplicates("__row").sort_values(["__ts", "__row"])
            g = u.groupby([f"__p{j}" for j in range(len(per))], dropna=False)
            cnt = g["__row"].transform("size")
            pos = g.cumcount() if pick["keep"] == "first" else g.cumcount(ascending=False)
            ok = (pos == 0) & (cnt >= int(pick.get("min_count") or 1))
            if pick["keep"] == "last" and pick.get("min_count", 1) >= 2:
                ok &= g.cumcount() > 0
            keep_rows = set(u.loc[ok, "__row"])
            df = df[df["__row"].isin(keep_rows)]
        n_dist = e.get("distinct") or []
        if n_dist:
            df = df.sort_values("__ts").drop_duplicates(["__case_id"] + [f"__dist{j}" for j in range(len(n_dist))])
        out = pd.DataFrame({
            "case_id": df["__case_id"].values, "activity": df["__activity"].values, "timestamp": df["__ts"].values,
            "user": df["__user"].values, "document_number": df["__doc2"].values,
            "document_type": e.get("document_type"),
            "__before": e.get("before"), "__def": i,
        })
        for k in ea:
            out[k] = df[f"e__{k}"].values
        if tm.get("date_only"):
            out["date_only"] = "yes"
        elif "__tfb" in df:
            out["date_only"] = np.where(df["__tfb"].fillna(False).astype(bool).values, "yes", None)
        if e.get("unless_case_has"):  # fallback source: only for cases the activity is still missing in
            have = set().union(*[set(x.loc[x["activity"] == e["unless_case_has"], "case_id"]) for x in evs]) if evs else set()
            out = out[~out["case_id"].isin(have)]
            step["fallback_for"] = e["unless_case_has"]
        step["events"] = len(out)
        r.steps.append(step)
        evs.append(out)

    if not evs:
        raise TemplateError("No events: none of the activities found rows that belong to a case")
    E = pd.concat(evs, ignore_index=True)
    E["document_number"] = E["document_number"].replace("", None)
    # only before activity X in the same case (e.g. RFQ collective numbers reused in later attempts)
    if E["__before"].notna().any():
        first = E.groupby(["case_id", "activity"])["timestamp"].min()
        drop = pd.Series(False, index=E.index)
        for act, grp in E[E["__before"].notna()].groupby("__before"):
            lim = grp["case_id"].map(first.xs(act, level="activity") if act in first.index.get_level_values("activity") else pd.Series(dtype="datetime64[ns]"))
            d = lim.notna() & (grp["timestamp"] >= lim)
            drop.loc[grp.index] = d.values
            for st in r.steps:
                if st.get("activity") in set(grp["activity"]):
                    st["dropped_after"] = int(d[grp["activity"] == st["activity"]].sum())
                    st["events"] = st.get("events", 0) - st["dropped_after"]
        E = E[~drop]
    E = E.drop(columns=["__before", "__def"]).sort_values(["case_id", "timestamp"], kind="stable").reset_index(drop=True)

    # ---- case attributes and derived values
    with_events = set(E["case_id"])
    C = cases[cases["case_id"].isin(with_events)].copy()
    C = C.rename(columns={f"a__{k}": k for k in attrs})
    for k in attrs:  # whole numbers read as 5, not 5.0
        col = C.get(k)
        if col is not None and col.dtype.kind == "f" and col.notna().any() and (col.dropna() % 1 == 0).all():
            C[k] = col.astype("Int64")
    acts = E.groupby("case_id")["activity"]
    for d, spec in (t.get("derived") or {}).items():
        if "first" in spec:
            a, b = spec["first"], spec.get("before")
            fa = E[E.activity == a].groupby("case_id").timestamp.min()
            fb = E[E.activity == b].groupby("case_id").timestamp.min()
            v = C["case_id"].map(fa).notna() & ~(C["case_id"].map(fb) <= C["case_id"].map(fa))
            C[d] = v.map({True: "yes", False: "no"})
        elif "has" in spec:
            has = set(E[E.activity == spec["has"]].case_id)
            C[d] = C["case_id"].isin(has).map({True: "yes", False: "no"})
        elif "semester_of" in spec:
            start = E.groupby("case_id").timestamp.min()
            sf, wf = str(spec.get("summer_from", "04-01")), str(spec.get("winter_from", "10-01"))
            C[d] = C["case_id"].map(start).map(lambda x: _semester(x, sf, wf))
        elif "attribute" in spec:
            vals = {str(x) for x in spec.get("in") or []}
            C[d] = C[spec["attribute"]].astype("string").isin(vals).map({True: "yes", False: "no"})
    _ = acts
    check_res = []
    for i, ch in enumerate(checks):
        col = cases[f"__check{i}"]
        applicable = col.notna()
        failed = cases.loc[applicable & (col == False), "case_id"].tolist()  # noqa: E712
        check_res.append({"name": _t(ch.get("name") or ch["expect"]), "checked": int(applicable.sum()), "failed": len(failed), "examples": failed[:10]})
    case_attr_names = [k for k in attrs] + list((t.get("derived") or {}).keys())
    C = C[["case_id"] + [a for a in case_attr_names if a in C.columns]]
    log = E.merge(C, on="case_id", how="left")
    log["timestamp"] = pd.to_datetime(log["timestamp"])

    return {
        "log": log,
        "case_attributes": [a for a in case_attr_names if a in C.columns],
        "event_attributes": [c for c in log.columns if c not in {"case_id", "activity", "timestamp", "user", "document_number", "document_type"} and c not in C.columns],
        "report": {
            "cases": int(log["case_id"].nunique()), "events": len(log), "case_rows": n_rows,
            "cases_without_events": int(len(cases) - len(with_events & set(cases["case_id"]))),
            "activities": log["activity"].value_counts().to_dict(),
            "steps": r.steps, "warnings": r.warnings, "checks": check_res,
        },
    }



_FIXED_TIME = re.compile(r"\d{1,2}:\d{2}(:\d{2})?")


def _time_sql(tm: dict[str, Any]) -> list[str]:
    if tm.get("datetime"):
        return [f"CAST({col_or_expr(tm['datetime'])} AS VARCHAR) AS __dt"]
    out = [f"CAST({col_or_expr(tm['date'])} AS VARCHAR) AS __d"]
    tv = tm.get("time")
    fb = tm.get("time_fallback")
    if tv and _FIXED_TIME.fullmatch(str(tv)):
        out.append(f"'{tv}' AS __t")
    elif tv and tm.get("__time_missing"):  # the export has no such column: every row gets the fallback time
        out += [f"'{fb}' AS __t", "true AS __tfb"]
    elif tv and fb is not None:
        expr = f"nullif(trim(CAST({col_or_expr(tv)} AS VARCHAR)), '')"
        out += [f"coalesce({expr}, '{fb}') AS __t", f"({expr} IS NULL) AS __tfb"]
    elif tv:
        out.append(f"CAST({col_or_expr(tv)} AS VARCHAR) AS __t")
    else:
        out.append("CAST(NULL AS VARCHAR) AS __t")
    return out


def _parse_time(df: pd.DataFrame, tm: dict[str, Any], sys_zone: str, out_zone: str) -> pd.Series:
    if "__dt" in df:
        ts = pd.to_datetime(df["__dt"], errors="coerce", format="mixed")
    else:
        ts = parse_dates(df["__d"])
        if df["__t"].notna().any():
            ts = ts + parse_times(df["__t"]).fillna(pd.Timedelta(0))
    zone = tm.get("zone") or "system"
    zone = "UTC" if str(zone).upper() == "UTC" else (sys_zone if zone == "system" else zone)
    return to_zone(ts, zone, out_zone).reset_index(drop=True).set_axis(df.index)


def _nk(s: pd.Series) -> pd.Series:
    return s.astype("string").str.strip().str.lstrip("0").str.upper()


def _link(r: Run, match: dict[str, str], otherwise: dict[str, Any] | None, ctx: dict[str, Any], label: str) -> pd.DataFrame:
    """(case_id, __row) pairs for the rows of __src: by `match`; rows left over by `otherwise`
    (same key, e.g. the student, and the latest case that started before the row)."""
    anchor, cond = _anchor(match, ctx["keys"], ctx["lookups"])
    pairs = _exec(r, f"SELECT DISTINCT c.case_id, s.__row FROM {anchor} JOIN __src s ON {cond}", label)
    if not otherwise:
        return pairs
    om = otherwise.get("match") or {}
    bad = [k for k in om.values() if k not in ctx["keys"]]
    if bad or not otherwise.get("time"):
        raise TemplateError(f"{label}: `otherwise` needs `match` on case keys and the row's `time`")
    cases = ctx["cases"]
    if cases["__start"].isna().all():
        raise TemplateError(f"{label}: `otherwise` needs `case.time` (when each case started)")
    r.con.register("__pairs_done", pairs)
    cols = ", ".join(f"CAST({_src_expr(sc)} AS VARCHAR) AS __m{i}" for i, sc in enumerate(om))
    rest = _exec(r, f"SELECT __row, {cols}, {', '.join(_time_sql(otherwise['time']))} FROM __src s "
                    f"WHERE __row NOT IN (SELECT __row FROM __pairs_done)", label)
    r.con.unregister("__pairs_done")
    if rest.empty:
        return pairs
    rest["__rts"] = _parse_time(rest, otherwise["time"], ctx["sys"], ctx["out"])
    cs = cases[["case_id", "__start"] + [f"__case_{k}" for k in om.values()]].copy()
    for i, k in enumerate(om.values()):
        rest[f"__m{i}"] = _nk(rest[f"__m{i}"])
        cs[f"__m{i}"] = _nk(cs[f"__case_{k}"])
    m = rest.merge(cs, on=[f"__m{i}" for i in range(len(om))])
    m = m[m["__start"].notna() & m["__rts"].notna() & (m["__start"] <= m["__rts"])]
    m = m.sort_values("__start").drop_duplicates("__row", keep="last")
    extra = m[["case_id", "__row"]]
    r.steps.append({"kind": "fallback", "label": label, "rows": len(rest), "assigned": len(extra)})
    return pd.concat([pairs, extra], ignore_index=True)


def _src_expr(col: str) -> str:
    return f"s.{q(col)}" if _KEY.match(col) else f"({col})"


def _anchor(match: dict[str, str], keys: dict[str, Any], lookups: dict[str, str]) -> tuple[str, str]:
    """FROM clause starting at the cases (plus any lookups used) and the ON condition for the source rows."""
    anchor = "__cases c"
    conds = []
    used = {}
    for src_col, ref in match.items():
        if ref in keys:
            conds.append(f"norm({_src_expr(src_col)}) = norm(c.{q('__case_' + ref)})")
        else:
            if ref not in used:
                alias = f"l{len(used)}"
                used[ref] = alias
                anchor += f" JOIN {q(lookups[ref])} {alias} ON {alias}.case_id = c.case_id"
            conds.append(f"norm({_src_expr(src_col)}) = norm({used[ref]}.value)")
    return anchor, " AND ".join(conds)
