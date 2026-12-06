"""Root cause analysis (spec §8) and PDF export (spec 6.6)."""

import json

import pytest


@pytest.fixture
def o2c(client):
    return client.post("/api/samples/o2c").json()["dataset_id"]


def _cases(client, ds, cond):
    f = json.dumps({"conds": [{"label": "t", "cond": cond}]})
    r = client.get(f"/api/datasets/{ds}/cases", params={"f": f, "limit": 1000})
    assert r.status_code == 200, r.text
    body = r.json()
    return body["total"] if isinstance(body, dict) and "total" in body else len(body.get("cases", body))


def test_issue_list_has_kpis_and_rules_without_duplicates(client, o2c):
    issues = client.get(f"/api/datasets/{o2c}/rootcause/issues").json()
    keys = [i["key"] for i in issues]
    assert "kpi:stopped_incomplete" in keys
    assert any(k.startswith("rule:") for k in keys)
    assert len(keys) == len(set(keys))
    assert all(i["cases"] > 0 and i["name"]["en"] and i["name"]["de"] for i in issues)


def test_planted_late_payer_is_the_top_factor(client, o2c):
    """The O2C generator makes Rocky Mountain Bike Shop (25002) mostly stop before payment."""
    r = client.post(f"/api/datasets/{o2c}/rootcause", json={"issue": "kpi:stopped_incomplete"}).json()
    top = r["factors"][0]
    assert top["value"] == "Rocky Mountain Bike Shop"
    assert {a["value"] for a in top["also"]} == {"25002"}      # id and name merged into one factor
    assert top["n"] == 10 and top["issue"] == 8
    assert top["lift"] > 3 and top["p"] < 0.001
    assert r["attributes"][0]["attr"] == "customer_name"
    assert r["tree"]["split"]["value"] == "Rocky Mountain Bike Shop"
    assert r["tree"]["yes"]["issue"] == 8
    # the factor's condition selects exactly its cases
    assert _cases(client, o2c, top["cond"]) == 10


def test_no_id_like_attributes_as_factors(client, o2c):
    r = client.post(f"/api/datasets/{o2c}/rootcause", json={"issue": "kpi:stopped_incomplete"}).json()
    attrs = {f["attr"] for f in r["factors"]}
    assert not attrs & {"sales_order", "case_id", "quotation", "instructor_case"}


def test_custom_issue_and_unknown_issue(client, o2c):
    r = client.post(f"/api/datasets/{o2c}/rootcause", json={"cond": {"not_has": "Post Incoming Payment"}})
    assert r.status_code == 200
    assert r.json()["issue_cases"] > 0
    assert client.post(f"/api/datasets/{o2c}/rootcause", json={"issue": "kpi:nope"}).status_code == 422


@pytest.mark.parametrize("cond", [
    {"issue": {"rule": "stopped"}},
    {"month": "2026-06"},
    {"range": {"attr": "net_value", "min": 0}},
    {"user": "INSTRUCTOR"},
])
def test_new_condition_blocks_compile(client, o2c, cond):
    f = json.dumps({"conds": [{"label": "t", "cond": cond}]})
    assert client.get(f"/api/datasets/{o2c}/cases", params={"f": f}).status_code == 200


# --------------------------------------------------------------------------- PDF


@pytest.mark.parametrize("lang", ["en", "de"])
def test_student_pdf(client, lang):
    ds = client.post("/api/samples/p2p").json()["dataset_id"]
    r = client.get(f"/api/datasets/{ds}/students/LEARN-707/report.pdf", params={"lang": lang})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert 'filename="studentflow_LEARN-707.pdf"' in r.headers["content-disposition"]
    assert r.content.startswith(b"%PDF") and len(r.content) > 2000


def test_cohort_pdf_respects_filter(client):
    ds = client.post("/api/samples/p2p").json()["dataset_id"]
    full = client.get(f"/api/datasets/{ds}/cohort.pdf", params={"lang": "de"})
    assert full.status_code == 200 and full.content.startswith(b"%PDF")
    small = client.get(f"/api/datasets/{ds}/cohort.pdf", params={"f": json.dumps({"students": ["LEARN-707"]})})
    assert small.status_code == 200 and len(small.content) < len(full.content)


def test_pdf_unknown_student_is_404(client):
    ds = client.post("/api/samples/p2p").json()["dataset_id"]
    assert client.get(f"/api/datasets/{ds}/students/NOBODY/report.pdf").status_code == 404


# --------------------------------------------------------------------------- diagnosis feedback and rule editing


def test_feedback_dismisses_an_issue_and_undo_restores_it(client):
    ds = client.post("/api/samples/p2p").json()["dataset_id"]
    r = client.get(f"/api/datasets/{ds}/students/LEARN-703").json()
    assert r["status"] == "complete_issues"
    i = next(x for x in r["issues"] if x["rule"] == "po_without_pr")
    fid = client.post(f"/api/datasets/{ds}/feedback", json={"case_id": r["main_case"], "rule": i["rule"], "step": i["step"],
                                                            "document_number": i["document_number"], "comment": "allowed here"}).json()["id"]
    r2 = client.get(f"/api/datasets/{ds}/students/LEARN-703").json()
    assert "po_without_pr" not in {x["rule"] for x in r2["issues"]}
    assert r2["dismissed"][0]["feedback"]["comment"] == "allowed here"
    assert r2["status"] == "complete"  # no other serious issue
    stats = client.get(f"/api/datasets/{ds}/diagnosis/rules").json()["stats"]["po_without_pr"]
    assert stats["dismissed"] == 1 and stats["fired"] >= 1
    client.delete(f"/api/datasets/{ds}/feedback/{fid}")
    assert "po_without_pr" in {x["rule"] for x in client.get(f"/api/datasets/{ds}/students/LEARN-703").json()["issues"]}


def test_rule_check_runs_unsaved_text_and_save_keeps_a_backup(client, tmp_path, monkeypatch):
    from studentflow import config

    ds = client.post("/api/samples/p2p").json()["dataset_id"]
    text = client.get(f"/api/datasets/{ds}/diagnosis/rules").json()["text"]
    res = client.post(f"/api/datasets/{ds}/diagnosis/rules/check", json={"text": text}).json()
    assert res["by_rule"]["po_without_pr"]["cases"] >= 1
    bad = client.post(f"/api/datasets/{ds}/diagnosis/rules/check", json={"text": "rules:\n  - id: x\n    type: nope\n"})
    assert bad.status_code == 422 and "unknown type" in bad.json()["detail"]
    # saving writes the file and keeps the old one
    (tmp_path / "diagnosis.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    assert client.put(f"/api/datasets/{ds}/diagnosis/rules", json={"text": text.replace("severity: high", "severity: low", 1)}).status_code == 200
    assert "severity: low" in (tmp_path / "diagnosis.yaml").read_text(encoding="utf-8")
    assert len(list((tmp_path / "data" / "backups").glob("diagnosis-*.yaml"))) == 1
    assert client.put(f"/api/datasets/{ds}/diagnosis/rules", json={"text": "rules: [1]"}).status_code == 422


def test_attributes_computed_from_the_cases_own_steps_are_not_factors():
    from studentflow import rootcause

    assert rootcause._from_steps({"pipeline": {"template": "mts"}}) == {"goods_receipt_before_confirmation", "completed", "delivered"}
    assert rootcause._from_steps({"pipeline": {"template": "nope"}}) == set()
    assert rootcause._from_steps({}) == set()
