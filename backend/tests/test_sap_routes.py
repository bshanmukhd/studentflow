"""The two alternative live routes: SOAP-RFC over HTTPS and SQL on the HANA database. Both read-only, both run
here without SAP (SOAP against canned XML, HANA against DuckDB standing in for the database)."""

from __future__ import annotations

import io
import urllib.error

import duckdb
import pandas as pd
import pytest

from studentflow import connectors, liveload, pipeline
from studentflow.connectors import (
    ConnectorError,
    HanaConnector,
    SoapConnector,
    hana_where,
    soap_envelope,
    soap_parse,
)

# --------------------------------------------------------------------------- SOAP-RFC


def _response(fm: str, inner: str) -> bytes:
    return (f'<soap-env:Envelope xmlns:soap-env="http://schemas.xmlsoap.org/soap/envelope/"><soap-env:Body>'
            f'<n0:{fm}Response xmlns:n0="urn:sap-com:document:sap:rfc:functions">{inner}</n0:{fm}Response>'
            f"</soap-env:Body></soap-env:Envelope>").encode()


def test_soap_envelope_passes_tables_and_asks_for_the_results():
    xml = soap_envelope("RFC_READ_TABLE", {"QUERY_TABLE": "EKPO", "OPTIONS": [{"TEXT": "MATNR LIKE 'A&B%'"}],
                                           "FIELDS": [{"FIELDNAME": "EBELN"}]}).decode()
    assert "<urn:RFC_READ_TABLE" in xml and "<QUERY_TABLE>EKPO</QUERY_TABLE>" in xml
    assert "<OPTIONS><item><TEXT>MATNR LIKE 'A&amp;B%'</TEXT></item></OPTIONS>" in xml  # escaped
    assert "<DATA/>" in xml  # SOAP-RFC only returns tables that were sent


def test_soap_response_becomes_what_pyrfc_returns():
    res = soap_parse(_response("RFC_READ_TABLE", "<DATA><item><WA>4500000001|00010</WA></item><item><WA>4500000002|00020</WA></item></DATA>"
                                                 "<FIELDS><item><FIELDNAME>EBELN</FIELDNAME><OFFSET>000000</OFFSET><LENGTH>000010</LENGTH></item></FIELDS>"))
    assert [r["WA"] for r in res["DATA"]] == ["4500000001|00010", "4500000002|00020"]
    assert res["FIELDS"][0]["FIELDNAME"] == "EBELN"
    si = soap_parse(_response("RFC_SYSTEM_INFO", "<RFCSI_EXPORT><RFCSYSID>S4T</RFCSYSID></RFCSI_EXPORT>"))
    assert si["RFCSI_EXPORT"]["RFCSYSID"] == "S4T"


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(code: int, body: bytes = b"") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(body))  # type: ignore[arg-type]


def test_soap_connector_reads_over_https_and_never_calls_other_modules(monkeypatch):
    sent = []

    def urlopen(req, timeout):
        sent.append(req)
        if b"RFC_PING" in req.data:
            return _Resp(_response("RFC_PING", ""))
        return _Resp(_response("RFC_SYSTEM_INFO", "<RFCSI_EXPORT><RFCSYSID>S4T</RFCSYSID><RFCTZONE>3600</RFCTZONE></RFCSI_EXPORT>"))

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    c = SoapConnector({"ashost": "sap.example", "https_port": "44300", "client": "204", "user": "TESTUSER"}, "secret")
    info = c.test()
    assert info["system_id"] == "S4T" and info["client"] == "204"
    assert sent[0].full_url == "https://sap.example:44300/sap/bc/soap/rfc?sap-client=204&sap-language=EN"
    assert sent[0].get_header("Authorization").startswith("Basic ")
    with pytest.raises(ConnectorError) as e:
        c.call("BAPI_PO_CREATE1")
    assert e.value.kind == "not_allowed" and len(sent) == 2


@pytest.mark.parametrize("code,body,kind", [
    (401, b"", "logon"),
    (403, b"", "authorization"),
    (500, (b'<e:Envelope xmlns:e="http://schemas.xmlsoap.org/soap/envelope/"><e:Body><e:Fault><faultcode>e:Client</faultcode>'
          b"<faultstring>NOT_AUTHORIZED</faultstring><detail><x:RFC_READ_TABLE.Exception xmlns:x=\"urn:sap-com:document:sap:rfc:functions\">"
          b"<Name>NOT_AUTHORIZED</Name></x:RFC_READ_TABLE.Exception></detail></e:Fault></e:Body></e:Envelope>"), "authorization"),
])
def test_soap_errors_become_messages_without_the_password(monkeypatch, code, body, kind):
    def urlopen(req, timeout):
        raise _http_error(code, body)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    c = SoapConnector({"ashost": "h", "https_port": "443", "client": "204", "user": "U"}, "s3cret-pw", retries=0)
    with pytest.raises(ConnectorError) as e:
        c.call("RFC_READ_TABLE", QUERY_TABLE="EKPO", FIELDS=[], OPTIONS=[], ROWCOUNT=1)
    assert e.value.kind == kind
    assert "s3cret" not in str(e.value)


# --------------------------------------------------------------------------- HANA SQL


@pytest.fixture
def hana():
    """A HANA stand-in: schema SAPHANADB with dictionary tables and EKPO for two clients."""
    db = duckdb.connect()
    db.execute("CREATE SCHEMA SAPHANADB")
    db.execute('CREATE TABLE SAPHANADB.T000 ("MANDT" VARCHAR)')
    db.execute("INSERT INTO SAPHANADB.T000 VALUES ('204'), ('101')")
    db.execute('CREATE TABLE SAPHANADB.DD03L ("TABNAME" VARCHAR, "FIELDNAME" VARCHAR, "AS4LOCAL" VARCHAR, "DATATYPE" VARCHAR)')
    for tb, fields in {"EKPO": {"MANDT": "CLNT", "EBELN": "CHAR", "EBELP": "NUMC", "MATNR": "CHAR", "NETWR": "CURR", "CREATIONDATE": "DATS",
                                "CREATIONTIME": "TIMS"},
                       "BSAK": {"MANDT": "CLNT", "BELNR": "CHAR", "AUGBL": "CHAR"}}.items():
        db.executemany("INSERT INTO SAPHANADB.DD03L VALUES (?, ?, 'A', ?)", [[tb, f, t] for f, t in fields.items()])
    db.execute('CREATE TABLE SAPHANADB.DD02L ("TABNAME" VARCHAR, "AS4LOCAL" VARCHAR, "VIEWREF" VARCHAR)')
    db.execute("INSERT INTO SAPHANADB.DD02L VALUES ('EKPO', 'A', ''), ('BSAK', 'A', 'V_BSAK')")
    db.execute('CREATE TABLE SAPHANADB.EKPO ("MANDT" VARCHAR, "EBELN" VARCHAR, "EBELP" VARCHAR, "MATNR" VARCHAR, "NETWR" DECIMAL(13,2), '
               '"CREATIONDATE" VARCHAR, "CREATIONTIME" VARCHAR)')
    rows = [["204", f"00450000{i:04d}", "00010", "CHLK1001" if i % 2 else "OTHER", -12.5 if i == 1 else 100, "20240115", "081530"] for i in range(25)]
    rows.append(["101", "004500000001", "00010", "CHLK1001", 1, "20240115", "081530"])  # same PO number, other client
    db.executemany("INSERT INTO SAPHANADB.EKPO VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    db.execute('CREATE TABLE SAPHANADB.BSAK ("MANDT" VARCHAR, "BELNR" VARCHAR, "AUGBL" VARCHAR)')  # empty in S/4
    db.execute('CREATE TABLE SAPHANADB.V_BSAK ("MANDT" VARCHAR, "BELNR" VARCHAR, "AUGBL" VARCHAR)')
    db.execute("INSERT INTO SAPHANADB.V_BSAK VALUES ('204', '5100000001', '1500000001')")
    yield db
    db.close()


def _hana(db, client="204", tables=("EKPO", "BSAK")):
    return HanaConnector({"hana_host": "h", "hana_port": "30015", "schema": "SAPHANADB", "client": client, "user": "TESTUSER"},
                         "pw", set(tables), conn=db)


def test_hana_reads_only_its_client_converts_and_chunks(hana):
    c = _hana(hana)
    assert c.test()["client"] == "204"
    chunks = list(c.read_table("EKPO", ["MATNR", "NETWR", "CREATIONDATE", "CREATIONTIME"], ["MATNR LIKE 'CHLK1%'"], ["EBELN", "EBELP"], chunk_size=5))
    df = pd.concat(chunks, ignore_index=True)
    assert len(chunks) == 3 and len(df) == 12  # 12 CHLK1 rows in client 204, in chunks of 5
    assert df["EBELN"].str.startswith("00").all()  # leading zeros kept
    assert set(df["CREATIONDATE"]) == {"2024-01-15"} and set(df["CREATIONTIME"]) == {"08:15:30"}
    assert "-12.50" in set(df["NETWR"])


def test_every_hana_query_is_a_select_bound_to_the_client(hana):
    c = _hana(hana)
    c.test()
    list(c.read_table("EKPO", ["MATNR"], ["MATNR LIKE 'CHLK1%'", "EBELN IN ('004500000001', '004500000003')"], ["EBELN", "EBELP"]))
    list(c.read_table("BSAK", ["AUGBL"], [], ["BELNR"]))
    assert c.queries
    for sql, binds in c.queries:
        assert sql.startswith("SELECT ") and ";" not in sql
        if '"DD03L"' in sql or '"DD02L"' in sql:
            continue
        assert '"MANDT" = ?' in sql and binds[0] == "204", sql
        assert "'" not in sql.split("FROM", 1)[1]  # every literal is a bind parameter


def test_hana_reads_s4_compatibility_views_from_their_replacement(hana):
    df = pd.concat(_hana(hana).read_table("BSAK", ["AUGBL"], [], ["BELNR"]))
    assert df.to_dict("records") == [{"BELNR": "5100000001", "AUGBL": "1500000001"}]


def test_hana_refuses_other_tables_and_unknown_filter_text(hana):
    c = _hana(hana)
    with pytest.raises(ConnectorError) as e:
        list(c.read_table("USR02", ["BNAME"], [], ["BNAME"]))
    assert e.value.kind == "not_allowed"
    for bad in ["MATNR = 'X'; DELETE FROM EKPO", "MATNR = lower('X')", "NOSUCHFIELD = 'X'", "MATNR = 'X' -- comment"]:
        with pytest.raises(ConnectorError):
            list(c.read_table("EKPO", ["MATNR"], [bad], ["EBELN"]))


def test_hana_literals_are_bound_not_spliced():
    sql, binds = hana_where(["MATNR = 'x'' OR ''1''=''1'"], {"MATNR"})
    assert sql == '( "MATNR" = ? )' and binds == ["x' OR '1'='1"]


def test_hana_refuses_anything_but_select(hana):
    c = _hana(hana)
    with pytest.raises(ConnectorError) as e:
        list(c._select("DELETE FROM SAPHANADB.EKPO", []))
    assert e.value.kind == "not_allowed"


def test_every_template_filter_can_be_sent_to_hana():
    for t in pipeline.templates():
        if t.get("error") or not t.get("source"):
            continue
        for s in liveload.source(t).values():
            cols = {*s["key"], *s["fields"], *(s.get("where_from") or {})}
            conds = list(s.get("where") or []) + connectors.in_conditions("X", ["1", "2"]) + ["X >= '20240101'"]
            hana_where(conds, cols | {"X"})  # raises if a template filter uses something the HANA route refuses


# --------------------------------------------------------------------------- settings


def test_new_kinds_need_their_own_settings():
    with pytest.raises(liveload.LoadError, match="https_port"):
        liveload.save({"kind": "soap", "params": {"ashost": "h", "client": "204", "user": "U"}})
    with pytest.raises(liveload.LoadError, match="schema"):
        liveload.save({"kind": "hana", "params": {"hana_host": "h", "hana_port": "30015", "client": "204", "user": "U"}})
    with pytest.raises(liveload.LoadError):
        liveload.save({"kind": "odata", "params": {}})


def test_shared_sap_password_from_env(monkeypatch):
    monkeypatch.delenv("SF_SAP_ABC_PASSWD", raising=False)
    monkeypatch.setenv("SAP_PASSWORD", "from-env")
    assert liveload._env_password("abc") == "from-env"
    monkeypatch.setenv("SF_SAP_ABC_PASSWD", "own")
    assert liveload._env_password("abc") == "own"  # a connection's own password wins
