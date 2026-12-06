"""Where raw SAP tables come from: a live system over RFC, a folder of SE16N exports, or recorded frames (tests).

Read-only by construction: the RFC connector can call only the function modules in ALLOWED_FMS, and every call goes
through `RfcConnector.call`, which checks the list first. There is no write path (no BAPI, no batch input).
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Protocol

import duckdb
import pandas as pd

log = logging.getLogger("studentflow.sap")

ALLOWED_FMS = frozenset({"RFC_PING", "RFC_READ_TABLE", "DDIF_FIELDINFO_GET", "RFC_SYSTEM_INFO"})
FM_GROUP = {"RFC_PING": "SYST", "RFC_SYSTEM_INFO": "SRFC", "RFC_READ_TABLE": "SDTX", "DDIF_FIELDINFO_GET": "SDIFRUNTIME"}
ROW_LIMIT = 512  # RFC_READ_TABLE: one result row (all fields + delimiters) must fit in 512 characters
LINE_LIMIT = 72  # RFC_READ_TABLE: each OPTIONS (WHERE) line is at most 72 characters
DELIM = "|"
_NUMERIC = {"QUAN", "CURR", "DEC", "FLTP", "INT1", "INT2", "INT4", "INT8", "D16D", "D34D", "D16N", "D34N", "DF16_DEC", "DF34_DEC"}


class ConnectorError(Exception):
    """kind: logon | authorization | network | sdk | config | data | not_allowed"""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class SourceConnector(Protocol):
    def test(self) -> dict[str, Any]: ...

    def read_table(self, table: str, fields: list[str], where: list[str], key: list[str],
                   chunk_size: int = 10_000) -> Iterator[pd.DataFrame]: ...


# --------------------------------------------------------------------------- RFC_READ_TABLE limits (pure helpers)


def field_batches(lengths: dict[str, int], fields: list[str], key: list[str], limit: int = ROW_LIMIT) -> list[list[str]]:
    """Split `fields` into batches whose row (lengths + one delimiter each) fits `limit`; every batch carries the key."""
    key_len = sum(lengths[k] + 1 for k in key)
    if key_len > limit:
        raise ConnectorError("data", f"the key fields alone are longer than {limit} characters")
    batches: list[list[str]] = []
    cur, size = list(key), key_len
    for f in fields:
        if f in key:
            continue
        need = lengths[f] + 1
        if key_len + need > limit:
            raise ConnectorError("data", f"field {f} is too long for RFC_READ_TABLE ({lengths[f]} characters)")
        if size + need > limit:
            batches.append(cur)
            cur, size = list(key), key_len
        cur.append(f)
        size += need
    if len(cur) > len(key) or not batches:
        batches.append(cur)
    return batches


def quote(v: Any) -> str:
    return "'" + str(v).replace("'", "''") + "'"


def in_conditions(field: str, values: list[Any], per_call: int = 100) -> list[str]:
    """`field IN (...)` for many values: one condition per call of at most `per_call` values."""
    vals = sorted({str(v) for v in values if v is not None and str(v).strip()})
    return [f"{field} IN ({', '.join(quote(v) for v in vals[i:i + per_call])})" for i in range(0, len(vals), per_call)]


def _tokens(s: str) -> list[str]:
    """Split a condition at spaces outside quotes (a line break inside a literal would change it)."""
    return [m.group(0) for m in re.finditer(r"'(?:[^']|'')*'|[^\s']+", s)]


def where_lines(conditions: list[str], limit: int = LINE_LIMIT) -> list[str]:
    """AND-join conditions into OPTIONS lines of at most `limit` characters, never breaking inside a token."""
    toks: list[str] = []
    for i, c in enumerate(conditions):
        if i:
            toks.append("AND")
        toks += ["(", *_tokens(c), ")"]
    lines, cur = [], ""
    for t in toks:
        if len(t) > limit:
            raise ConnectorError("data", f"a value is longer than {limit} characters and cannot be used in a filter: {t[:20]}…")
        if cur and len(cur) + 1 + len(t) > limit:
            lines.append(cur)
            cur = t
        else:
            cur = f"{cur} {t}" if cur else t
    if cur:
        lines.append(cur)
    return lines


def convert(s: pd.Series, datatype: str) -> pd.Series:
    """SAP external format -> what the templates read: dates YYYY-MM-DD, times HH:MM:SS, numbers with a leading
    minus. Everything else stays text (document numbers keep their leading zeros)."""
    s = s.astype("string").str.strip()
    s = s.where(s != "", None)
    if datatype == "DATS":
        return s.where(~s.isin(["00000000"]) & s.str.fullmatch(r"\d{8}").fillna(False), None).str.replace(
            r"^(\d{4})(\d{2})(\d{2})$", r"\1-\2-\3", regex=True)
    if datatype == "TIMS":
        return s.str.replace(r"^(\d{2})(\d{2})(\d{2})$", r"\1:\2:\3", regex=True)
    if datatype in _NUMERIC:
        return s.str.replace(r"^([0-9.,]+)-$", r"-\1", regex=True)
    return s


def parse_rows(lines: list[str], fields: list[dict[str, Any]]) -> pd.DataFrame:
    """Cut RFC_READ_TABLE DATA rows by the returned offsets and lengths (safe even if a value contains the delimiter)."""
    cols = {f["FIELDNAME"]: [ln[int(f["OFFSET"]):int(f["OFFSET"]) + int(f["LENGTH"])] for ln in lines] for f in fields}
    return pd.DataFrame(cols, dtype="string")


# --------------------------------------------------------------------------- live SAP (PyRFC)


def sdk_available() -> bool:
    try:
        import pyrfc  # noqa: F401
    except Exception:  # noqa: BLE001 - ImportError, or the SDK's own library failing to load
        return False
    return True


class RfcConnector:
    """Live access with PyRFC and the SAP NW RFC SDK (optional install)."""

    def __init__(self, params: dict[str, str], password: str | None, retries: int = 3, conn: Any = None):
        self.params = {k: v for k, v in params.items() if k in ("ashost", "sysnr", "client", "user", "lang", "saprouter") and v}
        self._password = password
        self._conn = conn  # tests inject a fake connection
        self.retries = retries
        self._info: dict[str, dict[str, Any]] = {}

    def _connection(self) -> Any:
        if self._conn is None:
            try:
                from pyrfc import Connection
            except Exception:  # noqa: BLE001
                raise ConnectorError("sdk", "The SAP NW RFC SDK / PyRFC is not installed on this machine. "
                                            "See docs/sap_connection.md, or use a folder of SE16N exports instead.") from None
            if not self._password:
                raise ConnectorError("config", "No password is stored for this connection.")
            try:
                self._conn = Connection(**self.params, passwd=self._password)
            except Exception as e:  # noqa: BLE001
                raise _map_error(e, "logon") from None
        return self._conn

    def call(self, fm: str, **kw: Any) -> dict[str, Any]:
        if fm not in ALLOWED_FMS:
            raise ConnectorError("not_allowed", f"Function module {fm} is not on the read-only allow list.")
        for attempt in range(self.retries + 1):
            try:
                return self._connection().call(fm, **kw)
            except ConnectorError:
                raise
            except Exception as e:  # noqa: BLE001
                err = _map_error(e, fm, kw.get("QUERY_TABLE") or kw.get("TABNAME"))
                if err.kind != "network" or attempt == self.retries:
                    raise err from None
                log.warning("SAP %s: network error, retry %d of %d", fm, attempt + 1, self.retries)
                self._conn = None
                time.sleep(2 ** attempt)
        raise AssertionError("unreachable")

    def test(self) -> dict[str, Any]:
        self.call("RFC_PING")
        si = self.call("RFC_SYSTEM_INFO").get("RFCSI_EXPORT", {})
        return {"ok": True, "system_id": str(si.get("RFCSYSID", "")).strip(), "release": str(si.get("RFCSAPRL", "")).strip(),
                "client": self.params.get("client"), "host": str(si.get("RFCHOST", "")).strip(),
                "timezone": _tz_text(si)}

    def field_info(self, table: str) -> dict[str, dict[str, Any]]:
        if table not in self._info:
            res = self.call("DDIF_FIELDINFO_GET", TABNAME=table)
            self._info[table] = {r["FIELDNAME"]: r for r in res.get("DFIES_TAB", [])}
        return self._info[table]

    def read_table(self, table: str, fields: list[str], where: list[str], key: list[str],
                   chunk_size: int = 10_000) -> Iterator[pd.DataFrame]:
        info = self.field_info(table)
        missing = [f for f in [*key, *fields] if f not in info]
        if missing:
            raise ConnectorError("data", f"Table {table} has no field {', '.join(missing)}")
        lengths = {f: max(int(info[f].get("LENG") or 0), int(info[f].get("OUTPUTLEN") or 0)) for f in info}
        options = [{"TEXT": ln} for ln in where_lines(where)]
        parts = []
        # each batch is read completely before joining: RFC_READ_TABLE has no ORDER BY, so chunk i of two batches
        # need not hold the same rows
        for batch in field_batches(lengths, fields, key):
            frames, skip = [], 0
            while True:
                res = self.call("RFC_READ_TABLE", QUERY_TABLE=table, DELIMITER=DELIM, NO_DATA="",
                                FIELDS=[{"FIELDNAME": f} for f in batch], OPTIONS=options, ROWSKIPS=skip, ROWCOUNT=chunk_size)
                rows = [r["WA"] for r in res.get("DATA", [])]
                frames.append(parse_rows(rows, res.get("FIELDS", [])))
                if len(rows) < chunk_size:
                    break
                skip += chunk_size
            df = pd.concat(frames, ignore_index=True)
            for f in df.columns:
                df[f] = convert(df[f], str(info[f].get("DATATYPE", "")))
            parts.append(df)
        out = parts[0]
        for p in parts[1:]:
            out = out.merge(p, on=key, how="left")
        for i in range(0, max(len(out), 1), chunk_size):
            yield out.iloc[i:i + chunk_size].reset_index(drop=True)


def _tz_text(si: dict[str, Any]) -> str:
    try:
        off = int(str(si.get("RFCTZONE", "0")).strip() or 0)
    except ValueError:
        return ""
    sign = "+" if off >= 0 else "-"
    return f"UTC{sign}{abs(off) // 3600:02d}:{abs(off) % 3600 // 60:02d}" + (" (daylight saving)" if str(si.get("RFCDAYST", "")).strip() else "")


def _map_error(e: Exception, where: str, table: str | None = None) -> ConnectorError:
    """PyRFC exceptions -> a message a tutor can act on. Never includes the password (PyRFC does not echo it)."""
    name, key, msg = type(e).__name__, str(getattr(e, "key", "") or ""), str(getattr(e, "message", "") or e)
    if name == "LogonError" or "LOGON" in key.upper():
        return ConnectorError("logon", "SAP logon failed: check user, password and client.")
    if name == "CommunicationError" or "COMMUNICATION" in key.upper() or "timeout" in msg.lower():
        return ConnectorError("network", "Cannot reach the SAP system (network or VPN). " + msg[:200])
    if key in ("NOT_AUTHORIZED", "TABLE_NOT_AVAILABLE") and table:
        if key == "TABLE_NOT_AVAILABLE":
            return ConnectorError("data", f"Table {table} does not exist in this system.")
        return ConnectorError("authorization", f"No authorization for table {table} (S_TABU_NAM).")
    if "NO_AUTHORITY" in key.upper() or "authoriz" in msg.lower():
        grp = FM_GROUP.get(where)
        what = f"function module {where} (S_RFC, function group {grp})" if grp else where
        return ConnectorError("authorization", f"No authorization for {what}.")
    if key == "DATA_BUFFER_EXCEEDED":
        return ConnectorError("data", f"Table {table}: a row is longer than RFC_READ_TABLE allows.")
    return ConnectorError("data", f"SAP error in {where}: {key or name} {msg[:200]}".strip())


# --------------------------------------------------------------------------- frames: folder exports and test fixtures


class FrameConnector:
    """Serves tables held as DataFrames, with the same field and WHERE handling as SAP (for folders and tests)."""

    def __init__(self, frames: dict[str, pd.DataFrame]):
        self.frames = frames
        self.calls: list[tuple[str, list[str]]] = []

    def test(self) -> dict[str, Any]:
        return {"ok": True, "system_id": "files", "release": "", "client": None, "timezone": "", "tables": sorted(self.frames)}

    def read_table(self, table: str, fields: list[str], where: list[str], key: list[str],
                   chunk_size: int = 10_000) -> Iterator[pd.DataFrame]:
        if table not in self.frames:
            raise ConnectorError("data", f"Table {table} is not available here.")
        self.calls.append((table, list(where)))
        df = self.frames[table]
        cols = list(dict.fromkeys([*key, *fields]))
        missing = [c for c in cols if c not in df.columns]
        if missing:
            raise ConnectorError("data", f"Table {table} has no field {', '.join(missing)}")
        sql = f"SELECT {', '.join(_q(c) for c in cols)} FROM t" + (f" WHERE {' AND '.join(f'({w})' for w in where)}" if where else "")
        con = duckdb.connect()
        try:
            con.register("t", df[cols].astype("string"))
            out = con.execute(sql).df().astype("string")
        except duckdb.Error as e:
            raise ConnectorError("data", f"Filter for {table} is not valid: {e}") from None
        finally:
            con.close()
        for i in range(0, max(len(out), 1), chunk_size):
            yield out.iloc[i:i + chunk_size].reset_index(drop=True)


def _q(c: str) -> str:
    return '"' + c.replace('"', '""') + '"'


class MockConnector(FrameConnector):
    """Recorded tables for tests: every test runs without SAP."""


class FolderConnector(FrameConnector):
    """A folder of SE16N exports (.xlsx/.csv); the newest file per table wins."""

    def __init__(self, path: str | Path):
        from . import rawsets, sap_labels
        from .ingest.readers import ReadError, read_table

        self.path = Path(path).expanduser()
        if not self.path.is_dir():
            raise ConnectorError("config", f"Folder not found: {self.path}")
        frames: dict[str, pd.DataFrame] = {}
        newest: dict[str, float] = {}
        for p in sorted(self.path.iterdir()):
            if p.name.startswith(".") or not p.name.lower().endswith(rawsets.READABLE):
                continue
            try:
                df = read_table(p)
            except ReadError:
                continue
            name = rawsets.table_name_for(p.name, [str(c).strip().upper() for c in df.columns])
            if p.stat().st_mtime < newest.get(name, 0):
                continue
            cols, _ = sap_labels.apply(name, [str(c).strip() for c in df.columns])
            df.columns = [c.upper() for c in cols]
            frames[name] = df.loc[:, ~pd.Index(df.columns).duplicated()].astype("string")
            newest[name] = p.stat().st_mtime
        super().__init__(frames)

    def test(self) -> dict[str, Any]:
        return {**super().test(), "system_id": "folder", "folder": str(self.path)}
