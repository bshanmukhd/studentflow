import json

import pytest

from conftest import REAL_P2P
from studentflow import mining, store
from studentflow.api.datasets import load_sample


@pytest.fixture
def p2p():
    return store.get_dataset(load_sample("p2p")["dataset_id"])


def test_dfg_edge_counts_add_up(p2p):
    g = mining.dfg(p2p, {})
    real = [e for e in g["edges"] if e["source"] != mining.START and e["target"] != mining.END]
    events = sum(n["events"] for n in g["nodes"])
    # every event except the last of each case has exactly one outgoing edge
    assert sum(e["count"] for e in real) == events - g["cases"]
    starts = sum(e["count"] for e in g["edges"] if e["source"] == mining.START)
    assert starts == g["cases"] == 51


def test_dfg_performance_is_median_seconds(p2p):
    g = mining.dfg(p2p, {})
    e = next(e for e in g["edges"] if e["source"] == "Enter Invoice" and e["target"] == "Post Goods Receipt")
    assert e["count"] == 1 and e["median_s"] > 86400  # LEARN-707: GR two days after invoice


def test_happy_path_sample(p2p):
    g = mining.dfg(p2p, {})
    assert g["happy_path"] == [
        "Create Purchase Requisition", "Create RFQ", "Maintain Quotation", "Reject Quotation",
        "Create Purchase Order", "Post Goods Receipt", "Enter Invoice", "Clear Invoice (Payment)",
    ]


def test_activity_coverage_projects_edges(p2p):
    full = mining.dfg(p2p, {}, 1.0)
    small = mining.dfg(p2p, {}, 0.5)
    kept = {a["activity"] for a in small["activities"] if a["kept"]}
    assert len(kept) < len(full["nodes"])
    assert {n["id"] for n in small["nodes"]} == kept
    for e in small["edges"]:
        assert e["source"] in kept | {mining.START} and e["target"] in kept | {mining.END}


def test_variants_shares(p2p):
    v = mining.variants(p2p, {})
    assert sum(x["cases"] for x in v["variants"]) == v["cases"] == 51
    assert v["variants"][-1]["cumulative_share"] == pytest.approx(1.0)
    top = v["variants"][0]
    # filtering on that variant returns exactly its cases
    assert mining.variants(p2p, {"variants": [top["id"]]})["cases"] == top["cases"]


def test_endpoints(client):
    ds = client.post("/api/samples/mto").json()["dataset_id"]
    g = client.get(f"/api/datasets/{ds}/dfg", params={"act_pct": 1.0}).json()
    assert g["nodes"] and g["happy_path"][0] == "Create Sales Order"
    assert g["happy_path"][-1] == "Create Billing Document"
    v = client.get(f"/api/datasets/{ds}/variants", params={"f": json.dumps({"students": ["BPRO-04"]})}).json()
    assert v["cases"] == 1


@pytest.mark.skipif(not REAL_P2P.exists(), reason="real data not on this machine")
def test_real_happy_path(client):
    with open(REAL_P2P, "rb") as fh:
        up = client.post("/api/uploads", files={"files": ("real.csv", fh, "text/csv")}).json()
    f = up["files"][0]
    ds = client.post(f"/api/uploads/{up['upload_id']}/import", json={"file": f["name"], "mapping": f["suggested_mapping"], "name": "r"}).json()["dataset_id"]
    hp = client.get(f"/api/datasets/{ds}/dfg").json()["happy_path"]
    assert hp == [
        "Create Purchase Requisition", "Create RFQ", "Maintain Quotation", "Reject Quotation",
        "Create Purchase Order", "Post Goods Receipt", "Enter Invoice", "Clear Invoice (Payment)",
    ]
