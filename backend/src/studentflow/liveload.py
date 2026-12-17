"""Live loads: read a template's tables from SAP (or a folder) with the template's filters, keep them as a raw set,
and rebuild the event log. Delta runs read only new rows; a full reload reads everything again.

Per template, `source.tables` says for each table: key, fields, filter (`where`, or `where_from: {FIELD: TABLE.FIELD}`
for rows that belong to rows already read) and optionally `delta: {fields: [DATE, TIME], tz}`. Tables are read in
dependency order. A table with neither filter is refused: nothing is ever read unfiltered. `reread: true` reads a table
without delta fields again on every run; `optional: true` lets the load go on when the table cannot be read.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from . import config, connectors, pipeline, rawsets, store
from .db import cursor, quote

log = logging.getLogger("studentflow.sap")
KEYRING_SERVICE = "studentflow-sap"
DEFAULT_SCHEDULE = {"enabled": False, "interval_min": 15, "days": [0, 1, 2, 3, 4], "from": "07:00", "to": "20:00",
                    "weekly_full": {"enabled": False, "day": 6, "time": "03:00"}}
_locks: dict[str, threading.Lock] = {}


def schema(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS sap_connections (
        id VARCHAR PRIMARY KEY, name VARCHAR, kind VARCHAR, params JSON, templates JSON, schedule JSON,
        overlap_days INTEGER DEFAULT 1, state JSON)""")
    con.execute("""CREATE TABLE IF NOT EXISTS sap_hwm (
        conn VARCHAR, template VARCHAR, tbl VARCHAR, value VARCHAR, tz VARCHAR, PRIMARY KEY (conn, template, tbl))""")
    con.execute("""CREATE TABLE IF NOT EXISTS sap_runs (
        id VARCHAR PRIMARY KEY, conn VARCHAR, template VARCHAR, kind VARCHAR, started TIMESTAMP, ended TIMESTAMP,
        status VARCHAR, rows JSON, diff JSON, error VARCHAR)""")


class LoadError(Exception):
    pass


# --------------------------------------------------------------------------- template source blocks


def source(t: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The template's source tables in dependency order, validated."""
    tables = ((t.get("source") or {}).get("tables")) or {}
    if not tables:
        raise LoadError(f"Template {t.get('id')} has no `source` block, so it cannot be loaded from SAP.")
    for name, s in tables.items():
        if not s.get("key") or not s.get("fields"):
            raise LoadError(f"{t['id']}: source table {name} needs `key` and `fields`")
        wf = s.get("where_from") or {}
        if not s.get("where") and not wf:
            raise LoadError(f"{t['id']}: table {name} has no filter (`where` or `where_from`); refusing to read it unfiltered")
        if len(wf) > 1:
            raise LoadError(f"{t['id']}: table {name}: one `where_from` mapping per table")
        for ref in wf.values():
            if "." not in str(ref) or str(ref).split(".")[0] not in tables:
                raise LoadError(f"{t['id']}: table {name}: where_from “{ref}” must name TABLE.FIELD of another source table")
    order: list[str] = []
    seen: set[str] = set()

    def visit(n: str, path: tuple[str, ...]) -> None:
        if n in seen:
            return
        if n in path:
            raise LoadError(f"{t['id']}: where_from forms a loop ({' → '.join((*path, n))})")
        for ref in (tables[n].get("where_from") or {}).values():
            visit(str(ref).split(".")[0], (*path, n))
        seen.add(n)
        order.append(n)

    for n in tables:
        visit(n, ())
    return {n: tables[n] for n in order}


def _parent(s: dict[str, Any]) -> tuple[str, str, str] | None:
    """(this table's field, parent table, parent field) of `where_from`."""
    for f, ref in (s.get("where_from") or {}).items():
        p, pf = str(ref).split(".", 1)
        return f, p, pf
    return None


def _vals(df: pd.DataFrame | None, col: str) -> set[str]:
    if df is None or col not in df.columns:
        return set()
    return {str(v).strip() for v in df[col].dropna() if str(v).strip()}


def upsert(old: pd.DataFrame | None, new: pd.DataFrame, key: list[str]) -> pd.DataFrame:
    """Rows of `new` replace rows of `old` with the same key; overlap windows never create duplicates."""
    new = new.drop_duplicates(subset=key, keep="last")
    if old is None or old.empty:
        return new.reset_index(drop=True)
    k_old = old[key].astype("string").fillna("").agg("\x1f".join, axis=1)
    k_new = set(new[key].astype("string").fillna("").agg("\x1f".join, axis=1))
    return pd.concat([old[~k_old.isin(k_new)], new], ignore_index=True)


def _since(connector: Any, field: str, d: date) -> str:
    if isinstance(connector, connectors.FrameConnector):
        # exports carry dates as text in several formats
        fmts = ["%Y%m%d", "%Y-%m-%d", "%m/%d/%Y", "%d.%m.%Y"]
        parsed = ", ".join(f"try_strptime(CAST({field} AS VARCHAR), '{f}')" for f in fmts)
        return f"CAST(coalesce({parsed}) AS DATE) >= DATE '{d.isoformat()}'"
    return f"{field} >= '{d.strftime('%Y%m%d')}'"


def hwm_of(df: pd.DataFrame | None, s: dict[str, Any]) -> str | None:
    """Highest date (+ time) in the table's delta fields, in the field's own time zone."""
    fields = (s.get("delta") or {}).get("fields") or []
    if df is None or df.empty or not fields or fields[0] not in df.columns:
        return None
    d = pipeline.parse_dates(df[fields[0]])
    if d.notna().sum() == 0:
        return None
    if len(fields) > 1 and fields[1] in df.columns:
        d = d + pipeline.parse_times(df[fields[1]]).fillna(pd.Timedelta(0))
    return d.max().strftime("%Y-%m-%d %H:%M:%S")


def extract(connector: Any, t: dict[str, Any], current: dict[str, pd.DataFrame] | None, hwm: dict[str, str],
            overlap_days: int = 1, chunk_size: int = 10_000, denied: dict[str, str] | None = None) -> tuple[dict[str, pd.DataFrame], dict[str, int]]:
    """Read the template's tables. With `current` (the tables loaded so far) and high-water marks, read only what is
    new or changed and merge it in; without them, read everything (full reload). Returns tables and rows read.
    Optional tables that cannot be read are left out and noted in `denied` (table -> reason)."""
    src = source(t)
    full = current is None
    denied = {} if denied is None else denied
    if not full:  # a table loaded before the template asked for more fields is read again in full
        current = {k: v for k, v in current.items() if k not in src or {*src[k]["key"], *src[k]["fields"]} <= set(v.columns)}
    merged: dict[str, pd.DataFrame] = {} if full else {k: v for k, v in current.items()}
    prior = {} if full else dict(current)
    read_rows: dict[str, int] = {}
    fresh: dict[str, pd.DataFrame] = {}

    def read(table: str, conds: list[str]) -> pd.DataFrame:
        s = src[table]
        out = [c for c in connector.read_table(table, list(s["fields"]), conds, list(s["key"]), chunk_size)]
        df = pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=list(dict.fromkeys([*s["key"], *s["fields"]])))
        read_rows[table] = read_rows.get(table, 0) + len(df)
        return df

    def read_in(table: str, field: str, values: set[str], extra: list[str]) -> pd.DataFrame:
        base = list(src[table].get("where") or [])
        parts = [read(table, base + extra + [c]) for c in connectors.in_conditions(field, sorted(values))]
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()

    def since(table: str) -> list[str]:
        s = src[table]
        f = (s.get("delta") or {}).get("fields") or []
        if full or table not in prior or not f or not hwm.get(table):
            return []
        d = datetime.strptime(hwm[table][:10], "%Y-%m-%d").date() - timedelta(days=overlap_days)
        return [_since(connector, f[0], d)]

    def load(table: str, s: dict[str, Any]) -> pd.DataFrame:
        par = _parent(s)
        delta = bool((s.get("delta") or {}).get("fields"))
        if par is None:  # a non-delta anchor is cheap to read again: there is nothing to compare it with
            return read(table, list(s.get("where") or []) + since(table))
        f, p, pf = par
        all_vals = _vals(merged.get(p), pf)
        new_vals = all_vals - _vals(prior.get(p), pf) | _vals(fresh.get(p), pf)
        if full or table not in prior or s.get("reread"):
            return read_in(table, f, all_vals, [])
        if delta:
            # changes since the last run for every known document, plus everything of documents new in this run
            parts = [x for x in (read_in(table, f, all_vals, since(table)), read_in(table, f, new_vals, [])) if not x.empty]
            return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
        return read_in(table, f, new_vals, [])

    for table, s in src.items():
        try:
            df = load(table, s)
        except connectors.ConnectorError as e:
            if not s.get("optional") or e.kind not in ("authorization", "data"):
                raise
            denied[table] = str(e)
            merged.pop(table, None)  # so that it is read in full once access is there
            continue
        if not df.empty:
            merged[table] = upsert(merged.get(table), df, list(s["key"]))
            fresh[table] = df
        elif table not in merged:
            merged[table] = pd.DataFrame(columns=list(dict.fromkeys([*s["key"], *s["fields"]])))

    if not full:
        # changes to old documents: a new change document / history row re-reads its parent and the parent's
        # dependants without delta fields (e.g. a deletion flag set on an old PO)
        for table, s in src.items():
            par = _parent(s)
            if par is None or not (s.get("delta") or {}).get("fields") or table not in fresh:
                continue
            f, p, pf = par
            touched = _vals(fresh[table], f) - _vals(fresh.get(p), pf)
            if not touched:
                continue
            again = read_in(p, pf, touched, [])
            if again.empty:
                continue
            merged[p] = upsert(merged.get(p), again, list(src[p]["key"]))
            for d, ds in src.items():
                dp = _parent(ds)
                if dp and dp[1] == p and d not in denied and not (ds.get("delta") or {}).get("fields"):
                    more = read_in(d, dp[0], _vals(again, dp[2]), [])
                    if not more.empty:
                        merged[d] = upsert(merged.get(d), more, list(ds["key"]))
    return merged, read_rows


# --------------------------------------------------------------------------- connections


def _row(r) -> dict[str, Any]:
    c = {"id": r[0], "name": r[1], "kind": r[2], "params": json.loads(r[3] or "{}"), "templates": json.loads(r[4] or "[]"),
         "schedule": DEFAULT_SCHEDULE | json.loads(r[5] or "{}"), "overlap_days": r[6], "state": json.loads(r[7] or "{}")}
    return c


def connections() -> list[dict[str, Any]]:
    with cursor() as cur:
        rows = cur.execute("SELECT id, name, kind, params, templates, schedule, overlap_days, state FROM sap_connections ORDER BY name").fetchall()
    return [_row(r) for r in rows]


def get(cid: str) -> dict[str, Any]:
    with cursor() as cur:
        r = cur.execute("SELECT id, name, kind, params, templates, schedule, overlap_days, state FROM sap_connections WHERE id = ?", [cid]).fetchone()
    if not r:
        raise KeyError(cid)
    return _row(r)


PARAM_KEYS = ("ashost", "sysnr", "client", "user", "lang", "saprouter", "folder", "https_port", "hana_host", "hana_port", "schema")
REQUIRED = {"rfc": ("ashost", "sysnr", "client", "user"), "soap": ("ashost", "https_port", "client", "user"),
            "hana": ("hana_host", "hana_port", "schema", "client", "user"), "folder": ("folder",)}


def save(c: dict[str, Any], cid: str | None = None) -> dict[str, Any]:
    kind = c.get("kind") or "rfc"
    if kind not in REQUIRED:
        raise LoadError("kind must be one of " + ", ".join(REQUIRED))
    params = {k: str(v).strip() for k, v in (c.get("params") or {}).items() if k in PARAM_KEYS and v not in (None, "")}
    miss = [k for k in REQUIRED[kind] if not params.get(k)]
    if miss:
        raise LoadError("Missing: " + ", ".join(miss))
    known = {x["id"] for x in pipeline.templates() if not x.get("error")}
    tids = [x for x in c.get("templates") or [] if x in known]
    sched = DEFAULT_SCHEDULE | (c.get("schedule") or {})
    sched["interval_min"] = max(1, int(sched.get("interval_min") or 15))
    cid = cid or uuid.uuid4().hex[:8]
    with cursor() as cur:
        old = cur.execute("SELECT state FROM sap_connections WHERE id = ?", [cid]).fetchone()
        state = old[0] if old else "{}"
        cur.execute("DELETE FROM sap_connections WHERE id = ?", [cid])
        cur.execute("INSERT INTO sap_connections VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [cid, c.get("name") or params.get("client") or params.get("folder"), kind, json.dumps(params), json.dumps(tids),
                     json.dumps(sched), int(c.get("overlap_days") or 1), state])
    if c.get("password"):
        set_password(cid, str(c["password"]))
    _reschedule()
    return get(cid)


def delete(cid: str) -> None:
    with cursor() as cur:
        cur.execute("DELETE FROM sap_connections WHERE id = ?", [cid])
        cur.execute("DELETE FROM sap_hwm WHERE conn = ?", [cid])
    try:
        import keyring

        keyring.delete_password(KEYRING_SERVICE, cid)
    except Exception:  # noqa: BLE001 - no keyring or nothing stored
        pass
    _reschedule()


def _set_state(cid: str, state: dict[str, Any]) -> None:
    with cursor() as cur:
        cur.execute("UPDATE sap_connections SET state = ? WHERE id = ?", [json.dumps(state, default=str), cid])


# --------------------------------------------------------------------------- passwords: OS keyring, else environment / .env


def set_password(cid: str, pw: str) -> None:
    try:
        import keyring

        keyring.set_password(KEYRING_SERVICE, cid, pw)
    except Exception as e:  # noqa: BLE001
        raise LoadError(f"The password could not be stored in the system keyring ({type(e).__name__}). "
                        f"Put it in .env as SF_SAP_{cid.upper()}_PASSWD instead.") from None


def _env_password(cid: str) -> str | None:
    """SF_SAP_<ID>_PASSWD for this connection, else SAP_PASSWORD (the one shared by all connections): from the
    environment or the repo's .env (git-ignored)."""
    names = [f"SF_SAP_{cid.upper()}_PASSWD", "SAP_PASSWORD"]
    env = config.ROOT / ".env"
    found: dict[str, str] = {}
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() in names and v.strip():
                found[k.strip()] = v.strip().strip('"').strip("'")
    for n in names:
        if os.environ.get(n) or found.get(n):
            return os.environ.get(n) or found[n]
    return None


def password(cid: str) -> str | None:
    try:
        import keyring

        pw = keyring.get_password(KEYRING_SERVICE, cid)
        if pw:
            return pw
    except Exception:  # noqa: BLE001
        pass
    return _env_password(cid)


def connector_for(c: dict[str, Any]) -> Any:
    if c["kind"] == "folder":
        return connectors.FolderConnector(c["params"]["folder"])
    if c["kind"] == "soap":
        return connectors.SoapConnector(c["params"], password(c["id"]))
    if c["kind"] == "hana":
        tables = {tb for tid in c["templates"] for tb in source(pipeline.get_template(tid))}
        return connectors.HanaConnector(c["params"], password(c["id"]), tables)
    return connectors.RfcConnector(c["params"], password(c["id"]))


# --------------------------------------------------------------------------- runs


def _raw_id(cid: str, tid: str) -> str:
    return f"live_{cid}_{tid}"


def _current(cid: str, t: dict[str, Any]) -> dict[str, pd.DataFrame] | None:
    rid = _raw_id(cid, t["id"])
    try:
        rawsets.get(rid)
    except Exception:  # noqa: BLE001 - never loaded
        return None
    fr = rawsets.frames(rid)
    return fr if fr else None


def denied_tables(raw_id: str) -> dict[str, str]:
    """Optional tables the last load of this live raw set could not read (table -> reason)."""
    return next((s.get("denied") or {} for c in connections() for tid, s in c["state"].items() if _raw_id(c["id"], tid) == raw_id), {})


def _hwms(cid: str, tid: str) -> dict[str, str]:
    with cursor() as cur:
        return {r[0]: r[1] for r in cur.execute("SELECT tbl, value FROM sap_hwm WHERE conn = ? AND template = ?", [cid, tid]).fetchall()}


def _write(cid: str, c: dict[str, Any], t: dict[str, Any], tables: dict[str, pd.DataFrame]) -> None:
    rid = _raw_id(cid, t["id"])
    name = f"SAP {c['params'].get('client') or c['name']} · {pipeline._t(t.get('name'))['en']}"
    src = source(t)
    with cursor() as cur:
        cur.execute("BEGIN")
        try:
            old = cur.execute("SELECT tables FROM rawsets WHERE id = ?", [rid]).fetchall()
            for e in json.loads(old[0][0] or "[]") if old else []:
                if e["name"] not in tables:
                    cur.execute(f"DROP TABLE IF EXISTS {quote(rawsets._tbl(rid, e['name']))}")
            if not old:
                cur.execute("INSERT INTO rawsets (id, name, tables) VALUES (?, ?, '[]')", [rid, name])
            entries = []
            for tb, df in tables.items():
                cur.register("raw_in", df.astype("string"))
                cur.execute(f"CREATE OR REPLACE TABLE {quote(rawsets._tbl(rid, tb))} AS SELECT * FROM raw_in")
                cur.unregister("raw_in")
                entries.append({"name": tb, "file": "SAP", "rows": len(df), "columns": list(df.columns), "labels_mapped": 0})
            cur.execute("UPDATE rawsets SET tables = ? WHERE id = ?", [json.dumps(entries), rid])
            for tb, s in src.items():
                h = hwm_of(tables.get(tb), s)
                if h:
                    cur.execute("INSERT OR REPLACE INTO sap_hwm VALUES (?, ?, ?, ?, ?)",
                                [cid, t["id"], tb, h, (s.get("delta") or {}).get("tz") or "system"])
            cur.execute("COMMIT")
        except Exception:
            cur.execute("ROLLBACK")
            raise


def _record(rid: str, cid: str, tid: str, kind: str, started: datetime, status: str, rows: dict[str, int] | None = None,
            diff: dict[str, Any] | None = None, error: str | None = None) -> None:
    with cursor() as cur:
        cur.execute("INSERT OR REPLACE INTO sap_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [rid, cid, tid, kind, started, datetime.now(), status, json.dumps(rows or {}), json.dumps(diff or {}), error])
        # keep the last 50 runs per connection
        cur.execute("""DELETE FROM sap_runs WHERE conn = ? AND id NOT IN (
            SELECT id FROM sap_runs WHERE conn = ? ORDER BY started DESC LIMIT 50)""", [cid, cid])


def run(cid: str, full: bool = False, templates: list[str] | None = None) -> list[dict[str, Any]]:
    """One run for a connection: per template extract -> raw tables -> rebuild the event log. Only one run per
    connection at a time; a second one is skipped. A failed run leaves the previous event log in place."""
    lock = _locks.setdefault(cid, threading.Lock())
    if not lock.acquire(blocking=False):
        log.info("SAP connection %s: previous run still going, skipped", cid)
        return [{"status": "skipped"}]
    try:
        c = get(cid)
        out = []
        try:
            connector = connector_for(c)
        except connectors.ConnectorError as e:  # folder gone, SDK missing: a failed run, old data stays
            for tid in templates or c["templates"]:
                _record(uuid.uuid4().hex[:10], cid, tid, "full" if full else "delta", datetime.now(), "failed", error=str(e))
            log.warning("SAP %s run failed: %s", cid, e.kind)
            return [{"template": tid, "status": "failed", "error": str(e)} for tid in templates or c["templates"]]
        for tid in templates or c["templates"]:
            out.append(_run_one(c, connector, tid, full))
        return out
    finally:
        lock.release()


def _run_one(c: dict[str, Any], connector: Any, tid: str, full: bool) -> dict[str, Any]:
    cid, rid, started = c["id"], uuid.uuid4().hex[:10], datetime.now()
    kind = "full" if full else "delta"
    try:
        t = pipeline.get_template(tid)
        cur = None if full else _current(cid, t)
        kind = "full" if cur is None else "delta"
        denied: dict[str, str] = {}
        tables, rows = extract(connector, t, cur, _hwms(cid, tid), int(c.get("overlap_days") or 1), denied=denied)
        diff = {}
        if kind == "full":
            before = _current(cid, t) or {}
            diff = {tb: {"before": len(before[tb]) if tb in before else None, "after": len(df)} for tb, df in tables.items()}
        pipeline.run(t, tables)  # build in memory first: a template error must not replace anything
        _write(cid, c, t, tables)
        as_of = datetime.now().isoformat(timespec="seconds")
        live = {"live": {"connection": c["name"], "client": c["params"].get("client"), "as_of": as_of}}
        state = c.get("state") or {}
        ds_id = (state.get(tid) or {}).get("dataset_id")
        try:
            store.get_dataset(ds_id) if ds_id else None
        except Exception:  # noqa: BLE001 - deleted meanwhile
            ds_id = None
        res = rawsets.build(_raw_id(cid, tid), t, replace_id=ds_id, meta_extra=live) if ds_id else \
            rawsets.build(_raw_id(cid, tid), t, meta_extra=live)
        state[tid] = {"dataset_id": res["dataset_id"], "last_success": as_of, "denied": denied}
        c["state"] = state
        _set_state(cid, state)
        _record(rid, cid, tid, kind, started, "ok", rows, diff)
        log.info("SAP %s %s %s run: %s rows in %.1fs", cid, tid, kind, sum(rows.values()), (datetime.now() - started).total_seconds())
        return {"template": tid, "status": "ok", "kind": kind, "rows": rows, "diff": diff, "dataset_id": res["dataset_id"]}
    except Exception as e:  # noqa: BLE001 - recorded, previous event log stays
        msg = str(e) if isinstance(e, (connectors.ConnectorError, LoadError, pipeline.TemplateError)) else f"{type(e).__name__}: {e}"
        _record(rid, cid, tid, kind, started, "failed", error=msg[:500])
        log.warning("SAP %s %s run failed: %s", cid, tid, type(e).__name__)
        return {"template": tid, "status": "failed", "kind": kind, "error": msg}


def runs(cid: str, limit: int = 50) -> list[dict[str, Any]]:
    with cursor() as cur:
        rows = cur.execute("SELECT id, template, kind, started, ended, status, rows, diff, error FROM sap_runs WHERE conn = ? ORDER BY started DESC LIMIT ?",
                           [cid, limit]).fetchall()
    return [{"id": r[0], "template": r[1], "kind": r[2], "started": r[3].isoformat() if r[3] else None,
             "ended": r[4].isoformat() if r[4] else None, "status": r[5], "rows": json.loads(r[6] or "{}"),
             "diff": json.loads(r[7] or "{}"), "error": r[8]} for r in rows]


def hwms(cid: str) -> list[dict[str, Any]]:
    with cursor() as cur:
        rows = cur.execute("SELECT template, tbl, value, tz FROM sap_hwm WHERE conn = ? ORDER BY template, tbl", [cid]).fetchall()
    return [{"template": r[0], "table": r[1], "value": r[2], "tz": r[3]} for r in rows]


def auth_check(c: dict[str, Any]) -> list[dict[str, Any]]:
    """Try each template table: do the fields exist and may this user read it? (key fields, at most one row)"""
    connector = connector_for(c)
    out = []
    for tid in c["templates"]:
        t = pipeline.get_template(tid)
        for tb, s in source(t).items():
            try:
                if isinstance(connector, connectors.RfcConnector):
                    info = connector.field_info(tb)
                    missing = [f for f in [*s["key"], *s["fields"]] if f not in info]
                    if missing:
                        raise connectors.ConnectorError("data", f"no field {', '.join(missing)}")
                    connector.call("RFC_READ_TABLE", QUERY_TABLE=tb, DELIMITER=connectors.DELIM, NO_DATA="",
                                   FIELDS=[{"FIELDNAME": f} for f in s["key"]], OPTIONS=[], ROWCOUNT=1)
                else:
                    next(iter(connector.read_table(tb, list(s["fields"]), [], list(s["key"]), 1)))
                out.append({"template": tid, "table": tb, "ok": True})
            except connectors.ConnectorError as e:
                out.append({"template": tid, "table": tb, "ok": False, "kind": e.kind, "error": str(e)})
    return out


# --------------------------------------------------------------------------- scheduler


_scheduler = None


def _due(sched: dict[str, Any], now: datetime) -> bool:
    if not sched.get("enabled"):
        return False
    if now.weekday() not in (sched.get("days") or []):
        return False
    return str(sched.get("from") or "00:00") <= now.strftime("%H:%M") <= str(sched.get("to") or "23:59")


def _weekly_full_due(c: dict[str, Any], now: datetime) -> bool:
    w = (c["schedule"].get("weekly_full") or {})
    if not w.get("enabled") or now.weekday() != int(w.get("day", 6)) or now.strftime("%H:%M") < str(w.get("time") or "03:00"):
        return False
    last = [r for r in runs(c["id"], 50) if r["kind"] == "full" and r["status"] == "ok"]
    return not last or last[0]["started"][:10] < now.date().isoformat()


def _tick(cid: str) -> None:
    try:
        c = get(cid)
    except KeyError:
        return
    now = datetime.now()
    full = _weekly_full_due(c, now)
    if full or _due(c["schedule"], now):
        run(cid, full=full)


def next_run(c: dict[str, Any]) -> str | None:
    if _scheduler is None or not c["schedule"].get("enabled"):
        return None
    job = _scheduler.get_job(c["id"])
    return job.next_run_time.isoformat(timespec="seconds") if job and job.next_run_time else None


def _reschedule() -> None:
    if _scheduler is None:
        return
    for job in _scheduler.get_jobs():
        job.remove()
    for c in connections():
        if c["schedule"].get("enabled") or (c["schedule"].get("weekly_full") or {}).get("enabled"):
            _scheduler.add_job(_tick, "interval", minutes=int(c["schedule"]["interval_min"]), args=[c["id"]], id=c["id"],
                               max_instances=1, coalesce=True)


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    from apscheduler.schedulers.background import BackgroundScheduler

    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.start()
    _reschedule()


def in_background(cid: str, full: bool) -> None:
    threading.Thread(target=run, args=(cid, full), daemon=True).start()


def reference_dir() -> Path:
    return config.DATA_DIR / "se16n_reference"
