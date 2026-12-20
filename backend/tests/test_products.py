"""Projects are judged by their own parts, not by the tutorial the target model describes."""

from studentflow import conformance, products, store

TUTORIAL = ["Create Sales Order", "Create Purchase Requisition", "Create Purchase Order", "Post Goods Receipt (Purchased Parts)"] + [
    f"{v} ({p})" for p in ("Engine", "Motorbike")
    for v in ("Create Production Order", "Goods Issue for Production", "Confirm Operation 0010", "Goods Receipt Production Order")
] + ["Create Delivery", "Post Goods Issue (Delivery)", "Create Billing Document"]
HEAD, TAIL = TUTORIAL[:4], TUTORIAL[-3:]
PARTS = [{"part": "A", "needs": []}, {"part": "B", "needs": []}, {"part": "SET", "needs": ["A", "B"]}]


def _make(*parts):
    return [f"{v} ({p})" for p in parts for v in ("Create Production Order", "Goods Issue for Production", "Confirm Operation 0010", "Goods Receipt Production Order")]


def _check(seq):
    steps = products.plan([{"label": a, "limit": 1, "optional": False} for a in TUTORIAL], PARTS, {})
    devs, fitness = conformance.check_plan(steps, seq, list(range(len(seq))), set(), conformance.reversal_pattern({"settings": {}}))
    return [(d["class"], d["activity"], d["detail"]) for d in devs], fitness


def test_parts_in_any_order_conform():
    assert _check(HEAD + _make("A", "B", "SET") + TAIL) == ([], 1.0)
    assert _check(HEAD + _make("B", "A", "SET") + TAIL) == ([], 1.0)
    # all production orders at once, several purchase orders
    made = sorted(_make("A", "B", "SET"), key=lambda a: not a.startswith("Create"))
    assert _check(HEAD + HEAD[2:] * 3 + made + TAIL) == ([], 1.0)


def test_real_problems_are_still_found():
    skipped = [a for a in HEAD + _make("A", "B", "SET") + TAIL if a != "Goods Issue for Production (B)"]
    assert _check(skipped)[0] == [("missing", "Goods Issue for Production (B)", None)]
    assert ("wrong_order", "Goods Issue for Production (SET)", None) in _check(HEAD + _make("SET", "A", "B") + TAIL)[0]
    early = _check(HEAD + TAIL[:1] + _make("A", "B", "SET") + TAIL[1:])[0]
    assert early == [("wrong_order", "Create Delivery", None)]
    stopped = _check(HEAD + _make("A"))[0]
    assert {d[2] for d in stopped} == {"not_reached"} and len(stopped) == 11
    assert ("extra", "Create Production Order (X)", "not_in_model") in _check(HEAD + _make("A", "B", "X", "SET") + TAIL)[0]


def test_projects_in_students_and_conformance(client):
    client.post("/api/course/sample")
    ds_id = client.post("/api/rawsets/course_sample/build", json={"template": "mto", "name": "Course"}).json()["dataset_id"]
    base = f"/api/datasets/{ds_id}"
    assert [p["part"] for p in store.get_dataset(ds_id)["meta"]["products"]["BPW-GEARBOX"]] == ["BPW-SHAFT", "BPW-GEARSET", "BPW-GEARBOX"]
    cases = client.get(f"{base}/cases", params={"size": 200}).json()["rows"]
    case = {(c["student"], c["product"]): c["case_id"] for c in cases}

    def report(student, product):
        return client.get(f"{base}/students/{student}", params={"case": case[student, product]}).json()

    for _ in range(2):  # first by the most common path, then with a target model
        for student, product in (("BPRO-01", "BPW-EBIKE"), ("BPRO-07", "BPW-GEARBOX")):
            r = report(student, product)
            assert r["product"] == product
            assert {i["label"]: i["state"] for i in r["checklist"] if i["state"] != "done"} == {}
            assert not any("(Engine)" in i["label"] for i in r["checklist"])
        assert report("BPRO-01", "BP-MBIKE")["product"] is None
        co = client.get(f"{base}/cohort").json()
        assert "Create Production Order" in [s["label"] for s in co["steps"]]  # one column for all parts
        assert all(len(s["cells"]) == len(co["steps"]) for s in co["students"])
        target = TUTORIAL[:1] + ["Run MRP"] + TUTORIAL[1:]  # requisitions from MRP carry the sales order (EBKN)
        client.post(f"{base}/model/sequence", json={"steps": [{"activity": a} for a in target]})

    gear = case["BPRO-07", "BPW-GEARBOX"]
    assert conformance.case_deviations(store.get_dataset(ds_id), gear)["n_dev"] == 0
    assert {m["mark"] for m in report("BPRO-07", "BPW-GEARBOX")["lanes"]} <= {"ok", "allowed"}
    m = client.get(f"{base}/model", params={"product": "BPW-GEARBOX"}).json()["model"]
    assert m["product"] == "BPW-GEARBOX" and "Create Production Order (BPW-SHAFT)" in [t["label"] for t in m["tasks"]]
    assert client.get(f"{base}/model").json()["model"]["product"] is None
    res = client.get(f"{base}/conformance", params={"f": '{"attrs":{"product":["BPW-GEARBOX"]}}'}).json()
    assert res["summary"]["rate"] == 1 and all(s["done"] == 1 for s in res["steps"])
