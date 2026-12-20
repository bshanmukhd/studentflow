"""Live SAP loads: RFC_READ_TABLE limits, read-only allow list, delta logic, and loads through the mock connector.

The integration tests at the end run only when a real connection is configured (SF_SAP_TEST_* environment variables,
password in SF_SAP_TEST_PASSWD), so the suite never needs SAP or a network.
"""

import os
import re
import socket
from pathlib import Path

import pandas as pd
import pytest

from studentflow import config, connectors, liveload, pipeline
from studentflow.connectors import ConnectorError, convert, field_batches, in_conditions, parse_rows, where_lines
from studentflow.samples import raw

REFERENCE = config.ROOT / "data" / "se16n_reference"


# --------------------------------------------------------------------------- RFC_READ_TABLE limits


def test_field_batches_fit_512_and_carry_the_key():
    lengths = {"EBELN": 10, "EBELP": 5, **{f"F{i}": 60 for i in range(20)}}
    fields = [f"F{i}" for i in range(20)]
    batches = field_batches(lengths, fields, ["EBELN", "EBELP"])
    assert len(batches) > 1
    for b in batches:
        assert b[:2] == ["EBELN", "EBELP"]
        assert sum(lengths[f] + 1 for f in b) <= 512
    assert sorted(f for b in batches for f in b[2:]) == sorted(fields)
    with pytest.raises(ConnectorError):
        field_batches({"K": 10, "HUGE": 600}, ["HUGE"], ["K"])


def test_where_lines_are_at_most_72_and_never_split_a_literal():
    conds = ["MATNR LIKE 'CHLK1%'", "OBJECTCLAS = 'EINKBELEG'", "NAME = 'A B C D'"]
    lines = where_lines(conds)
    assert all(len(ln) <= 72 for ln in lines)
    assert " ".join(lines) == "( MATNR LIKE 'CHLK1%' ) AND ( OBJECTCLAS = 'EINKBELEG' ) AND ( NAME = 'A B C D' )"


def test_where_lines_put_blanks_around_parentheses():
    # ABAP rejects "(MATNR" with OPTION_NOT_VALID
    lines = where_lines(["SPRAS = 'E' AND (MATNR LIKE 'BPW-%' OR MATNR LIKE 'BP-%')", "X IN ('(a)', 'b')"])
    assert " ".join(lines) == "( SPRAS = 'E' AND ( MATNR LIKE 'BPW-%' OR MATNR LIKE 'BP-%' ) ) AND ( X IN ( '(a)' , 'b' ) )"


def test_long_in_lists_split_into_calls_and_short_lines():
    pos = [f"45000{i:05d}" for i in range(400)]
    conds = in_conditions("EBELN", pos)
    assert len(conds) == 4  # 100 values per call
    got = set()
    for c in conds:
        lines = where_lines(["MATNR LIKE 'CHLK1%'", c])
        assert all(len(ln) <= 72 for ln in lines)
        got |= set(re.findall(r"'(45\d+)'", " ".join(lines)))
    assert got == set(pos)
    assert in_conditions("X", ["it's"]) == ["X IN ('it''s')"]


def test_sap_type_conversion_keeps_leading_zeros():
    assert convert(pd.Series(["20231202", "00000000", ""]), "DATS").tolist()[:1] == ["2023-12-02"]
    assert convert(pd.Series(["00000000"]), "DATS").isna().all()
    assert convert(pd.Series(["134501"]), "TIMS").tolist() == ["13:45:01"]
    assert convert(pd.Series(["     10.000-", "5.5"]), "QUAN").tolist() == ["-10.000", "5.5"]
    assert convert(pd.Series(["0000012345", "00010 "]), "CHAR").tolist() == ["0000012345", "00010"]


def test_rows_are_cut_by_offset_even_with_the_delimiter_in_a_value():
    fields = [{"FIELDNAME": "A", "OFFSET": "0", "LENGTH": "4"}, {"FIELDNAME": "B", "OFFSET": "5", "LENGTH": "3"}]
    df = parse_rows(["a|b |xyz"], fields)
    assert df.iloc[0].tolist() == ["a|b ", "xyz"]


# --------------------------------------------------------------------------- read-only allow list


class FakeSAP:
    """Answers the allowed function modules from DataFrames, like RFC_READ_TABLE would (fixed width, chunked)."""

    def __init__(self, tables: dict[str, pd.DataFrame], lengths: dict[str, dict[str, int]], keys: dict[str, list[str]]):
        self.tables, self.lengths, self.keys, self.calls = tables, lengths, keys, []

    def call(self, fm, **kw):
        self.calls.append((fm, kw))
        if fm == "RFC_PING":
            return {}
        if fm == "RFC_SYSTEM_INFO":
            return {"RFCSI_EXPORT": {"RFCSYSID": "S4T", "RFCSAPRL": "758", "RFCTZONE": "3600", "RFCDAYST": ""}}
        if fm == "DDIF_FIELDINFO_GET":
            t = kw["TABNAME"]
            return {"DFIES_TAB": [{"FIELDNAME": f, "LENG": n, "OUTPUTLEN": n, "KEYFLAG": "X" if f in self.keys[t] else "",
                                   "DATATYPE": "DATS" if f.endswith("DAT") or f == "CPUDT" else "CHAR"} for f, n in self.lengths[t].items()]}
        if fm == "RFC_READ_TABLE":
            t = kw["QUERY_TABLE"]
            names = [f["FIELDNAME"] for f in kw["FIELDS"]]
            assert all(len(o["TEXT"]) <= 72 for o in kw["OPTIONS"])
            df = self.tables[t]
            sel = df.iloc[kw.get("ROWSKIPS", 0): kw.get("ROWSKIPS", 0) + kw["ROWCOUNT"]]
            fields, off = [], 0
            for n in names:
                fields.append({"FIELDNAME": n, "OFFSET": str(off), "LENGTH": str(self.lengths[t][n])})
                off += self.lengths[t][n] + 1
            assert off - 1 <= 512
            rows = [{"WA": "|".join(str(r[n]).ljust(self.lengths[t][n]) for n in names)} for _, r in sel.iterrows()]
            return {"FIELDS": fields, "DATA": rows}
        raise AssertionError(f"FakeSAP got {fm}")


def test_only_allow_listed_function_modules_can_be_called():
    fake = FakeSAP({}, {}, {})
    c = connectors.RfcConnector({"client": "204"}, "pw", conn=fake)
    for fm in ("BAPI_PO_CREATE1", "RFC_ABAP_INSTALL_AND_RUN", "BDC_INSERT", "TABLE_ENTRIES_INSERT"):
        with pytest.raises(ConnectorError) as e:
            c.call(fm)
        assert e.value.kind == "not_allowed"
    assert fake.calls == []  # refused before anything reached SAP
    assert c.test()["system_id"] == "S4T"


def test_the_code_calls_no_other_function_module():
    src = "".join(p.read_text(encoding="utf-8") for p in [Path(connectors.__file__), Path(liveload.__file__)])
    called = set(re.findall(r"""\.call\(\s*["']([A-Z0-9_]+)["']""", src))
    assert called and called <= connectors.ALLOWED_FMS
    assert not re.search(r"BAPI_|BDC_|_INSERT|_UPDATE|_MODIFY|CALL TRANSACTION", src)


def test_rfc_read_joins_field_batches_chunks_and_converts():
    n = 25
    df = pd.DataFrame({"EBELN": [f"45{i:08d}" for i in range(n)], "EBELP": ["00010"] * n, "CPUDT": ["20240115"] * n,
                       **{f"F{i}": [f"v{i}"] * n for i in range(12)}})
    lengths = {"EKBE": {"EBELN": 10, "EBELP": 5, "CPUDT": 8, **{f"F{i}": 60 for i in range(12)}}}
    fake = FakeSAP({"EKBE": df}, lengths, {"EKBE": ["EBELN", "EBELP"]})
    c = connectors.RfcConnector({"client": "204"}, "pw", conn=fake)
    out = pd.concat(c.read_table("EKBE", ["CPUDT", *[f"F{i}" for i in range(12)]], ["EBELN LIKE '45%'"], ["EBELN", "EBELP"], chunk_size=10))
    reads = [kw for fm, kw in fake.calls if fm == "RFC_READ_TABLE"]
    assert len({tuple(f["FIELDNAME"] for f in kw["FIELDS"]) for kw in reads}) >= 2  # several field batches
    assert {kw["ROWSKIPS"] for kw in reads} == {0, 10, 20}  # chunks
    assert len(out) == n and out["EBELP"].iloc[0] == "00010" and out["CPUDT"].iloc[0] == "2024-01-15"
    assert out["F11"].tolist() == ["v11"] * n
    with pytest.raises(ConnectorError, match="no field NOPE"):
        list(c.read_table("EKBE", ["NOPE"], ["EBELN LIKE '45%'"], ["EBELN", "EBELP"]))


def test_sap_errors_become_messages_a_tutor_can_act_on():
    class ABAPApplicationError(Exception):
        key, message = "NOT_AUTHORIZED", "not authorized"

    class LogonError(Exception):
        key, message = "RFC_LOGON_FAILURE", "Name or password is incorrect"

    assert str(connectors._map_error(ABAPApplicationError(), "RFC_READ_TABLE", "CDHDR")) == "No authorization for table CDHDR (S_TABU_NAM)."
    e = connectors._map_error(LogonError(), "logon")
    assert e.kind == "logon" and "password" in str(e).lower() and "incorrect" not in str(e)


def test_network_errors_are_retried_then_reported(monkeypatch):
    class CommunicationError(Exception):
        key, message = "RFC_COMMUNICATION_FAILURE", "partner not reached"

    class Flaky:
        n = 0

        def call(self, fm, **kw):
            Flaky.n += 1
            raise CommunicationError()

    monkeypatch.setattr(connectors.time, "sleep", lambda s: None)
    c = connectors.RfcConnector({"client": "204"}, "pw", conn=Flaky())
    c._connection = lambda: Flaky()  # reconnects get a fresh (still failing) connection
    with pytest.raises(ConnectorError) as e:
        c.call("RFC_PING")
    assert e.value.kind == "network" and Flaky.n == 4  # first try + 3 retries


def test_missing_sdk_is_a_clear_message(monkeypatch):
    import builtins

    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda n, *a, **k: (_ for _ in ()).throw(ImportError()) if n == "pyrfc" else real(n, *a, **k))
    assert not connectors.sdk_available()
    with pytest.raises(ConnectorError) as e:
        connectors.RfcConnector({"client": "204"}, "pw").test()
    assert e.value.kind == "sdk"


# --------------------------------------------------------------------------- template source blocks and loads


def _fixtures(key: str) -> dict[str, pd.DataFrame]:
    """Recorded tables for the mock connector: the synthetic samples, plus SAP key fields they leave out."""
    log = pd.read_csv(config.SAMPLES_DIR / f"sample_{key}_eventlog.csv", dtype=str, keep_default_na=False).replace("", None)
    fr = {k: v.astype("string").copy() for k, v in {"p2p": raw.p2p_tables, "mto": raw.mto_tables}[key](log).items()}
    if key == "p2p":
        fr["EKBE"]["ZEKKN"] = "00"
        fr["EKBE"]["BUZEI"] = [f"{i:04d}" for i in range(len(fr["EKBE"]))]
        fr["BSAK"]["BUZEI"] = [f"{i:03d}" for i in range(len(fr["BSAK"]))]
    else:
        fr["VBAP"]["ERZET"] = None
        for item, head in (("LIPS", "LIKP"), ("VBRP", "VBRK")):
            dates = fr[head].set_index("VBELN")[["ERDAT", "ERZET"]]
            fr[item] = fr[item].join(dates, on="VBELN")
        for name, src in liveload.source(pipeline.get_template("mto")).items():  # fields and tables the sample leaves out
            fr[name] = fr.get(name, pd.DataFrame()).reindex(columns=list(dict.fromkeys([*fr.get(name, pd.DataFrame()).columns, *src["key"], *src["fields"]]))).astype("string")
    return fr


def _cases_events(t, tables):
    log = pipeline.run(t, tables)["log"].drop_duplicates()
    return log.case_id.nunique(), len(log), log.activity.value_counts().to_dict()


@pytest.mark.parametrize("key", ["p2p", "mto"])
def test_full_load_through_the_mock_gives_the_same_log_as_the_tables(key):
    t = pipeline.get_template(key)
    fr = _fixtures(key)
    mock = connectors.MockConnector(fr)
    tables, rows = liveload.extract(mock, t, None, {})
    assert set(tables) == set(liveload.source(t))
    if key == "mto":
        # the MTO load reads course users only (IDs with a hyphen): the sample INSTRUCTOR's case is not loaded
        log = pipeline.run(t, tables)["log"]
        assert not log.case_id.str.startswith("INSTRUCTOR").any()
        full = pipeline.run(t, fr)["log"].drop_duplicates()
        full = full[~full.case_id.str.startswith("INSTRUCTOR")]
        assert _cases_events(t, tables) == (full.case_id.nunique(), len(full), full.activity.value_counts().to_dict())
    else:
        assert _cases_events(t, tables) == _cases_events(t, fr)
    assert all(where for tb, where in mock.calls)  # every read was filtered


def test_all_templates_have_valid_filtered_source_blocks():
    for tid in ("p2p", "o2c", "mto", "mts"):
        src = liveload.source(pipeline.get_template(tid))
        first = next(iter(src.values()))
        assert first.get("where") and not first.get("where_from")  # anchors come first


def test_a_table_without_filter_is_refused():
    t = {"id": "x", "source": {"tables": {"EKPO": {"key": ["EBELN"], "fields": ["MATNR"]}}}}
    with pytest.raises(liveload.LoadError, match="unfiltered"):
        liveload.source(t)


def test_upsert_replaces_by_key_without_duplicates():
    old = pd.DataFrame({"K": ["1", "2"], "V": ["a", "b"]})
    new = pd.DataFrame({"K": ["2", "3", "3"], "V": ["B", "c", "C"]})
    out = liveload.upsert(old, new, ["K"]).sort_values("K")
    assert out.values.tolist() == [["1", "a"], ["2", "B"], ["3", "C"]]


def test_delta_reads_since_the_high_water_mark_minus_overlap_and_picks_up_changes():
    t = pipeline.get_template("p2p")
    fr = _fixtures("p2p")
    tables, _ = liveload.extract(connectors.MockConnector(fr), t, None, {})
    hwm = {tb: liveload.hwm_of(tables[tb], s) for tb, s in liveload.source(t).items() if liveload.hwm_of(tables[tb], s)}
    assert set(hwm) == {"EKPO", "EBAN", "EKBE", "CDHDR", "BSAK"}

    # later in SAP: a new goods receipt for an old PO, and a change document that sets a deletion flag on another one
    po_gr, po_del = fr["EKPO"]["EBELN"].iloc[0], fr["EKPO"]["EBELN"].iloc[1]
    gr = fr["EKBE"].iloc[[0]].copy()
    gr[["BELNR", "VGABE", "BWART", "BUZEI", "EBELN", "EBELP"]] = ["5000999999", "1", "101", "9999", po_gr, fr["EKPO"]["EBELP"].iloc[0]]
    gr["CPUDT"] = "2099-01-02"
    ch = fr["CDHDR"].iloc[[0]].copy()
    ch[["OBJECTID", "CHANGENR", "CHANGE_IND", "UDATE"]] = [po_del, "9999999999", "U", "2099-01-02"]
    later = dict(fr)
    later["EKBE"] = pd.concat([fr["EKBE"], gr], ignore_index=True)
    later["CDHDR"] = pd.concat([fr["CDHDR"], ch], ignore_index=True)
    later["EKPO"] = fr["EKPO"].copy()
    later["EKPO"].loc[later["EKPO"]["EBELN"] == po_del, "LOEKZ"] = "L"

    mock = connectors.MockConnector(later)
    merged, rows = liveload.extract(mock, t, tables, hwm)
    assert sum(merged["EKBE"]["BELNR"] == "5000999999") == 1  # new row, once
    assert len(merged["EKBE"]) == len(fr["EKBE"]) + 1 and len(merged["CDHDR"]) == len(fr["CDHDR"]) + 1  # overlap: no duplicates
    assert (merged["EKPO"].loc[merged["EKPO"]["EBELN"] == po_del, "LOEKZ"] == "L").all()  # old PO re-read
    assert rows["EKBE"] < len(fr["EKBE"])  # delta read, not everything again
    ekbe_reads = [w for tb, w in mock.calls if tb == "EKBE"]
    since = (pd.Timestamp(hwm["EKBE"][:10]) - pd.Timedelta(days=1)).date().isoformat()
    assert any(f"DATE '{since}'" in " ".join(w) for w in ekbe_reads)  # high-water mark minus one day of overlap


class _Denying(connectors.MockConnector):
    denied: set = set()

    def read_table(self, table, *a, **kw):
        if table in self.denied:
            raise ConnectorError("authorization", f"No authorization for table {table} (S_TABU_NAM).")
        return super().read_table(table, *a, **kw)


def test_an_optional_table_without_access_is_left_out_and_read_in_full_later():
    t = pipeline.get_template("mto")
    fr = _fixtures("mto")
    orders = fr["AUFK"].AUFNR[fr["AUFK"].ERNAM.str.contains("-")]
    fr["AFKO"] = pd.DataFrame({"AUFNR": orders, "AUFPL": orders}, dtype="string")
    fr["AFVC"] = pd.DataFrame({"AUFPL": orders, "APLZL": "1", "VORNR": "0010"}, dtype="string").reindex(columns=["AUFPL", "APLZL", "VORNR", "LTXA1", "ARBID", "RUECK", "STEUS", "LOEKZ"])
    c = _Denying(fr)
    c.denied = {"AFVC"}
    denied = {}
    tables, _ = liveload.extract(c, t, None, {}, denied=denied)
    assert list(denied) == ["AFVC"] and "AFVC" not in tables and len(tables["AFKO"]) == len(orders)
    c.denied = set()  # access granted: the next delta run reads the whole table, not only new orders
    tables, _ = liveload.extract(c, t, tables, {}, denied=(denied := {}))
    assert not denied and len(tables["AFVC"]) == len(orders)
    c.denied = {"VBAK"}  # a table that is not optional still fails the run
    with pytest.raises(ConnectorError):
        liveload.extract(c, t, None, {})


def test_a_table_loaded_with_fewer_fields_is_read_again_in_full_and_status_is_always_reread():
    t = pipeline.get_template("mto")
    fr = _fixtures("mto")
    obj = fr["AUFK"].OBJNR[fr["AUFK"].ERNAM.str.contains("-")]
    fr["JEST"] = pd.DataFrame({"OBJNR": obj, "STAT": "I0002", "INACT": None}, dtype="string")
    tables, _ = liveload.extract(connectors.MockConnector(fr), t, None, {})
    hwm = {tb: h for tb, s in liveload.source(t).items() if (h := liveload.hwm_of(tables[tb], s))}
    old = {**tables, "MATDOC": tables["MATDOC"].drop(columns=["MENGE"])}
    fr["JEST"].loc[:, "INACT"] = "X"
    again, rows = liveload.extract(connectors.MockConnector(fr), t, old, hwm)
    assert rows["MATDOC"] == len(tables["MATDOC"]) and "MENGE" in again["MATDOC"]
    assert (again["JEST"].INACT == "X").all() and len(again["JEST"]) == len(tables["JEST"])


def test_utc_and_system_time_marks_stay_in_their_own_zone():
    src = liveload.source(pipeline.get_template("p2p"))
    assert src["EKPO"]["delta"]["tz"] == "UTC" and src["EBAN"]["delta"]["tz"] == "UTC"
    assert {src[t]["delta"]["tz"] for t in ("EKBE", "CDHDR", "BSAK")} == {"system"}
    # the mark is the field's own value: 23:30 UTC on 1 Jan stays 1 Jan (it would be 2 Jan in Berlin)
    df = pd.DataFrame({"CREATIONDATE": ["2024-01-01"], "CREATIONTIME": ["23:30:00"]})
    assert liveload.hwm_of(df, src["EKPO"]) == "2024-01-01 23:30:00"
    assert liveload._since(connectors.RfcConnector({}, None), "CREATIONDATE", pd.Timestamp("2024-01-01").date()) == "CREATIONDATE >= '20240101'"


# --------------------------------------------------------------------------- runs through the API (folder connection)


def _folder(tmp_path: Path, frames: dict[str, pd.DataFrame]) -> Path:
    d = tmp_path / "exports"
    d.mkdir()
    for name, df in frames.items():
        df.to_csv(d / f"SE16N_204_{name}.csv", index=False)
    return d


def test_runs_build_a_dataset_keep_it_on_failure_and_never_return_passwords(client, tmp_path, monkeypatch):
    folder = _folder(tmp_path, _fixtures("p2p"))
    r = client.post("/api/sap/connections", json={"name": "Files 204", "kind": "folder", "params": {"folder": str(folder)}, "templates": ["p2p"]})
    assert r.status_code == 200, r.text
    cid = r.json()["id"]

    out = liveload.run(cid)
    assert out[0]["status"] == "ok" and out[0]["kind"] == "full"
    ds_id = out[0]["dataset_id"]
    ds = client.get(f"/api/datasets/{ds_id}").json()
    assert ds["meta"]["live"]["connection"] == "Files 204"
    n_cases = client.get(f"/api/datasets/{ds_id}/summary").json()["cases"]

    assert liveload.run(cid)[0]["kind"] == "delta"
    v = client.get("/api/sap/connections").json()["connections"][0]
    assert v["last_success"]["status"] == "ok" and {h["table"] for h in v["hwm"]} >= {"EKPO", "EKBE"}

    # a broken source: the run fails, the old event log stays
    for f in folder.iterdir():
        f.unlink()
    folder.rmdir()
    bad = liveload.run(cid, full=True)[0]
    assert bad["status"] == "failed" and "Folder not found" in bad["error"]
    assert client.get(f"/api/datasets/{ds_id}/summary").json()["cases"] == n_cases
    hist = client.get(f"/api/sap/connections/{cid}/runs").json()
    assert [h["status"] for h in hist][:3] == ["failed", "ok", "ok"]

    # RFC connection: the password goes to the keyring (stubbed here) and never comes back
    stored = {}
    import keyring

    monkeypatch.setattr(keyring, "set_password", lambda s, u, p: stored.__setitem__(u, p))
    monkeypatch.setattr(keyring, "get_password", lambda s, u: stored.get(u))
    r = client.post("/api/sap/connections", json={"name": "S4 204", "kind": "rfc", "templates": ["p2p"], "password": "s3cret!",
                                                  "params": {"ashost": "s4.example", "sysnr": "00", "client": "204", "user": "RFC_READ"}})
    assert r.status_code == 200 and "s3cret!" not in r.text and r.json()["has_password"] is True
    assert "s3cret!" not in client.get("/api/sap/connections").text
    assert client.post(f"/api/sap/connections/{r.json()['id']}/test").json()["ok"] is False  # no SDK here: a message, not a crash


def test_one_run_per_connection_at_a_time(tmp_path):
    lock = liveload._locks.setdefault("busy", __import__("threading").Lock())
    lock.acquire()
    try:
        assert liveload.run("busy") == [{"status": "skipped"}]
    finally:
        lock.release()


def test_schedule_respects_active_hours():
    from datetime import datetime

    s = liveload.DEFAULT_SCHEDULE | {"enabled": True}
    assert liveload._due(s, datetime(2026, 12, 7, 9, 0))  # Monday 09:00
    assert not liveload._due(s, datetime(2026, 12, 7, 21, 0))
    assert not liveload._due(s, datetime(2026, 12, 6, 9, 0))  # Sunday
    assert not liveload._due(s | {"enabled": False}, datetime(2026, 12, 7, 9, 0))


# --------------------------------------------------------------------------- consistency with the SE16N exports


@pytest.mark.skipif(not REFERENCE.is_dir(), reason="no SE16N reference exports in data/se16n_reference")
def test_filtered_load_matches_the_se16n_reference():
    t = pipeline.get_template("p2p")
    folder = connectors.FolderConnector(REFERENCE)
    tables, _ = liveload.extract(folder, t, None, {})
    cases, events, acts = _cases_events(t, tables)
    assert (cases, events) == (156, 1995)
    assert acts == _cases_events(t, folder.frames)[2]


# --------------------------------------------------------------------------- integration (real SAP, opt-in)


def _sap_params():
    p = {k: os.environ.get(f"SF_SAP_TEST_{k.upper()}") for k in ("ashost", "sysnr", "client", "user", "lang", "saprouter")}
    return p if p["ashost"] and os.environ.get("SF_SAP_TEST_PASSWD") else None


needs_sap = pytest.mark.skipif(_sap_params() is None or not connectors.sdk_available(), reason="no SAP connection configured")


@needs_sap
def test_live_connection_and_one_row_of_ekpo():
    c = connectors.RfcConnector(_sap_params(), os.environ["SF_SAP_TEST_PASSWD"])
    info = c.test()
    assert info["ok"] and info["system_id"]
    s = liveload.source(pipeline.get_template("p2p"))["EKPO"]
    first = next(iter(c.read_table("EKPO", s["fields"], s["where"], s["key"], chunk_size=1)))
    assert len(first) <= 1


@needs_sap
def test_live_full_and_delta_load_of_p2p_match_the_reference():
    c = connectors.RfcConnector(_sap_params(), os.environ["SF_SAP_TEST_PASSWD"])
    t = pipeline.get_template("p2p")
    tables, _ = liveload.extract(c, t, None, {})
    if REFERENCE.is_dir():
        assert _cases_events(t, tables)[:2] == (156, 1995)
    hwm = {tb: liveload.hwm_of(tables[tb], s) for tb, s in liveload.source(t).items() if liveload.hwm_of(tables[tb], s)}
    again, _ = liveload.extract(c, t, tables, hwm)
    assert _cases_events(t, again)[:2] == _cases_events(t, tables)[:2]


def test_tests_never_open_a_network_connection(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network access in a unit test")

    monkeypatch.setattr(socket.socket, "connect", boom)
    t = pipeline.get_template("p2p")
    liveload.extract(connectors.MockConnector(_fixtures("p2p")), t, None, {})
