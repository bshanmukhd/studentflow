"""Student self-check, knowledge base and help bot."""

import shutil
import socket

import pytest

from studentflow import config, helpbot, kb, selfcheck


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("SF_SELF_CHECK_ENABLED", "1")
    monkeypatch.setenv("SF_SELF_CHECK_DATA_MODE", "demo")
    selfcheck.limiter.hits.clear()
    yield


def _lookup(client, ex, sid):
    return client.post("/api/check/lookup", json={"exercise": ex, "student_id": sid})


# --------------------------------------------------------------------------- IDs


@pytest.mark.parametrize("raw,ex,want", [
    ("4", "bpro_u03_mto", "BPRO-04"), ("04", "bpro_u03_mto", "BPRO-04"), ("bpro 4", "bpro_u03_mto", "BPRO-04"),
    ("BPRO-04", "bpro_u03_mto", "BPRO-04"), ("bpro-x5", "bpro_u03_mto", "BPRO-X5"), ("703", "gbi_mm_p2p", "LEARN-703"),
    ("learn703", "gbi_mm_p2p", "LEARN-703"), (" LEARN-703 ", "gbi_mm_p2p", "LEARN-703"), ("7", "gbi_mm_p2p", "LEARN-007"),
    ("x5", "bpro_u03_mto", None), ("4500000103", "gbi_mm_p2p", None), ("LEARN-703; drop table", "gbi_mm_p2p", None), ("", "gbi_mm_p2p", None),
])
def test_normalize_id(raw, ex, want):
    assert selfcheck.normalize_id(raw, kb.exercise(ex)["exercise"]) == want


# --------------------------------------------------------------------------- switches and safety


def test_disabled_by_default_shows_not_active(client, monkeypatch):
    monkeypatch.delenv("SF_SELF_CHECK_ENABLED", raising=False)
    assert client.get("/api/check/config").json() == {"enabled": False}
    assert _lookup(client, "gbi_mm_p2p", "703").status_code == 403


def test_demo_mode_reads_only_sample_data(client, on, monkeypatch):
    client.post("/api/samples/p2p")
    assert _lookup(client, "gbi_mm_p2p", "703").status_code == 200
    monkeypatch.setenv("SF_SELF_CHECK_DATA_MODE", "real")  # no imported P2P dataset, only the sample
    r = _lookup(client, "gbi_mm_p2p", "703")
    assert r.status_code == 404 and r.json()["detail"]["error"] == "no_data"
    assert any("without login" in w for w in selfcheck.startup_warnings())
    # the tutor UI shows the spec's banner text verbatim
    assert client.get("/api/kb").json()["warning"]["en"] == (
        "Self-check uses real student data without login. Anyone who knows a student ID can see that student's "
        "diagnosis. Use only on a local machine during tutoring.")
    monkeypatch.setenv("SF_SELF_CHECK_DATA_MODE", "demo")
    assert client.get("/api/kb").json()["warning"] is None


def test_unknown_and_malformed_ids_reveal_nothing(client, on):
    client.post("/api/samples/p2p")
    r = _lookup(client, "gbi_mm_p2p", "999")
    assert r.status_code == 404 and r.json()["detail"]["message"] == "No data found for this ID."
    assert _lookup(client, "gbi_mm_p2p", "4500000103").status_code == 422  # a PO number is not an ID
    assert "students" not in client.get("/api/check/config").json()


def test_rate_limit_per_session(client, on, monkeypatch):
    monkeypatch.setenv("SF_LOOKUPS_PER_MINUTE", "3")
    client.post("/api/samples/p2p")
    codes = [_lookup(client, "gbi_mm_p2p", "999").status_code for _ in range(4)]
    assert codes == [404, 404, 404, 429]


# --------------------------------------------------------------------------- lookups with the demo students


def test_mto_goods_issue_missing_gets_vl02n_with_the_students_delivery(client, on):
    client.post("/api/samples/mto")
    d = _lookup(client, "bpro_u03_mto", "4").json()
    assert d["student"] == "BPRO-04" and d["status"] == "incomplete" and d["missing"] >= 1
    card = d["issues"][0]
    assert card["rule"] == "goods_issue_missing" and card["tcode"] == "VL02N"
    g = card["guide"]["en"]
    assert g["steps"] == ["Open transaction VL02N.", "Enter your delivery 80000104 and press Enter.", "Click 'Post Goods Issue'."]
    assert g["enter"] == [{"field": "Outbound Delivery", "value": "80000104"}]
    assert "‹" not in g["check"] and "80000104" in g["prerequisites"]
    assert "Lieferung 80000104" in card["guide"]["de"]["steps"][1]
    done = [s for s in d["steps"] if s["state"] == "done"]
    assert done and all(s["events"][0]["ts"] for s in done)


def test_mto_operation_not_confirmed_fills_order_and_operation(client, on):
    client.post("/api/samples/mto")
    card = _lookup(client, "bpro_u03_mto", "BPRO-09").json()["issues"][0]
    assert card["rule"] == "operation_not_confirmed" and card["tcode"] == "CO11N"
    enter = {x["field"]: x["value"] for x in card["guide"]["en"]["enter"]}
    assert enter["Operation / Sequence"] == "0020 / 0"
    assert enter["Order"].isdigit()  # the engine's production order, not the motorbike's


def test_every_rule_specific_issue_in_the_samples_has_a_guide(client, on):
    import json

    expected = json.loads((config.SAMPLES_DIR / "expected_issues.json").read_text(encoding="utf-8"))
    exs = {"p2p": "gbi_mm_p2p", "mto": "bpro_u03_mto", "o2c": "gbi_sd_o2c", "mts": "gbi_pp_mts"}
    generic = {"reversal", "throughput_outlier", "extra_step"}  # no single SAP step to point to
    not_in_case_study = {"Complete Technically"}  # the PP case study has no technical completion step
    for p, ex in exs.items():
        client.post(f"/api/samples/{p}")
        for sid in expected[p]:
            selfcheck.limiter.hits.clear()
            for c in _lookup(client, ex, sid).json()["issues"]:
                if c["rule"] not in generic and c["step"] not in not_in_case_study:
                    assert c["guide"], (p, sid, c["rule"], c["step"])


def test_stats_and_logs_have_no_student_ids(client, on):
    client.post("/api/samples/mto")
    tok = _lookup(client, "bpro_u03_mto", "4").json()["token"]
    client.post("/api/check/ask", json={"token": tok, "question": "BPRO-04 asks: what is the meaning of life?"})
    s = client.get("/api/kb/stats").json()
    assert s["lookups_per_day"][0]["n"] == 1 and s["top_issues"][0]["rule"] == "goods_issue_missing"
    from studentflow.db import cursor

    with cursor() as cur:
        cols = [r[0] for r in cur.execute("DESCRIBE selfcheck_log").fetchall()]
    assert "student" not in cols


# --------------------------------------------------------------------------- knowledge base


def test_fill_marks_unknown_placeholders():
    assert kb.fill("Delivery {delivery} for {sales_order}", {"delivery": "80000104"}) == "Delivery 80000104 for ‹sales order›"


def test_entry_mapping_prefers_rule_then_step():
    ex = kb.exercise("bpro_u03_mto")
    assert kb.entry_for(ex, {"rule": "goods_issue_missing", "step": "x"})["id"] == "post_goods_issue"
    assert kb.entry_for(ex, {"rule": "stopped", "step": "Create Billing Document"})["id"] == "billing"
    assert kb.entry_for(ex, {"rule": "long_gap_so_mrp", "step": "Run MRP", "activity": "Create Sales Order"})["id"] == "run_mrp"
    assert kb.entry_for(ex, {"rule": "reversal", "step": "Reverse Goods Issue (Delivery)"}) is None


def test_every_shipped_entry_is_complete_in_both_languages():
    for ex in kb.load().values():
        for e in ex["entries"]:
            for lang in kb.LANGS:
                r = kb.render(e, {}, lang)
                assert r["steps"] and r["check"] and r["tcode_name"], (ex["exercise"]["id"], e["id"])
            assert len(e["steps"]["en"]) == len(e["steps"]["de"]), (ex["exercise"]["id"], e["id"])


def test_tutor_edit_shows_up_for_the_student_at_once(client, on, tmp_path, monkeypatch):
    shutil.copytree(config.CONFIG_DIR, tmp_path / "config")
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    client.post("/api/samples/mto")
    e = next(x for x in client.get("/api/kb").json()["exercises"] if x["id"] == "bpro_u03_mto")
    entry = next(x for x in e["entries"] if x["id"] == "post_goods_issue")
    entry["steps"]["en"][2] = "Click 'Post Goods Issue' (the truck icon)."
    assert client.put("/api/kb/bpro_u03_mto/entries/post_goods_issue", json=entry).status_code == 200
    card = _lookup(client, "bpro_u03_mto", "4").json()["issues"][0]
    assert card["guide"]["en"]["steps"][2] == "Click 'Post Goods Issue' (the truck icon)."
    assert list((tmp_path / "data" / "backups").glob("kb-bpro_u03_mto-*.yaml"))
    bad = {**entry, "steps": {"en": ["only english"]}}
    assert client.put("/api/kb/bpro_u03_mto/entries/post_goods_issue", json=bad).status_code == 422
    new = {**entry, "id": "post_goods_issue"}
    assert client.post("/api/kb/bpro_u03_mto/entries", json=new).status_code == 422  # id taken


# --------------------------------------------------------------------------- help bot


MTO_CONTEXT = ["post_goods_issue"]  # BPRO-04: goods issue missing


@pytest.mark.parametrize("q,lang,want", [
    ("where do i enter the delivery?", "en", "post_goods_issue"),
    ("vl02n error", "en", "post_goods_issue"),
    ("how do I post the goods issue", "en", "post_goods_issue"),
    ("how to post good issue", "en", "post_goods_issue"),
    ("where do i enter the delivary", "en", "post_goods_issue"),
    ("how do i confirm operation 0020", "en", "confirm_operation"),
    ("CO11N", "en", "confirm_operation"),
    ("confirmaton of the engine", "en", "confirm_operation"),
    ("how to run mrp", "en", "run_mrp"),
    ("how do i create the sales order", "en", "create_sales_order"),
    ("convert planned order to production order", "en", "production_order"),
    ("what is the picked quantity", "en", "create_delivery"),
    ("how do I check my documents", "en", "document_flow"),
    ("am i done?", "en", "final_check"),
    ("Warenausgang geht nicht", "de", "post_goods_issue"),
    ("warenausgnag buchen", "de", "post_goods_issue"),
    ("wo gebe ich die liefernummer ein", "de", "post_goods_issue"),
    ("wo gebe ich die lieferung ein", "de", "post_goods_issue"),
    ("wie buche ich den wareneingang", "de", "post_gr"),
    ("Rückmeldung Vorgang 0010", "de", "confirm_operation"),
    ("Faktura anlegen", "de", "billing"),
    ("Bezugsquelle zuordnen", "de", "assign_source"),
    ("Bestellung über Zuordnungsliste", "de", "create_po"),
])
def test_bot_matches_questions(q, lang, want):
    res = helpbot.answer(kb.exercise("bpro_u03_mto"), q, lang, {"delivery": "80000104"}, MTO_CONTEXT)
    assert res["kind"] == "entry" and res["id"] == want, res


def test_bot_answer_has_the_fixed_shape_with_the_students_values():
    res = helpbot.answer(kb.exercise("bpro_u03_mto"), "where do i enter the delivery?", "en", {"delivery": "80000104"}, MTO_CONTEXT)
    assert res["tcode"] == "VL02N"
    assert res["enter"] == [{"field": "Outbound Delivery", "value": "80000104"}]
    assert res["then"] == "Click 'Post Goods Issue'." and res["check"] and res["common_mistake"]


@pytest.mark.parametrize("ex,q,want", [
    ("gbi_pp_mts", "what is movement type", {"gi_for_production", "gr_production_order"}),
    ("gbi_mm_p2p", "how do i reject the quotations", {"price_comparison"}),
    ("gbi_mm_p2p", "MIRO", {"enter_invoice"}),
    ("gbi_sd_o2c", "Zahlungseingang", {"incoming_payment"}),
])
def test_bot_other_exercises(ex, q, want):
    res = helpbot.answer(kb.exercise(ex), q, "en", {}, [])
    assert res["kind"] == "entry" and res["id"] in want, res


def test_bot_recognises_pasted_sap_messages():
    res = helpbot.answer(kb.exercise("bpro_u03_mto"), "Deficit of SL Unrestricted-use 10 PC : BP-MBIKE-04 1000 FG00", "en", {}, [])
    assert res["kind"] == "error" and res["id"] == "deficit_stock" and res["needs_review"]


@pytest.mark.parametrize("q", ["what is the meaning of life", "hello", "help", "kann ich früher gehen?", "?"])
def test_bot_says_ask_your_tutor_when_unsure(q):
    assert helpbot.answer(kb.exercise("bpro_u03_mto"), q, "en", {}, MTO_CONTEXT)["kind"] == "none"


def test_unanswered_questions_are_logged_without_student_and_never_call_out(client, on, monkeypatch):
    client.post("/api/samples/mto")
    tok = _lookup(client, "bpro_u03_mto", "4").json()["token"]

    def no_network(*a, **k):
        raise AssertionError("the help bot must not open network connections")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    r = client.post("/api/check/ask", json={"token": tok, "question": "can I skip the billing?", "lang": "en"}).json()
    assert r["kind"] in ("entry", "none")
    r = client.post("/api/check/ask", json={"token": tok, "question": "what is the meaning of life", "lang": "de"}).json()
    assert r["kind"] == "none" and set(r["contact"]) == {"en", "de"}
    un = client.get("/api/kb/unanswered").json()
    assert un[0]["question"] == "what is the meaning of life" and un[0]["exercise"] == "bpro_u03_mto"
    assert "student" not in un[0]
    r = client.post("/api/check/ask", json={"token": tok, "question": "where do i enter the delivery?", "lang": "en"}).json()
    assert r["tcode"] == "VL02N" and r["enter"][0]["value"] == "80000104"
    assert client.post("/api/check/ask", json={"token": "nope", "question": "x"}).status_code == 410


def test_quick_reply_answers_the_chosen_issue(client, on):
    client.post("/api/samples/mto")
    d = _lookup(client, "bpro_u03_mto", "9").json()
    r = client.post("/api/check/ask", json={"token": d["token"], "question": "", "issue": d["issues"][0]["key"]}).json()
    assert r["id"] == "confirm_operation" and r["tcode"] == "CO11N"
