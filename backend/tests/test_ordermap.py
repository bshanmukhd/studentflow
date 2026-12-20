"""Documents per sales order for the student page's process map."""

import pytest

from studentflow import course, ordermap
from studentflow.samples import course as synth

from test_course import NOW, _cfg


@pytest.fixture(scope="module")
def result():
    return course.analyse(synth.tables(NOW), _cfg(), now=NOW)


def _map(res, user, run, i=-1):
    return res["attempts"][(user, run)][i]["map"]


def test_two_sales_orders_one_complete_one_stuck_after_the_purchase_order(result):
    first, second = result["attempts"][("BPRO-14", "tutorial")]
    assert (first["status"], second["status"]) == ("complete", "stuck")
    docs = second["map"]["docs"]
    assert docs["so"][0]["number"] == second["sales_order"] != first["sales_order"]
    assert len(docs["pr"]) == 2 and sorted(p["po"] is None for p in docs["pr"]) == [False, True]  # one not converted
    assert [p["gr"] for p in docs["po"]] == ["open"] and "prod" not in docs
    # the first order's documents stay with the first order
    assert not {p["number"] for p in docs["po"]} & {p["number"] for p in first["map"]["docs"]["po"]}


def test_documents_are_linked_by_account_assignment_else_by_material(result):
    linked = _map(result, "BPRO-01", "tutorial")["docs"]
    fallback = _map(result, "BPRO-14", "project")["docs"]
    for step in ("pr", "po", "prod"):
        assert {x["match"] for x in linked[step]} == {"account"}
        assert {x["match"] for x in fallback[step]} == {"material"}
    assert result["attempts"][("BPRO-14", "project")][-1]["status"] == "complete"


def test_purchase_order_details_and_a_reversed_receipt(result):
    docs = _map(result, "BPRO-12", "tutorial")["docs"]
    po = docs["po"][0]
    assert (po["qty"], po["unit"], po["net"], po["vendor"]) == (10.0, "EA", 250.0, "0000100001")
    assert "reversed" in {p["gr"] for p in docs["po"]}
    assert {m["state"] for m in docs["gr_po"]} >= {"reversed", "reversal"}


def test_production_order_with_an_unconfirmed_operation(result):
    prod = _map(result, "BPRO-11", "project")["docs"]["prod"]
    last = prod[-1]
    assert last["ops_done"] < last["ops_total"] == 2 and "REL" in last["status"]
    assert (last["qty"], last["delivered"], last["unit"]) == (10.0, 10.0, "EA")


def test_mrp_requisitions_count_for_both_steps(result):
    docs = _map(result, "BPRO-01", "tutorial")["docs"]
    assert len(docs["mrp"]) == len(docs["pr"]) == 2 and all(p["by_mrp"] for p in docs["pr"])


def test_the_synthetic_sample_comes_with_its_event_log(client):
    client.post("/api/course/sample")
    s = client.get("/api/course/student/BPRO-11", params={"source": "course_sample"}).json()
    assert s["dataset"] and client.get(f"/api/datasets/{s['dataset']}/dfg").json()["nodes"]
