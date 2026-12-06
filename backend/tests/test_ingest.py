import io
import json

import pandas as pd
import pytest

from conftest import REAL_P2P
from studentflow.ingest import eventlog
from studentflow.ingest.readers import ReadError, parse_timestamps, read_table
from studentflow.store import semester_of

CSV = """case_id;activity;timestamp;user;document_number;vendor;amount
A;Create PO;22.10.2023 07:42:41;LEARN-701;4500000001;V1;100,5
A;Post GR;22.10.2023 07:50:00;LEARN-701;5000000001/2023;V1;100,5
A;Create PO;22.10.2023 07:42:41;LEARN-701;4500000001;V1;100,5
B;Post GR;23.10.2023 09:00:00;LEARN-702;5000000002/2023;V2;10
B;Create PO;23.10.2023 08:00:00;LEARN-702;4500000002;V2;10
B;Pay;23.10.2023;;1500000001;V2;10
C;Create PO;not a date;LEARN-703;4500000003;V3;5
;Create PO;24.10.2023 08:00:00;LEARN-704;4500000004;V4;5
"""


@pytest.fixture
def df(tmp_path):
    p = tmp_path / "log.csv"
    p.write_text(CSV, encoding="utf-8")
    return read_table(p)


def test_reader_detects_semicolon_and_blank_values(df):
    assert list(df.columns)[:3] == ["case_id", "activity", "timestamp"]
    assert len(df) == 8
    assert df["user"].isna().sum() == 1


def test_reader_rejects_unknown_type(tmp_path):
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF")
    with pytest.raises(ReadError, match="Unsupported"):
        read_table(p)


def test_german_dates_are_day_first():
    s, fmt = parse_timestamps(pd.Series(["03.04.2024 10:00:00", "12.04.2024"]))
    assert s.iloc[0] == pd.Timestamp("2024-04-03 10:00:00")
    assert "day-first" in fmt


def test_suggest_mapping(df):
    m = eventlog.suggest_mapping(df)
    assert m["case_id"] == "case_id" and m["activity"] == "activity" and m["timestamp"] == "timestamp"
    assert m["resource"] == "user" and m["document_number"] == "document_number"
    assert m["attributes"] == ["vendor", "amount"]


def test_quality_report_counts(df):
    m = eventlog.suggest_mapping(df)
    q = eventlog.quality_report(df, m)
    checks = {c["id"]: c for c in q["checks"]}
    assert checks["missing_case_id"]["count"] == 1
    assert checks["unparseable_timestamp"]["count"] == 1
    assert checks["duplicate_rows"]["count"] == 1
    assert checks["out_of_order"]["count"] == 2  # B: Create PO and Pay listed after later events
    assert checks["out_of_order"]["affected_cases"] == 1
    assert checks["date_only"]["count"] == 1
    assert q["cases"] == 2 and q["events"] == 5
    assert q["importable"]


def test_attribute_levels(df):
    m = eventlog.suggest_mapping(df)
    prof = {p["column"]: p for p in eventlog.attribute_profile(df, "case_id", ["vendor", "amount"])}
    assert prof["vendor"]["level"] == "case"


def test_event_level_attribute_detected():
    d = pd.DataFrame({"case_id": ["A", "A", "B"], "doc": ["1", "2", "3"]})
    assert eventlog.attribute_profile(d, "case_id", ["doc"])[0]["level"] == "event"


@pytest.mark.parametrize(
    "ts,label",
    [("2023-10-01", "WS 2023/24"), ("2024-03-31", "WS 2023/24"), ("2024-04-01", "SS 2024"), ("2024-09-30", "SS 2024")],
)
def test_semester(ts, label):
    assert semester_of(pd.Timestamp(ts)) == label


def test_upload_wizard_end_to_end(client):
    r = client.post("/api/uploads", files={"files": ("log.csv", io.BytesIO(CSV.encode()), "text/csv")})
    assert r.status_code == 200, r.text
    up = r.json()
    f = up["files"][0]
    assert f["kind"] == "eventlog" and f["rows"] == 8
    body = {"file": f["name"], "mapping": f["suggested_mapping"]}
    a = client.post(f"/api/uploads/{up['upload_id']}/analyze", json=body).json()
    assert a["errors"] == [] and a["quality"]["cases"] == 2
    imp = client.post(f"/api/uploads/{up['upload_id']}/import", json=body | {"name": "t", "process": "P2P"}).json()
    assert imp["cases"] == 2 and imp["events"] == 5
    ds = imp["dataset_id"]
    cases = client.get(f"/api/datasets/{ds}/cases").json()
    assert cases["total"] == 2
    detail = client.get(f"/api/datasets/{ds}/cases/B").json()
    assert [e["activity"] for e in detail["events"]] == ["Pay", "Create PO", "Post GR"]  # date-only = midnight


def test_analyze_reports_missing_role(client):
    r = client.post("/api/uploads", files={"files": ("log.csv", io.BytesIO(CSV.encode()), "text/csv")}).json()
    m = r["files"][0]["suggested_mapping"] | {"timestamp": None}
    a = client.post(f"/api/uploads/{r['upload_id']}/analyze", json={"file": "log.csv", "mapping": m}).json()
    assert "missing_role:timestamp" in a["errors"]


def test_unreadable_upload_gives_plain_message(client):
    r = client.post("/api/uploads", files={"files": ("x.docx", io.BytesIO(b"abc"), "application/octet-stream")})
    assert r.status_code == 422
    assert "Unsupported file type" in r.json()["detail"]


def test_filters_and_settings(client):
    imp = client.post("/api/samples/p2p").json()
    ds = imp["dataset_id"]
    f = lambda x: {"f": json.dumps(x)}  # noqa: E731
    total = client.get(f"/api/datasets/{ds}/summary").json()["cases"]
    no_pr = client.get(f"/api/datasets/{ds}/summary", params=f({"not_has": ["Create Purchase Requisition"]})).json()["cases"]
    assert total == 51 and no_pr == 1
    assert client.get(f"/api/datasets/{ds}/summary", params=f({"instructor": "exclude"})).json()["cases"] == 50
    assert client.get(f"/api/datasets/{ds}/summary", params=f({"status": "complete"})).json()["cases"] == 49
    # change what "complete" means: now invoice entered is enough
    client.patch(f"/api/datasets/{ds}", json={"settings": {"end_activities": ["Enter Invoice"]}})
    assert client.get(f"/api/datasets/{ds}/summary", params=f({"status": "complete"})).json()["cases"] == 50
    edge = client.get(f"/api/datasets/{ds}/summary", params=f({"edge": ["Enter Invoice", "Post Goods Receipt"]})).json()
    assert edge["cases"] == 1  # LEARN-707, invoice before GR


@pytest.mark.skipif(not REAL_P2P.exists(), reason="real data not on this machine")
def test_real_p2p_log_counts(client):
    with open(REAL_P2P, "rb") as fh:
        up = client.post("/api/uploads", files={"files": ("P2P_204_combined_log.csv", fh, "text/csv")}).json()
    f = up["files"][0]
    imp = client.post(
        f"/api/uploads/{up['upload_id']}/import",
        json={"file": f["name"], "mapping": f["suggested_mapping"], "name": "real"},
    ).json()
    assert imp["cases"] == 156 and imp["events"] == 1995
