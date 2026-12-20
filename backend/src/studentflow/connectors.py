"""Where raw SAP tables come from: a live system (RFC with the SDK, SOAP-RFC over HTTPS, or HANA SQL), a folder of
SE16N exports, or recorded frames (tests).

Read-only by construction: the RFC and SOAP connectors can call only the function modules in ALLOWED_FMS, and every call goes
through `RfcConnector.call`, which checks the list first. The HANA connector sends only SELECT statements, bound to
the client. There is no write path (no BAPI, no batch input, no DML).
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
    """Split a condition at spaces outside quotes (a line break inside a literal would change it). Parentheses are
    tokens of their own: ABAP needs a blank after `(` and before `)`."""
    return [m.group(0) for m in re.finditer(r"'(?:[^']|'')*'|[()]|[^\s'()]+", s)]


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
        return ConnectorError("network", "Cannot reach the SAP system. Check your internet connection – some networks block the SAP port; "
                                         "try another network or the VPN. " + msg[:200])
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


# --------------------------------------------------------------------------- live SAP over HTTPS (SOAP-RFC, no SDK)


class SoapError(Exception):
    """Shaped like a PyRFC error (`key`, `message`) so _map_error handles both."""

    def __init__(self, key: str, message: str):
        super().__init__(message)
        self.key, self.message = key, message


class LogonError(SoapError):
    pass


class CommunicationError(SoapError):
    pass


# tables an FM returns: SOAP-RFC only sends back tables that were passed in, so pass them empty
_SOAP_RETURNS = {"RFC_READ_TABLE": ("DATA", "FIELDS"), "DDIF_FIELDINFO_GET": ("DFIES_TAB",)}


def soap_envelope(fm: str, params: dict[str, Any]) -> bytes:
    from xml.sax.saxutils import escape

    def val(name: str, v: Any) -> str:
        if isinstance(v, list):
            return f"<{name}>" + "".join("<item>" + "".join(val(k, x) for k, x in r.items()) + "</item>" for r in v) + f"</{name}>"
        if isinstance(v, dict):
            return f"<{name}>" + "".join(val(k, x) for k, x in v.items()) + f"</{name}>"
        return f"<{name}>{escape(str(v))}</{name}>"

    body = "".join(val(k, v) for k, v in params.items())
    body += "".join(f"<{t}/>" for t in _SOAP_RETURNS.get(fm, ()) if t not in params)
    return ('<?xml version="1.0" encoding="utf-8"?><soap-env:Envelope xmlns:soap-env="http://schemas.xmlsoap.org/soap/envelope/">'
            f'<soap-env:Body><urn:{fm} xmlns:urn="urn:sap-com:document:sap:rfc:functions">{body}</urn:{fm}>'
            "</soap-env:Body></soap-env:Envelope>").encode()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _xml_value(el: Any) -> Any:
    kids = list(el)
    if not kids:
        return el.text or ""
    if all(_local(k.tag) == "item" for k in kids):
        return [_xml_value(k) if len(k) else {} for k in kids]
    return {_local(k.tag): _xml_value(k) for k in kids}


def soap_parse(xml: bytes) -> dict[str, Any]:
    """The `<FM>.Response` element as a dict like PyRFC returns; a SOAP fault becomes a SoapError with SAP's
    exception name (e.g. NOT_AUTHORIZED) as key."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml)
    body = next((e for e in root.iter() if _local(e.tag) == "Body"), None)
    if body is None or not len(body):
        raise SoapError("BAD_RESPONSE", "The SAP system did not answer with a SOAP message.")
    first = body[0]
    if _local(first.tag) == "Fault":
        name = next((e.text for e in first.iter() if _local(e.tag) == "Name" and e.text), None)
        text = next((e.text for e in first.iter() if _local(e.tag) in ("Text", "faultstring") and e.text), "")
        raise SoapError((name or text or "SOAP_FAULT").strip(), text.strip())
    out = _xml_value(first)
    return out if isinstance(out, dict) else {}


class _SoapSession:
    """One HTTPS POST per call to /sap/bc/soap/rfc with basic auth. Stateless, like the RFC connector's calls."""

    def __init__(self, url: str, user: str, password: str, timeout: int = 120):
        import base64

        self.url, self.timeout = url, timeout
        self._auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()

    def call(self, fm: str, **kw: Any) -> dict[str, Any]:
        import urllib.error
        import urllib.parse
        import urllib.request

        req = urllib.request.Request(self.url, data=soap_envelope(fm, kw), method="POST", headers={
            "Content-Type": "text/xml; charset=utf-8", "SOAPAction": f"urn:sap-com:document:sap:rfc:functions:{fm}",
            "Authorization": self._auth})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return soap_parse(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise LogonError("LOGON", "HTTP 401") from None
            if e.code == 403:
                raise SoapError("NO_AUTHORITY", "HTTP 403: this user may not use the SOAP-RFC service (/sap/bc/soap/rfc)") from None
            if e.code == 404:
                raise SoapError("SERVICE_INACTIVE", "HTTP 404: /sap/bc/soap/rfc is not active (transaction SICF)") from None
            if e.code == 500:
                return soap_parse(e.read())  # SOAP faults come back as HTTP 500
            raise CommunicationError("COMMUNICATION", f"HTTP {e.code}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            port = urllib.parse.urlsplit(self.url).port
            raise CommunicationError("COMMUNICATION", f"Port {port}: {getattr(e, 'reason', e)}") from None


class SoapConnector(RfcConnector):
    """The RFC connector over HTTPS instead of the SDK: same allow list, limits, batching and conversion."""

    def __init__(self, params: dict[str, str], password: str | None, retries: int = 3, conn: Any = None):
        super().__init__(params, password, retries, conn)
        self.params["https_port"] = str(params.get("https_port") or "443")

    def _connection(self) -> Any:
        if self._conn is None:
            if not self._password:
                raise ConnectorError("config", "No password is stored for this connection.")
            from urllib.parse import urlencode

            p = self.params
            q = urlencode({"sap-client": p.get("client", ""), "sap-language": p.get("lang") or "EN"})
            self._conn = _SoapSession(f"https://{p.get('ashost')}:{p['https_port']}/sap/bc/soap/rfc?{q}", p.get("user", ""), self._password)
        return self._conn


# --------------------------------------------------------------------------- live SAP over HANA SQL (hdbcli)


HANA_META = frozenset({"DD03L", "DD02L", "T000"})  # cross-client dictionary reads; T000 only for the logon test
_SQL_TOKEN = re.compile(r"'(?:[^']|'')*'|<=|>=|<>|!=|[=<>(),]|[A-Za-z_][A-Za-z0-9_/]*|\S")
_SQL_WORDS = {"AND", "OR", "NOT", "IN", "LIKE", "IS", "NULL", "BETWEEN"}
_SQL_OPS = {"=", "<>", "!=", "<", ">", "<=", ">=", "(", ")", ","}


def hana_where(conditions: list[str], columns: set[str]) -> tuple[str, list[str]]:
    """The template's filter conditions as SQL with every literal a bind parameter. Only known column names,
    comparison operators and quoted literals are accepted: anything else is refused, never passed to HANA."""
    sql: list[str] = []
    binds: list[str] = []
    for i, c in enumerate(conditions):
        if i:
            sql.append("AND")
        sql.append("(")
        for tok in _SQL_TOKEN.findall(c):
            up = tok.upper()
            if tok.startswith("'"):
                sql.append("?")
                binds.append(tok[1:-1].replace("''", "'"))
            elif up in _SQL_WORDS or tok in _SQL_OPS:
                sql.append(up)
            elif up in columns:
                sql.append(_q(up))
            else:
                raise ConnectorError("data", f"Filter token {tok[:20]!r} is not allowed in a HANA query")
        sql.append(")")
    return " ".join(sql), binds


class HanaConnector:
    """Live access with SQL on the SAP HANA database (hdbcli). SELECT only, every query bound to the client
    (MANDT = ?), only the tables in `tables`. S/4 compatibility views (BSAK, BSAD, ...) are read from their
    replacement object (DD02L-VIEWREF), because the database table behind the old name is empty in S/4."""

    def __init__(self, params: dict[str, str], password: str | None, tables: set[str] | None = None, conn: Any = None):
        self.params = {k: v for k, v in params.items() if k in ("hana_host", "hana_port", "schema", "client", "user") and v}
        self._password = password
        self._conn = conn  # tests inject a fake DB-API connection
        self.tables = set(tables) if tables is not None else None
        self._info: dict[str, dict[str, str]] = {}
        self._source: dict[str, str] = {}
        self.queries: list[tuple[str, list[Any]]] = []

    def _connection(self) -> Any:
        if self._conn is None:
            try:
                from hdbcli import dbapi
            except Exception:  # noqa: BLE001
                raise ConnectorError("sdk", "The SAP HANA client (hdbcli) is not installed. Run `make install`.") from None
            if not self._password:
                raise ConnectorError("config", "No password is stored for this connection.")
            p = self.params
            try:
                self._conn = dbapi.connect(address=p.get("hana_host"), port=int(p.get("hana_port") or 30015), user=p.get("user"),
                                           password=self._password, encrypt=True, sslValidateCertificate=True)
            except Exception as e:  # noqa: BLE001
                raise _hana_error(e) from None
        return self._conn

    def _select(self, sql: str, binds: list[Any], chunk_size: int = 10_000) -> Iterator[list[tuple]]:
        if not sql.startswith("SELECT ") or ";" in sql:
            raise ConnectorError("not_allowed", "Only single SELECT statements are allowed on HANA.")
        self.queries.append((sql, list(binds)))
        cur = self._connection().cursor()
        try:
            try:
                cur.execute(sql, binds)
            except Exception as e:  # noqa: BLE001
                raise _hana_error(e) from None
            while True:
                rows = cur.fetchmany(chunk_size)
                if not rows:
                    break
                yield rows
                if len(rows) < chunk_size:
                    break
        finally:
            cur.close()

    def _rows(self, sql: str, binds: list[Any]) -> list[tuple]:
        return [r for chunk in self._select(sql, binds) for r in chunk]

    def _obj(self, table: str) -> str:
        return f"{_q(self.params.get('schema', ''))}.{_q(table)}"

    def test(self) -> dict[str, Any]:
        client = self.params.get("client", "")
        if not self._rows(f"SELECT \"MANDT\" FROM {self._obj('T000')} WHERE \"MANDT\" = ?", [client]):
            raise ConnectorError("config", f"Client {client} does not exist in schema {self.params.get('schema')}.")
        return {"ok": True, "system_id": f"HANA {self.params.get('schema')}", "release": "", "client": client,
                "host": self.params.get("hana_host"), "timezone": ""}

    def field_info(self, table: str) -> dict[str, str]:
        """Field -> ABAP data type (DATS, TIMS, CHAR, ...), from the ABAP dictionary."""
        self._check_table(table)
        if table not in self._info:
            rows = self._rows(f"SELECT FIELDNAME, DATATYPE FROM {self._obj('DD03L')} WHERE TABNAME = ? AND AS4LOCAL = 'A'", [table])
            if not rows:
                raise ConnectorError("data", f"Table {table} does not exist in this system.")
            self._info[table] = {str(f): str(t) for f, t in rows if not str(f).startswith(".")}
        return self._info[table]

    def source_of(self, table: str) -> str:
        if table not in self._source:
            try:
                rows = self._rows(f"SELECT VIEWREF FROM {self._obj('DD02L')} WHERE TABNAME = ? AND AS4LOCAL = 'A'", [table])
            except ConnectorError:
                rows = []  # no VIEWREF column (not S/4): read the table itself
            ref = str(rows[0][0] or "").strip() if rows else ""
            self._source[table] = ref or table
        return self._source[table]

    def _check_table(self, table: str) -> None:
        if not re.fullmatch(r"[A-Z0-9_/]+", table) or (self.tables is not None and table not in self.tables):
            raise ConnectorError("not_allowed", f"Table {table} is not one of the template tables.")

    def read_table(self, table: str, fields: list[str], where: list[str], key: list[str],
                   chunk_size: int = 10_000) -> Iterator[pd.DataFrame]:
        info = self.field_info(table)
        cols = list(dict.fromkeys([*key, *fields]))
        missing = [f for f in cols if f not in info]
        if missing:
            raise ConnectorError("data", f"Table {table} has no field {', '.join(missing)}")
        if "MANDT" not in info:
            raise ConnectorError("not_allowed", f"Table {table} has no client field; it is not read over HANA.")
        cond, binds = hana_where(where, set(info))
        sql = (f"SELECT {', '.join(_q(c) for c in cols)} FROM {self._obj(self.source_of(table))} WHERE \"MANDT\" = ?"
               + (f" AND {cond}" if cond else ""))
        empty = True
        for rows in self._select(sql, [self.params.get("client", ""), *binds], chunk_size):
            empty = False
            df = pd.DataFrame([["" if v is None else str(v) for v in r] for r in rows], columns=cols, dtype="string")
            for c in cols:
                df[c] = convert(df[c], info[c])
            yield df
        if empty:
            yield pd.DataFrame({c: pd.Series(dtype="string") for c in cols})


def _hana_error(e: Exception) -> ConnectorError:
    code = getattr(e, "errorcode", None)
    text = str(getattr(e, "errortext", "") or e)[:200]
    if code in (10, 414, 663):  # authentication failed / user locked / password expired
        return ConnectorError("logon", "HANA logon failed: check user and password. CAE-style SAP users are often "
                                       "application users without a database login.")
    if code == 258:  # insufficient privilege
        return ConnectorError("authorization", "No SELECT privilege on this schema or table (HANA error 258).")
    if code in (259, 260):  # invalid table / column name
        return ConnectorError("data", f"HANA: {text}")
    if code in (-10709, -10807, 10709) or "connect" in text.lower():
        return ConnectorError("network", "Cannot reach the HANA database (host, port, VPN). " + text)
    return ConnectorError("data", f"HANA error {code}: {text}".strip())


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
