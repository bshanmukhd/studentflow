import json

import pandas as pd
import pytest

from conftest import REAL_P2P
from studentflow import kpi, store
from studentflow.api.datasets import load_sample
from studentflow.conditions import ConditionError, compile_cond


def make(rows):
    """Tiny dataset: rows of (case, activity, 'YYYY-MM-DD HH:MM')."""
    df = pd.DataFrame(rows, columns=["case_id", "activity", "ts"])
    df["ts"] = pd.to_datetime(df["ts"])
    for c in ("resource", "document_number", "document_type"):
        df[c] = pd.Series(pd.NA, index=df.index, dtype="string")
    df["vendor"] = df["case_id"].map({"A": "V1", "B": "V1", "C": "V2", "D": "V2"})
    return store.get_dataset(store.create_dataset(df, "t", "eventlog", settings={"end_activities": ["Pay"]}))


@pytest.fixture
def ds():
    return make([
        ("A", "PR", "2024-01-01 08:00"), ("A", "PO", "2024-01-01 09:00"), ("A", "GR", "2024-01-01 10:00"),
        ("A", "Inv", "2024-01-01 11:00"), ("A", "Pay", "2024-01-02 23:59"),
        ("B", "PO", "2024-02-01 08:00"), ("B", "Inv", "2024-02-01 09:00"), ("B", "GR", "2024-02-03 09:00"),
        ("B", "GR", "2024-02-04 09:00"), ("B", "Pay", "2024-02-05 23:59"),
        ("C", "PR", "2024-02-10 08:00"), ("C", "PO", "2024-02-10 08:30"),
        ("D", "PO", "2024-05-01 08:00"), ("D", "PR", "2024-05-01 09:00"), ("D", "Reverse GR", "2024-05-02 09:00"),
    ])


def share(ds, cond, of=None):
    d = {"type": "share", "cond": cond} | ({"of": of} if of else {})
    return kpi.value(ds, d, {})


def test_has_and_not_has(ds):
    assert share(ds, {"has": "GR"})["numerator"] == 2
    assert share(ds, {"not_has": "PR"})["numerator"] == 1  # B


def test_maverick_buying_not_preceded(ds):
    # B has no PR at all, D's PR comes after the PO
    assert share(ds, {"not_preceded": {"a": "PO", "b": "PR"}})["numerator"] == 2


def test_before(ds):
    assert share(ds, {"before": {"a": "Inv", "b": "GR"}})["numerator"] == 1  # B
    assert share(ds, {"before": {"a": "GR", "b": "Inv"}})["numerator"] == 1  # A


def test_rework_and_partial_delivery(ds):
    assert share(ds, {"count_ge": {"activity": "GR", "n": 2}})["numerator"] == 1
    assert share(ds, {"count_ge": {"activity": None, "n": 2}})["numerator"] == 1


def test_stopped_after_and_complete(ds):
    v = share(ds, {"and": [{"last_is": "PO"}, "incomplete"]})
    assert v["numerator"] == 1 and v["n"] == 4  # C
    assert share(ds, "complete")["value"] == pytest.approx(0.5)


def test_reversal_pattern(ds):
    assert share(ds, {"any_match": "revers|cancel"})["numerator"] == 1


def test_share_with_denominator(ds):
    v = share(ds, {"has": "GR"}, of={"has": "PO"})
    assert v["n"] == 4 and v["numerator"] == 2


def test_between_duration_median(ds):
    d = {"type": "duration", "measure": {"between": {"from": "PO", "to": "GR"}}, "agg": "median"}
    v = kpi.value(ds, d, {})
    # A: 1 h, B: 49 h (first GR) -> median 25 h; C and D have no GR
    assert v["n"] == 2 and v["value"] == pytest.approx(25 * 3600)
    d["measure"]["between"]["to_occ"] = "last"
    assert kpi.value(ds, d, {})["value"] == pytest.approx((3600 + 73 * 3600) / 2)


def test_between_gt_and_negative_durations_ignored(ds):
    assert share(ds, {"between_gt": {"from": "PO", "to": "GR", "seconds": 86400}})["numerator"] == 1
    d = {"type": "duration", "measure": {"between": {"from": "GR", "to": "Inv"}}, "agg": "mean"}
    assert kpi.value(ds, d, {})["n"] == 1  # B's invoice is before GR -> not counted


def test_breakdown_by_attribute_and_month(ds):
    d = {"type": "share", "cond": {"has": "PR"}, "better": "higher"}
    b = kpi.breakdown(ds, d, "vendor", {})
    assert {g["key"]: g["value"] for g in b["groups"]} == {"V1": 0.5, "V2": 1.0}
    assert b["groups"][0]["key"] == "V1"  # worst first
    ts = kpi.timeseries(ds, d, "month", {})
    assert [p["key"] for p in ts["points"]] == ["2024-01", "2024-02", "2024-05"]


def test_invalid_condition():
    with pytest.raises(ConditionError):
        compile_cond({"id": "x", "settings": {}}, {"nonsense": 1})


def test_library_binds_to_sample():
    p2p = store.get_dataset(load_sample("p2p")["dataset_id"])
    ids = {k["id"] for k in kpi.predefined(p2p)}
    assert {"maverick_buying", "invoice_before_gr", "stopped_after_po", "rfq_repeated"} <= ids
    assert "goods_issue_missing" not in ids  # MTO-only
    vals = {k["id"]: k for k in kpi.values(p2p, {})}
    assert vals["maverick_buying"]["numerator"] == 1  # LEARN-703
    assert vals["invoice_before_gr"]["numerator"] == 1  # LEARN-707
    assert vals["partial_delivery"]["numerator"] == 2  # LEARN-738 (two GRs) and LEARN-716 (GR posted again)
    assert vals["stopped_after_po"]["numerator"] == 1  # LEARN-721
    assert vals["rfq_repeated"]["numerator"] == 1  # LEARN-712


def test_api_custom_kpi_and_issue_filter(client):
    ds = client.post("/api/samples/mto").json()["dataset_id"]
    new = {"name": "Uses MRP once", "type": "share", "cond": {"not": {"count_ge": {"activity": "Run MRP", "n": 2}}}}
    saved = client.post(f"/api/datasets/{ds}/kpis", json={"kpi": new}).json()
    listed = client.get(f"/api/datasets/{ds}/kpis").json()["kpis"]
    mine = next(k for k in listed if k["id"] == saved["id"])
    assert mine["numerator"] == 52
    assert client.post(f"/api/datasets/{ds}/kpis", json={"kpi": {"name": "x", "type": "share", "cond": {"bad": 1}}}).status_code == 422
    ov = client.get(f"/api/datasets/{ds}/overview").json()
    issue = next(i for i in ov["top_issues"] if i["id"] == "goods_issue_missing")
    f = {"conds": [{"label": "x", "cond": issue["cond"]}]}
    cases = client.get(f"/api/datasets/{ds}/cases", params={"f": json.dumps(f)}).json()
    assert [r["sf_student"] for r in cases["rows"]] == ["BPRO-04"]
    assert client.delete(f"/api/datasets/{ds}/kpis/{saved['id']}").status_code == 200
    assert client.delete(f"/api/datasets/{ds}/kpis/throughput").status_code == 404


@pytest.mark.skipif(not REAL_P2P.exists(), reason="real data not on this machine")
def test_real_kpis_match_source_flags():
    from studentflow.api.uploads import import_frame
    from studentflow.ingest import eventlog
    from studentflow.ingest.readers import read_table

    df = read_table(REAL_P2P)
    ds = store.get_dataset(import_frame(df, eventlog.suggest_mapping(df), "r", "P2P")["dataset_id"])
    v = {k["id"]: k for k in kpi.values(ds, {})}
    assert v["maverick_buying"]["numerator"] == df.loc[df["has_pr"] == "no", "case_id"].nunique()
    assert v["invoice_before_gr"]["numerator"] == df.loc[df["invoice_before_gr"] == "yes", "case_id"].nunique()
