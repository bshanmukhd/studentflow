import json
from pathlib import Path

import pytest

from studentflow import diagnosis, students

EXPECTED = json.loads((Path(__file__).parents[2] / "samples" / "expected_issues.json").read_text(encoding="utf-8"))

# planted issue in the sample generator -> diagnosis rule that must explain it (None = allowed, no issue)
PLANTED_TO_RULE = {
    "po_without_pr": "po_without_pr",
    "invoice_before_gr": "invoice_before_gr",
    "rfq_repeated": "rfq_repeated",
    "gr_reversed": "reversal",
    "stopped_after_po": "stopped",
    "long_gap_po_gr": "long_gap_po_gr",
    "invoice_cancelled": "reversal",
    "payment_missing": {"stopped", "payment_missing"},  # P2P: generic; O2C: its own rule
    "partial_delivery": None,
    "goods_issue_missing": "goods_issue_missing",
    "operation_not_confirmed": {"operation_not_confirmed", "mts_operation_not_confirmed"},
    "mrp_repeated": "step_repeated",
    "goods_issue_reversed": "reversal",
    "billing_missing": "stopped",
    "long_gap_so_mrp": "long_gap_so_mrp",
    "wrong_order_motorbike_before_engine_gr": "wrong_order",
    # order-to-cash
    "no_quotation": "no_quotation",
    "billing_before_gi": "billing_before_gi",
    "billing_cancelled": "reversal",
    "gi_reversed": "reversal",
    "stopped_after_delivery": "goods_issue_missing",
    "so_changed": "extra_step",
    # make-to-stock
    "gi_missing": "mts_gi_missing",
    "gr_before_confirmation": "gr_before_confirmation",
    "confirmation_cancelled": "reversal",
    "not_completed": "stopped",
    "partial_gr": None,
    "not_released_first": "not_released_first",
}


def _sample(client, key):
    return client.post(f"/api/samples/{key}").json()["dataset_id"]


@pytest.mark.parametrize("key", ["p2p", "mto", "o2c", "mts"])
def test_every_planted_issue_is_diagnosed(client, key):
    ds = _sample(client, key)
    for student, planted in EXPECTED[key].items():
        r = client.get(f"/api/datasets/{ds}/students/{student}").json()
        rules = {i["rule"] for i in r["issues"]}
        for p in planted:
            want = PLANTED_TO_RULE[p]
            if want is None:
                assert not any(i["severity"] in ("high", "medium") for i in r["issues"]), (student, rules)
            else:
                assert rules & ({want} if isinstance(want, str) else want), (student, p, rules)


# --------------------------------------------------------------------------- three known students, end to end

def test_learn_703_po_without_pr(client):
    ds = _sample(client, "p2p")
    r = client.get(f"/api/datasets/{ds}/students/703").json()  # number-only lookup
    assert r["student"] == "LEARN-703" and r["status"] == "complete_issues"
    (i,) = [i for i in r["issues"] if i["rule"] == "po_without_pr"]
    assert i["severity"] == "high" and i["tcode"] == "ME51N"
    assert i["message"]["en"] == "PO 4500000103 was created without a purchase requisition."
    assert i["message"]["de"] == "Bestellung 4500000103 wurde ohne Bestellanforderung angelegt."
    pr = next(c for c in r["checklist"] if c["label"] == "Create Purchase Requisition")
    assert pr["state"] == "missing"
    # the generic conformance sentence is suppressed: one explanation per problem
    assert [x["rule"] for x in r["issues"]] == ["po_without_pr"]


def test_bpro_04_goods_issue_missing(client):
    ds = _sample(client, "mto")
    r = client.get(f"/api/datasets/{ds}/students/BPRO-04").json()
    assert r["status"] == "incomplete"
    (i,) = [i for i in r["issues"] if i["rule"] == "goods_issue_missing"]
    assert i["tcode"] == "VL02N"
    assert i["message"]["en"] == "Goods issue for delivery 80000104 was never posted."
    assert i["fix"]["de"] == "Warenausgang zur Lieferung buchen."


def test_bpro_09_operation_not_confirmed(client):
    ds = _sample(client, "mto")
    r = client.get(f"/api/datasets/{ds}/students/bpro-09").json()  # case-insensitive
    assert r["student"] == "BPRO-09"
    (i,) = [i for i in r["issues"] if i["rule"] == "operation_not_confirmed"]
    assert i["tcode"] == "CO11N"
    assert i["message"]["en"] == "Operation 0020 of production order 1000417 (Engine) is not confirmed."


# --------------------------------------------------------------------------- report details

def test_report_checklist_lanes_and_comparison(client):
    ds = _sample(client, "p2p")
    r = client.get(f"/api/datasets/{ds}/students/LEARN-707").json()
    states = {c["label"]: c["state"] for c in r["checklist"]}
    # the alignment may blame either side of the swapped pair
    assert {states["Post Goods Receipt"], states["Enter Invoice"]} == {"wrong_order", "done"}
    assert states["Create RFQ"] == "done"
    for c in r["checklist"]:
        if c["state"] == "done":
            assert c["events"][0]["ts"] and c["events"][0]["resource"] in ("LEARN-707", None)  # payment run has no user
    assert r["checklist"][0]["events"][0]["document_number"] == "10000106/10"
    marks = [l["mark"] for l in r["lanes"]]
    assert "expected_here" in marks and "wrong_order" in marks
    t = r["compare"]["throughput"]
    assert t["p10"] <= t["median"] <= t["p90"] and t["value"] > t["median"]
    assert len(r["events"]) == r["n_events"]


def test_report_not_found_and_not_started(client):
    ds = _sample(client, "p2p")
    assert client.get(f"/api/datasets/{ds}/students/NOBODY-1").status_code == 404
    client.patch(f"/api/datasets/{ds}", json={"settings": {"roster": ["LEARN-701..755"]}})
    r = client.get(f"/api/datasets/{ds}/students/LEARN-755").json()
    assert r["status"] == "not_started" and r["cases"] == []


def test_csv_export_en_and_de(client):
    ds = _sample(client, "p2p")
    en = client.get(f"/api/datasets/{ds}/students/LEARN-703/report.csv").text
    assert "PO 4500000103 was created without a purchase requisition." in en and "ME51N" in en
    de = client.get(f"/api/datasets/{ds}/students/LEARN-703/report.csv", params={"lang": "de"})
    assert de.text.startswith("﻿") and ";" in de.text.splitlines()[0]
    assert "LEARN-703" in de.headers["content-disposition"]


# --------------------------------------------------------------------------- search and cohort

def test_search(client):
    ds = _sample(client, "p2p")
    s = lambda q: client.get(f"/api/datasets/{ds}/students/search", params={"q": q}).json()  # noqa: E731
    assert s("703")[0]["student"] == "LEARN-703"
    assert s("LEARN-703")[0]["student"] == "LEARN-703"
    assert {x["student"] for x in s("learn-71")} >= {"LEARN-710", "LEARN-719"}
    hit = s("4500000116")[0]
    assert hit["student"] == "LEARN-716" and hit["match"] == "document"
    assert s("") == []


def test_cohort(client):
    ds = _sample(client, "p2p")
    client.patch(f"/api/datasets/{ds}", json={"settings": {"roster": ["LEARN-701..752"]}})
    co = client.get(f"/api/datasets/{ds}/cohort").json()
    by = {s["student"]: s for s in co["students"]}
    assert co["status_counts"] == {"complete": 46, "complete_issues": 3, "incomplete": 2, "not_started": 2}
    assert len(co["steps"]) == 8 and all(len(s["cells"]) == 8 for s in co["students"])
    assert by["LEARN-703"]["cells"][0] == "missing" and by["LEARN-703"]["issues"]["high"] == 1
    assert by["LEARN-721"]["status"] == "incomplete" and by["LEARN-721"]["cells"][-1] == "not_reached"
    assert by["LEARN-752"]["status"] == "not_started"
    assert by["LEARN-715"]["pct_done"] == 1.0
    # filters narrow the cohort
    f = json.dumps({"students": ["LEARN-703", "LEARN-707"]})
    assert len(client.get(f"/api/datasets/{ds}/cohort", params={"f": f}).json()["students"]) >= 2


def test_roster_ranges():
    assert students.roster({"roster": ["LEARN-701..703", "X-9"]}) == ["LEARN-701", "LEARN-702", "LEARN-703", "X-9"]
    assert students.roster({"roster": "BPRO-08..10"}) == ["BPRO-08", "BPRO-09", "BPRO-10"]


# --------------------------------------------------------------------------- rule file

def test_rules_validate_and_bad_rules_report_plainly(tmp_path, monkeypatch, client):
    ds = _sample(client, "p2p")
    assert client.get(f"/api/datasets/{ds}/diagnosis/rules").json()["rules"]
    bad = tmp_path / "diagnosis.yaml"
    bad.write_text("rules:\n  - id: x\n    type: nonsense\n    severity: high\n    message: {en: a, de: b}\n")
    monkeypatch.setattr(diagnosis, "rules_path", lambda: bad)
    res = client.get(f"/api/datasets/{ds}/cohort")
    assert res.status_code == 422 and "nonsense" in res.json()["detail"]


def test_duration_parsing():
    assert diagnosis.parse_duration("24h") == 86400
    assert diagnosis.parse_duration("90min") == 5400
    assert diagnosis.parse_duration("3d") == 3 * 86400
    assert diagnosis.fmt_duration(2 * 86400 + 3 * 3600) == "2 d 3 h"


def test_stuck_students_are_flagged(client):
    ds = client.post("/api/samples/p2p").json()["dataset_id"]
    c = client.get(f"/api/datasets/{ds}/cohort").json()
    stuck = [s for s in c["students"] if s["stuck"]]
    assert c["stuck"] == len(stuck) and c["stuck_days"] == 7
    assert all(s["status"] == "incomplete" and s["idle_days"] > 7 for s in stuck)
    client.patch(f"/api/datasets/{ds}", json={"settings": {"stuck_days": 100000}})
    assert client.get(f"/api/datasets/{ds}/cohort").json()["stuck"] == 0
