"""Goods movement and operation panels: run assignment, expected vs actual, reversals, operation status."""

import pandas as pd
import pytest

from studentflow import course, panels
from studentflow.samples import course as synth

from test_course import NOW, _cfg


@pytest.fixture(scope="module")
def tables():
    return synth.tables(NOW)


@pytest.fixture(scope="module")
def result(tables):
    return course.analyse(tables, _cfg(), now=NOW)


def _att(res, user, run, i=-1):
    return res["attempts"][(user, run)][i]


def _items(a, **kw):
    return [r for r in a["movements"]["items"] if all(r[k] == v for k, v in kw.items())]


def _counts(a):
    return (a["movements"]["done"], a["movements"]["total"], a["operations"]["done"], a["operations"]["total"])


def test_a_complete_run_has_every_movement_and_confirmation(result):
    a = _att(result, "BPRO-01", "tutorial")
    # 2 purchase receipts, 3 components issued (piston; engine + frame), 2 production receipts, 1 delivery; 2 orders x 2 operations
    assert _counts(a) == (8, 8, 4, 4)
    assert {r["state"] for r in a["movements"]["items"]} == {"posted"} and not any(r["duplicate"] for r in a["movements"]["items"])
    gr = _items(a, type="101")
    assert {r["label"]["en"] for r in gr} == {"Goods receipt for PO", "Goods receipt from production order"}
    assert (gr[0]["qty"], gr[0]["unit"], gr[0]["sloc"], gr[0]["user"]) == (10, "EA", "RM00", "BPRO-01")
    o = a["operations"]["orders"][-1]
    assert (o["material"], o["qty"], o["status"], o["done"], o["total"]) == ("BP-MBIKE-01", 10, ["REL", "CNF", "DLV"], 2, 2)
    assert [(x["vornr"], x["text"], x["center"], x["state"], x["yield"]) for x in o["ops"]] == [
        ("0010", "Prepare parts", "PREP", "confirmed", 10), ("0020", "Assemble", "ASSY", "confirmed", 10)]


def test_header_counts_match_the_rows_for_every_attempt(result):
    for lst in result["attempts"].values():
        for a in lst:
            m, o = a["movements"], a["operations"]
            assert m["total"] - m["done"] == len(_items(a, state="missing"))
            states = [x["state"] for r in o["orders"] for x in r["ops"]]
            assert (o["done"], o["total"]) == (states.count("confirmed"), len(states))
    cells = result["students"]["BPRO-11"]["runs"]
    assert cells["tutorial"]["panels"] == {"movements": [7, 8], "operations": [4, 4]}
    assert cells["project"]["panels"] == {"movements": [8, 8], "operations": [3, 4]}


def test_a_missing_goods_issue_names_the_order_and_the_transaction(result):
    miss = _items(_att(result, "BPRO-11", "tutorial"), state="missing")
    engine = next(o["order"] for o in _att(result, "BPRO-11", "tutorial")["operations"]["orders"] if o["material"] == "BP-ENGINE-11")
    assert [(r["type"], r["material"], r["ref"]["number"], r["tcode"], r["step"]) for r in miss] == [("261", "BP-PISTON-11", engine, "MIGO", "gi_prod")]


def test_a_reversed_receipt_is_paired_and_missing_again(result):
    a = _att(result, "BPRO-12", "tutorial")
    orig, rev = _items(a, state="reversed")[0], _items(a, state="reversal")[0]
    assert (orig["type"], rev["type"]) == ("101", "102") and (orig["pair"], rev["pair"]) == (rev["id"], orig["id"])
    assert [r["ref"]["number"] for r in _items(a, state="missing")] == [orig["ref"]["number"]]
    assert _counts(a)[:2] == (7, 8)


def test_a_receipt_posted_twice_is_a_duplicate_and_initial_stock_is_marked(result):
    a = _att(result, "BPRO-12", "project")
    assert [r["type"] for r in _items(a, duplicate=True)] == ["101"] and _counts(a)[:2] == (8, 8)
    assert [r["type"] for r in _items(a, state="initial")] == ["561"]


def test_partial_and_reversed_confirmations(result):
    op = _att(result, "BPRO-11", "project")["operations"]["orders"][-1]["ops"][-1]
    assert (op["state"], op["yield"], op["scrap"], op["late"]) == ("partial", 6, 1, "receipt")
    op = _att(result, "BPRO-13", "tutorial")["operations"]["orders"][-1]["ops"][-1]
    assert op["state"] == "reversed" and op["late"] == "receipt"
    assert [(h["cancelled"], h["cancels"]) for h in op["history"]] == [(True, None), (False, "00000001")]
    again = _att(result, "BPRO-07", "tutorial")["operations"]["orders"][-1]["ops"][-1]  # cancelled, then confirmed again
    assert again["state"] == "confirmed" and len(again["history"]) == 3


def test_a_cancellation_row_is_not_a_final_confirmation(tables):
    """SAP copies AUERU = X to the cancellation row; the step must not count it."""
    t = {**tables, "AFRU": tables["AFRU"].copy()}
    a = _att(course.analyse(t, _cfg(), now=NOW), "BPRO-13", "tutorial")
    o = a["operations"]["orders"][-1]["order"]
    t["AFRU"] = t["AFRU"][(t["AFRU"].AUFNR != o) | (t["AFRU"].VORNR == "0020")]  # only the cancelled operation is left
    a = _att(course.analyse(t, _cfg(), now=NOW), "BPRO-13", "tutorial")
    assert next(s for s in a["steps"] if s["id"] == "confirm")["state"] == "missing"


def test_the_event_log_leaves_out_cancelled_confirmations_and_their_cancellation_rows(tables):
    from studentflow import pipeline

    log = pipeline.run(pipeline.get_template("mto"), tables)["log"]
    n = lambda user, op: len(log[(log.student == user) & (log.activity == f"Confirm Operation {op} (Motorbike)")])
    assert (n("BPRO-13", "0010"), n("BPRO-13", "0020")) == (1, 0)  # cancelled, not confirmed again
    assert n("BPRO-07", "0020") == 1  # cancelled, then confirmed again


def test_a_run_without_production_orders(result):
    a = _att(result, "BPRO-13", "project")
    assert a["operations"] == {"orders": [], "done": 0, "total": 0}
    assert (a["movements"]["done"], a["movements"]["total"]) == (2, 8)  # what the BOM asks for counts before its orders exist
    assert all(r["ref"]["number"] is None for r in _items(a, state="missing"))


def test_missing_afvc_access_leaves_the_rest_of_the_page(tables):
    res = course.analyse({k: v for k, v in tables.items() if k != "AFVC"}, _cfg(), now=NOW)
    a = _att(res, "BPRO-01", "tutorial")
    assert _counts(a) == (8, 8, None, None) and [len(o["ops"]) for o in a["operations"]["orders"]] == [0, 0]
    assert a["status"] == "complete"
    no_afru = course.analyse({k: v for k, v in tables.items() if k != "AFRU"}, _cfg(), now=NOW)
    assert {x["state"] for o in _att(no_afru, "BPRO-01", "tutorial")["operations"]["orders"] for x in o["ops"]} == {"unknown"}


def _move(t, **kw):
    row = {"MBLNR": "5000000001", "MJAHR": "2026", "ZEILE": "0001", "BWART": "551", "MENGE": "1.000", "MEINS": "EA", "CPUTM": "120000", **kw}
    return {**t, "MATDOC": pd.concat([t["MATDOC"], pd.DataFrame([row], dtype="string")], ignore_index=True)}


def _has(res, user, run, i=-1):
    return any(r["id"] == "5000000001/2026/0001" for r in _att(res, user, run, i)["movements"]["items"] if r["state"] != "missing")


def test_movements_without_a_document_go_by_material_user_and_time(tables):
    day = lambda n: (NOW - pd.Timedelta(days=n)).strftime("%Y%m%d")
    run = lambda **kw: course.analyse(_move(tables, **kw), _cfg(), now=NOW)
    mine = {"MATNR": "BP-FRAME-02", "USNAM": "BPRO-02"}
    res = run(**mine, CPUDT=day(1))
    assert _has(res, "BPRO-02", "tutorial") and not _has(res, "BPRO-02", "tutorial", 0)
    res = run(**mine, CPUDT=day(15))  # between the two attempts
    assert _has(res, "BPRO-02", "tutorial", 0) and not _has(res, "BPRO-02", "tutorial")
    assert _has(run(**mine, CPUDT=day(40)), "BPRO-02", "tutorial", 0)  # stock posted before the first sales order
    # the material alone is not enough: another user posted it
    assert not _has(run(MATNR="BP-FRAME-02", USNAM="BPRO-03", CPUDT=day(1)), "BPRO-02", "tutorial")


def test_a_document_beats_time_and_user(tables):
    res = course.analyse(tables, _cfg(), now=NOW)
    po = _items(_att(res, "BPRO-01", "tutorial"), type="101")[0]["ref"]["number"]
    res = course.analyse(_move(tables, MATNR="OTHER", USNAM="TUTOR-01", EBELN=po, CPUDT="20200101"), _cfg(), now=NOW)
    assert _has(res, "BPRO-01", "tutorial")
    # posted by a classmate with the classmate's material: it stays with the purchase order it was posted for
    res = course.analyse(_move(tables, MATNR="BP-FRAME-05", USNAM="BPRO-05", EBELN=po, CPUDT=NOW.strftime("%Y%m%d")), _cfg(), now=NOW)
    assert _has(res, "BPRO-01", "tutorial") and not _has(res, "BPRO-05", "tutorial")
    # a movement for the first attempt's sales order stays there, however late it was posted
    first = _att(res, "BPRO-02", "tutorial", 0)["sales_order"]
    res = course.analyse(_move(tables, MATNR="BP-FRAME-02", USNAM="BPRO-02", KDAUF=first, CPUDT=NOW.strftime("%Y%m%d")), _cfg(), now=NOW)
    assert _has(res, "BPRO-02", "tutorial", 0) and not _has(res, "BPRO-02", "tutorial")


def _row(i, bwart, qty=10.0, of=(None, None, None), material="M", number="1"):
    return {"id": f"{i}/2026/0001", "type": bwart, "material": material, "qty": qty, "ref": {"kind": "po", "number": number, "item": None},
            "state": "posted", "pair": None, "document": f"{i}/2026", "duplicate": False, "reversal": bwart in panels.REVERSALS, "_of": of}


def test_reversal_pairing():
    rows = [_row(1, "101"), _row(2, "101"), _row(3, "102", of=("1", "2026", "0001"))]  # named by SMBLN
    panels.pair_reversals(rows)
    assert [r["state"] for r in rows] == ["reversed", "posted", "reversal"] and rows[2]["pair"] == rows[0]["id"]
    rows = [_row(1, "101"), _row(2, "101", number="2"), _row(3, "102")]  # not named: same material and reference
    panels.pair_reversals(rows)
    assert [r["state"] for r in rows] == ["reversed", "posted", "reversal"]
    rows = [_row(1, "101"), _row(3, "102", qty=4.0, of=("1", "2026", "0001"))]  # part of the quantity
    panels.pair_reversals(rows)
    assert [r["state"] for r in rows] == ["posted", "reversal"]
    rows = [_row(3, "102")]  # nothing to pair with
    panels.pair_reversals(rows)
    assert rows[0]["state"] == "reversal" and rows[0]["pair"] is None


def test_posting_again_after_a_reversal_is_not_a_duplicate():
    rows = [_row(1, "101"), _row(2, "102", of=("1", "2026", "0001")), _row(3, "101"), _row(4, "101")]
    panels.pair_reversals(rows)
    panels.mark_duplicates(rows)
    assert [r["duplicate"] for r in rows] == [False, False, False, True]


def test_movements_are_in_the_timeline_so_they_can_be_highlighted(result):
    a = _att(result, "BPRO-12", "project")
    refs = {e.get("ref") for e in a["timeline"]}
    assert {r["id"] for r in a["movements"]["items"] if r["state"] != "missing"} <= refs
    assert {x["id"] for o in a["operations"]["orders"] for x in o["ops"] if x["state"] != "open"} <= {e["document"] for e in a["timeline"] if e["kind"] == "confirm"}


def test_api_names_missing_tables(client, monkeypatch, tmp_path):
    from studentflow import config, liveload, rawsets

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    client.post("/api/course/sample")
    p = {"source": "course_sample"}
    st = client.get("/api/course/student/BPRO-01", params=p).json()
    assert st["missing_tables"] == [] and st["runs"]["tutorial"]["attempts"][0]["operations"]["total"] == 4
    rawsets.rename("course_sample", remove=["AFVC"])
    monkeypatch.setattr(liveload, "denied_tables", lambda s: {"AFVC": "No authorization for table AFVC (S_TABU_NAM)."})
    assert client.get("/api/course", params=p).json()["missing_tables"] == [{"table": "AFVC", "denied": True}]
