import json
import re
from pathlib import Path

import pytest

from conftest import REAL_P2P
from studentflow import conformance, model, store
from studentflow.api.datasets import load_sample

USER_BPMN = Path.home() / "Downloads" / "P2P_204_target_process.bpmn"

# GR -> invoice -> (XOR) -> GR loop for partial deliveries, like the course's target process
LOOP_BPMN = """<?xml version="1.0" encoding="UTF-8"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL" id="d">
<bpmn:process id="p" name="Loop">
<bpmn:startEvent id="s"/><bpmn:task id="a" name="Create Purchase Order"/><bpmn:task id="b" name="Post Goods Receipt"/>
<bpmn:task id="c" name="Enter Invoice"/><bpmn:exclusiveGateway id="g"/><bpmn:task id="d" name="Clear Invoice"/>
<bpmn:parallelGateway id="p1"/><bpmn:task id="x" name="Notify Vendor"/><bpmn:task id="y" name="Archive"/><bpmn:parallelGateway id="p2"/>
<bpmn:endEvent id="e"/>
<bpmn:sequenceFlow id="f1" sourceRef="s" targetRef="a"/><bpmn:sequenceFlow id="f2" sourceRef="a" targetRef="b"/>
<bpmn:sequenceFlow id="f3" sourceRef="b" targetRef="c"/><bpmn:sequenceFlow id="f4" sourceRef="c" targetRef="g"/>
<bpmn:sequenceFlow id="f5" sourceRef="g" targetRef="b" name="no"/><bpmn:sequenceFlow id="f6" sourceRef="g" targetRef="d" name="yes"/>
<bpmn:sequenceFlow id="f7" sourceRef="d" targetRef="p1"/><bpmn:sequenceFlow id="f8" sourceRef="p1" targetRef="x"/>
<bpmn:sequenceFlow id="f9" sourceRef="p1" targetRef="y"/><bpmn:sequenceFlow id="f10" sourceRef="x" targetRef="p2"/>
<bpmn:sequenceFlow id="f11" sourceRef="y" targetRef="p2"/><bpmn:sequenceFlow id="f12" sourceRef="p2" targetRef="e"/>
</bpmn:process></bpmn:definitions>"""


# --------------------------------------------------------------------------- model parsing / structure

def test_parse_bpmn_structure_loops_and_parallel():
    g = model.parse_bpmn(LOOP_BPMN)
    tasks = {t["label"]: t for t in model.tasks(g, LOOP_BPMN)}
    assert list(tasks)[:4] == ["Create Purchase Order", "Post Goods Receipt", "Enter Invoice", "Clear Invoice"]
    assert set(list(tasks)[4:]) == {"Notify Vendor", "Archive"}
    assert tasks["Post Goods Receipt"]["loop"] and tasks["Enter Invoice"]["loop"]
    assert not tasks["Create Purchase Order"]["loop"]
    # both parallel branches are required: neither is optional
    assert not any(t["optional"] for t in tasks.values())


@pytest.mark.parametrize("xml, msg", [
    ("not xml", "not valid XML"),
    ('<root/>', "not a BPMN 2.0 file"),
    ('<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"/>', "no <process>"),
    ('<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"><process><startEvent id="s"/><task id="t1"/><endEvent id="e"/></process></definitions>', "has no name"),
    ('<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"><process><startEvent id="s"/><subProcess id="sp" name="Pay"/></process></definitions>', "Sub-process"),
])
def test_parse_bpmn_errors_are_plain(xml, msg):
    with pytest.raises(model.ModelError, match=re.escape(msg)):
        model.parse_bpmn(xml)


def test_sequence_roundtrip_with_optional_step():
    g = model.sequence_graph([{"activity": "A"}, {"activity": "B", "optional": True}, {"activity": "C"}])
    xml = model.graph_to_bpmn(g, "Seq")
    g2 = model.parse_bpmn(xml)
    tasks = model.tasks(g2, xml)
    assert [t["label"] for t in tasks] == ["A", "B", "C"]
    assert [t["optional"] for t in tasks] == [False, True, False]
    with pytest.raises(model.ModelError, match="appears twice"):
        model.sequence_graph([{"activity": "A"}, {"activity": "a "}])


# --------------------------------------------------------------------------- classification

def _check(seq, steps, limits=None):
    xml = model.graph_to_bpmn(model.sequence_graph([{"activity": s} for s in steps]), "t")
    info = model.petri(xml)
    from pm4py.algo.conformance.alignments.petri_net import algorithm as al
    from pm4py.objects.log.obj import Event, Trace

    tr = Trace()
    for a in seq:
        tr.append(Event({"concept:name": a}))
    res = al.apply_trace(tr, info["net"], info["im"], info["fm"])
    lim = {s: 1 for s in steps} | (limits or {})
    devs, _ = conformance.classify(seq, list(range(len(seq))), res["alignment"], lim, set(info["labels"]),
                                   re.compile(conformance.DEFAULT_REVERSAL, re.I))
    return [(d["class"], d["activity"], d["detail"]) for d in devs]


P2P = ["PR", "RFQ", "PO", "GR", "INV", "PAY"]


def test_classify_conforming_and_allowed_repeats():
    assert _check(P2P, P2P) == []
    assert _check(["PR", "RFQ", "RFQ", "RFQ", "PO", "GR", "INV", "PAY"], P2P, {"RFQ": 3}) == []


def test_classify_wrong_order():
    devs = _check(["PR", "RFQ", "PO", "INV", "GR", "PAY"], P2P)
    assert len(devs) == 1 and devs[0][0] == "wrong_order" and devs[0][1] in ("INV", "GR")


def test_classify_repeated_beyond_limit():
    devs = _check(["PR"] + ["RFQ"] * 5 + ["PO", "GR", "INV", "PAY"], P2P, {"RFQ": 3})
    assert devs == [("extra", "RFQ", "repeated")] * 2


def test_classify_reversal_and_extra_step():
    devs = _check(["PR", "RFQ", "PO", "Change PO", "GR", "Reverse Goods Receipt", "GR", "INV", "PAY"], P2P, {"GR": 2})
    assert ("extra", "Change PO", "not_in_model") in devs
    assert ("reversal", "Reverse Goods Receipt", None) in devs
    assert len(devs) == 2
    # invoice cancelled and entered again: only the cancellation is reported
    assert _check(["PR", "RFQ", "PO", "GR", "INV", "Cancel Invoice", "INV", "PAY"], P2P) == [("reversal", "Cancel Invoice", None)]


def test_classify_out_of_place_on_loop():
    g = model.parse_bpmn(LOOP_BPMN)
    info = model.petri(LOOP_BPMN)
    tl = model.tasks(g, LOOP_BPMN)
    from pm4py.algo.conformance.alignments.petri_net import algorithm as al
    from pm4py.objects.log.obj import Event, Trace

    seq = ["Create Purchase Order", "Enter Invoice", "Post Goods Receipt", "Enter Invoice", "Clear Invoice", "Notify Vendor", "Archive"]
    tr = Trace()
    for a in seq:
        tr.append(Event({"concept:name": a}))
    res = al.apply_trace(tr, info["net"], info["im"], info["fm"])
    lim = conformance.effective_limits(tl, {})
    loop = {t["label"] for t in tl if t["loop"]}
    prev = {t["label"]: (tl[i - 1]["label"] if i else None) for i, t in enumerate(tl)}
    devs, _ = conformance.classify(seq, list(range(len(seq))), res["alignment"], lim, set(info["labels"]),
                                   re.compile(conformance.DEFAULT_REVERSAL, re.I), loop, prev)
    assert [(d["class"], d["activity"], d["expected_after"]) for d in devs] == [("wrong_order", "Enter Invoice", "Post Goods Receipt")]
    # a loop step with a limit: the third receipt is one too many
    seq2 = ["Create Purchase Order"] + ["Post Goods Receipt", "Enter Invoice"] * 3 + ["Clear Invoice", "Notify Vendor", "Archive"]
    tr = Trace()
    for a in seq2:
        tr.append(Event({"concept:name": a}))
    res = al.apply_trace(tr, info["net"], info["im"], info["fm"])
    lim2 = conformance.effective_limits(tl, {"Post Goods Receipt": 2})
    devs, _ = conformance.classify(seq2, list(range(len(seq2))), res["alignment"], lim2, set(info["labels"]),
                                   re.compile(conformance.DEFAULT_REVERSAL, re.I), loop, prev)
    assert [(d["class"], d["activity"], d["event_idx"]) for d in devs] == [("extra", "Post Goods Receipt", 5)]


def test_classify_missing_vs_not_reached():
    assert _check(["RFQ", "PO", "GR", "INV", "PAY"], P2P) == [("missing", "PR", None)]
    assert _check(["PR", "RFQ", "PO"], P2P) == [("missing", "GR", "not_reached"), ("missing", "INV", "not_reached"), ("missing", "PAY", "not_reached")]


# --------------------------------------------------------------------------- samples: the planted issues

def _deviating(ds_id):
    with __import__("studentflow.db", fromlist=["cursor"]).cursor() as cur:
        rows = cur.execute(
            f"""SELECT c.sf_student, list(DISTINCT d.class ORDER BY d.class)
                FROM {conformance.dv(ds_id)} d JOIN {store.cs(ds_id)} c USING (case_id) GROUP BY 1"""
        ).fetchall()
    return {r[0]: r[1] for r in rows}


def test_p2p_sample_finds_exactly_the_planted_issues():
    ds = store.get_dataset(load_sample("p2p")["dataset_id"])
    got = _deviating(ds["id"])
    assert got == {
        "LEARN-703": ["missing"],                 # PO without PR
        "LEARN-707": ["wrong_order"],             # invoice before GR
        "LEARN-712": ["extra"],                   # 6 RFQs, 3 allowed
        "LEARN-716": ["reversal"],                # GR reversed and re-posted (2 receipts allowed)
        "LEARN-721": ["missing"],                 # stopped after PO
        "LEARN-730": ["reversal"],                # invoice cancelled and entered again (the redo is the fix)
        "LEARN-734": ["missing"],                 # payment missing
    }
    detail = conformance.case_deviations(ds, "4500000116-10")  # LEARN-716
    rev = [d for d in detail["deviations"] if d["class"] == "reversal"][0]
    assert rev["activity"] == "Reverse Goods Receipt" and rev["document_number"] and rev["resource"] == "LEARN-716"


def test_mto_sample_finds_planted_issues():
    ds = store.get_dataset(load_sample("mto")["dataset_id"])
    got = _deviating(ds["id"])
    expected = {"BPRO-04": ["missing"], "BPRO-09": ["missing"], "BPRO-13": ["missing"], "BPRO-17": ["extra"],
                "BPRO-21": ["reversal"], "BPRO-26": ["missing"], "BPRO-35": ["wrong_order"]}
    for k, v in expected.items():
        assert got[k] == v, k
    # 05 and 40 abandoned their first attempt after MRP; nobody else deviates
    assert set(got) == set(expected) | {"BPRO-05", "BPRO-40"}
    with __import__("studentflow.db", fromlist=["cursor"]).cursor() as cur:
        miss = cur.execute(f"""SELECT d.activity, d.detail FROM {conformance.dv(ds['id'])} d JOIN {store.cs(ds['id'])} c USING (case_id)
                               WHERE c.sf_student = 'BPRO-09'""").fetchall()
    assert miss == [("Confirm Operation 0020 (Engine)", None)]


# --------------------------------------------------------------------------- API, filters, overview

def test_api_model_lifecycle_and_filters(client):
    ds = client.post("/api/samples/p2p").json()["dataset_id"]
    m = client.get(f"/api/datasets/{ds}/model").json()["model"]
    assert m["kind"] == "sequence" and m["tasks"][1]["limit"] == 3 and {u["activity"] for u in m["unmatched_log"]} == {"Reverse Goods Receipt", "Cancel Invoice"}

    res = client.get(f"/api/datasets/{ds}/conformance").json()
    assert res["summary"]["fit"] == 44 and res["summary"]["cases"] == 51
    assert sum(b["cases"] for b in res["fitness_hist"]) == 51
    assert client.get(f"/api/datasets/{ds}/overview").json()["tiles"]["conformance_rate"] == pytest.approx(44 / 51)

    f = {"conformance": "deviating"}
    assert client.get(f"/api/datasets/{ds}/summary", params={"f": json.dumps(f)}).json()["cases"] == 7
    f = {"conds": [{"label": "x", "cond": {"deviation": {"class": "wrong_order"}}}]}
    rows = client.get(f"/api/datasets/{ds}/cases", params={"f": json.dumps(f)}).json()["rows"]
    assert [r["sf_student"] for r in rows] == ["LEARN-707"] and rows[0]["n_dev"] == 1
    detail = client.get(f"/api/datasets/{ds}/cases/{rows[0]['case_id']}").json()
    assert detail["conformance"]["deviations"][0]["class"] == "wrong_order"

    # tighter limit -> more deviations; download/upload keeps the steps
    client.patch(f"/api/datasets/{ds}/model", json={"limits": {"Create RFQ": 1}})
    assert client.get(f"/api/datasets/{ds}/conformance").json()["summary"]["fit"] < 44
    xml = client.get(f"/api/datasets/{ds}/model.bpmn").content
    up = client.post(f"/api/datasets/{ds}/model/bpmn", files={"file": ("t.bpmn", xml)}).json()["model"]
    assert [t["label"] for t in up["tasks"]] == [t["label"] for t in m["tasks"]] and up["kind"] == "bpmn"

    bad = client.post(f"/api/datasets/{ds}/model/bpmn", files={"file": ("t.bpmn", b"<x/>")})
    assert bad.status_code == 422 and "BPMN" in bad.json()["detail"]
    bad = client.post(f"/api/datasets/{ds}/model/sequence", json={"name": "x", "steps": []})
    assert bad.status_code == 422

    client.delete(f"/api/datasets/{ds}/model")
    assert client.get(f"/api/datasets/{ds}/overview").json()["tiles"]["conformance_rate"] is None
    assert client.get(f"/api/datasets/{ds}/summary", params={"f": json.dumps({"conformance": "fit"})}).json()["cases"] == 51
    assert client.get(f"/api/datasets/{ds}/options").json()["has_model"] is False

    sug = client.get(f"/api/datasets/{ds}/model/suggest").json()
    assert sug["steps"][0]["activity"] == "Create Purchase Requisition" and sug["limits"]["Create RFQ"] == 3


@pytest.mark.skipif(not (REAL_P2P.exists() and USER_BPMN.exists()), reason="real data not on this machine")
def test_real_log_against_course_bpmn():
    from studentflow.api.uploads import import_frame
    from studentflow.ingest import eventlog
    from studentflow.ingest.readers import read_table

    df = read_table(REAL_P2P)
    ds = store.get_dataset(import_frame(df, eventlog.suggest_mapping(df), "r", "P2P")["dataset_id"])
    conformance.save_model(ds, name="t", kind="bpmn", bpmn=USER_BPMN.read_text(encoding="utf-8"),
                           limits={"Create RFQ": 3, "Maintain Quotation": 3, "Reject Quotation": 2})
    res = conformance.results(ds, {})
    rows = {(r["class"], r["activity"], r["detail"]): r["cases"] for r in res["table"]}
    assert rows[("missing", "Create Purchase Requisition", None)] == df.loc[df["has_pr"] == "no", "case_id"].nunique()
    assert rows[("extra", "Create RFQ", "repeated")] == 40
    # invoice before goods receipt: the invoice sits on the GR/invoice loop, so it shows as out of place
    from studentflow.db import cursor

    with cursor() as cur:
        got = {r[0] for r in cur.execute(
            f"""SELECT DISTINCT case_id FROM {conformance.dv(ds['id'])}
                WHERE class = 'wrong_order' AND activity = 'Enter Invoice' AND after = 'Create Purchase Order'""").fetchall()}
    assert got == set(df.loc[df["invoice_before_gr"] == "yes", "case_id"])
