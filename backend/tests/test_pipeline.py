"""M6: raw SAP tables -> event log (templates, engine, raw sets, API)."""

import io
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from studentflow import config, pipeline
from studentflow.samples import more, raw

REAL_ZIP = Path.home() / "Documents" / "CIDP" / "tables" / "SE16N_client204_P2P_exports.zip"
REAL_LOG = Path.home() / "Documents" / "CIDP" / "P2P_204_combined_log.csv"


def _sample_frames(key: str) -> dict[str, pd.DataFrame]:
    log = pd.read_csv(config.SAMPLES_DIR / f"sample_{key}_eventlog.csv", dtype=str, keep_default_na=False).replace("", None)
    fn = {"p2p": raw.p2p_tables, "mto": raw.mto_tables, "o2c": more.o2c_tables, "mts": more.mts_tables}[key]
    frames = fn(log)
    # through CSV, as an upload would arrive
    return {k: pd.read_csv(io.StringIO(v.to_csv(index=False)), dtype=str) for k, v in frames.items()}


def _keyset(df: pd.DataFrame) -> set:
    ts = pd.to_datetime(df["timestamp"]).dt.strftime("%Y-%m-%d %H:%M:%S")
    return set(zip(df["case_id"], df["activity"], ts, df["user"].fillna("")))


@pytest.mark.parametrize("key", ["p2p", "mto", "o2c", "mts"])
def test_sample_tables_rebuild_sample_log(key):
    res = pipeline.run(pipeline.get_template(key), _sample_frames(key))
    sample = pd.read_csv(config.SAMPLES_DIR / f"sample_{key}_eventlog.csv", dtype=str, keep_default_na=False)
    assert res["report"]["warnings"] == []
    assert _keyset(res["log"]) == _keyset(sample)
    assert res["log"]["student"].notna().all()
    if key == "mto":  # documents without a sales-order reference were assigned by the `otherwise` rule
        fb = [s for s in res["report"]["steps"] if s["kind"] == "fallback"]
        assert fb and all(s["assigned"] == s["rows"] for s in fb)
    assert all(c["failed"] == 0 for c in res["report"]["checks"])


def test_missing_optional_table_warns_and_skips():
    f = _sample_frames("p2p")
    del f["BSAK"], f["LFA1"]
    res = pipeline.run(pipeline.get_template("p2p"), f)
    assert "Clear Invoice (Payment)" not in set(res["log"]["activity"])
    assert any("BSAK" in w for w in res["report"]["warnings"])
    assert any("LFA1" in w for w in res["report"]["warnings"])


def test_missing_required_table_is_a_clear_error():
    f = _sample_frames("p2p")
    del f["CDHDR"]
    with pytest.raises(pipeline.TemplateError, match="CDHDR"):
        pipeline.run(pipeline.get_template("p2p"), f)


def test_bad_column_names_the_event():
    t = pipeline.get_template("p2p")
    t = {**t, "events": [{**t["events"][0], "user": "NO_SUCH_COL"}] + t["events"][1:]}
    with pytest.raises(pipeline.TemplateError, match="Create Purchase Requisition.*NO_SUCH_COL"):
        pipeline.run(t, _sample_frames("p2p"))


def test_template_validation_messages():
    with pytest.raises(pipeline.TemplateError, match="tables"):
        pipeline.parse_template("id: x\ncase: {from: A, id: '{A}'}\nevents: []")
    with pytest.raises(pipeline.TemplateError):
        pipeline.parse_template("id: x\ntables: {A: {}}\ncase: {from: A, id: '{A}'}\nevents:\n  - {activity: X, from: A, match: {A: a}, time: {date: D}, where: 'x; DROP TABLE y'}")
    with pytest.raises(pipeline.TemplateError):
        pipeline.parse_template("not: [valid")


def test_detect_ranks_templates():
    names = ["EKPO", "CDHDR", "EKKO", "EBAN", "EKBE"]
    top = pipeline.detect(names)[0]
    assert top["id"] == "p2p" and top["usable"]
    mto = next(d for d in pipeline.detect(["VBAK", "VBAP", "AFPO", "AUFK", "MATDOC"]) if d["id"] == "mto")
    assert mto["usable"]
    assert not next(d for d in pipeline.detect(["VBAK"]) if d["id"] == "p2p")["usable"]


def test_raw_api_flow_build_and_rebuild(client):
    r = client.post("/api/rawsets/sample/mto")
    assert r.status_code == 200, r.text
    rs = r.json()
    assert {"VBAK", "EBKN", "MATDOC", "JCDS"} <= {t["name"] for t in rs["tables"]}
    assert rs["templates"][0]["id"] == "mto"
    rid = rs["id"]

    tp = client.get(f"/api/rawsets/{rid}/tables/VBAK", params={"limit": 3}).json()
    assert len(tp["rows"]) == 3 and "VBELN" in tp["columns"]

    p = client.post(f"/api/rawsets/{rid}/preview", json={"template": "mto"}).json()
    assert p["cases"] == 53 and p["events"] == 1075 and p["example_case"]

    b = client.post(f"/api/rawsets/{rid}/build", json={"template": "mto", "name": "MTO from tables"}).json()
    ds = b["dataset_id"]
    meta = client.get(f"/api/datasets/{ds}").json()
    assert meta["name"] == "MTO from tables"
    assert client.get(f"/api/datasets/{ds}/model").json()["model"] is not None

    # removing a table and rebuilding updates the same dataset
    client.patch(f"/api/rawsets/{rid}", json={"remove": ["VBRK"]})
    rb = client.post(f"/api/datasets/{ds}/rebuild").json()
    assert rb["dataset_id"] == ds
    assert rb["events"] == 1075 - 49
    assert client.get(f"/api/datasets/{ds}").json()["name"] == "MTO from tables"
    assert ds in [d["id"] for d in client.get(f"/api/rawsets/{rid}").json()["datasets"]]


def test_zip_upload_with_junk(client, tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("__MACOSX/._EKPO.csv", "junk")
        z.writestr("notes.txt", "hello")
        z.writestr("export/SE16N_EKPO.csv", "EBELN,EBELP,MATNR,NETPR\n4500000001,10,M1,5\n")
    r = client.post("/api/rawsets", files=[("files", ("t.zip", buf.getvalue()))])
    assert r.status_code == 200, r.text
    assert [t["name"] for t in r.json()["tables"]] == ["EKPO"]
    r = client.post("/api/rawsets", files=[("files", ("x.pdf", b"%PDF-1.4"))])
    assert r.status_code == 422


def test_user_template_upload_and_delete(client):
    text = (config.ROOT / "config" / "pipelines" / "p2p.yaml").read_text(encoding="utf-8").replace("id: p2p", "id: my_p2p", 1)
    assert client.post("/api/pipelines/templates/check", json={"text": text}).json()["ok"]
    assert client.post("/api/pipelines/templates/check", json={"text": "id: [oops"}).json()["ok"] is False
    s = client.post("/api/pipelines/templates", json={"text": text}).json()
    assert s["id"] == "my_p2p" and s["user"]
    assert "my_p2p" in [t["id"] for t in client.get("/api/pipelines/templates").json()]
    assert client.delete("/api/pipelines/templates/p2p").status_code == 422  # built-in
    assert client.delete("/api/pipelines/templates/my_p2p").status_code == 200
    assert "my_p2p" not in [t["id"] for t in client.get("/api/pipelines/templates").json()]


@pytest.mark.skipif(not (REAL_ZIP.exists() and REAL_LOG.exists()), reason="real course export not on this machine")
def test_real_p2p_export_reproduces_course_log(tmp_path):
    from studentflow import rawsets

    rs = rawsets.add_files(None, [(REAL_ZIP.name, REAL_ZIP)], tmp_path, "real")
    res = pipeline.run(pipeline.get_template("p2p"), rawsets.frames(rs["id"]))
    assert res["report"]["cases"] == 156
    assert res["report"]["events"] == 1995
    real = pd.read_csv(REAL_LOG, dtype=str)
    assert _keyset(res["log"]) == _keyset(real)


@pytest.mark.parametrize("key", ["p2p", "mto", "o2c", "mts"])
def test_each_sample_set_is_detected_as_its_process(key):
    names = list(_sample_frames(key))
    assert pipeline.detect(names)[0]["id"] == key


def test_o2c_and_mts_details():
    o = pipeline.run(pipeline.get_template("o2c"), _sample_frames("o2c"))["log"]
    pay = o[o.activity == "Post Incoming Payment"]
    assert (pay["date_only"] == "yes").all() and (pay["timestamp"].dt.strftime("%H:%M:%S") == "23:59:59").all()
    assert {"Cancel Billing Document", "Reverse Goods Issue", "Change Sales Order"} <= set(o.activity)
    assert o.loc[o.case_id == o.case_id.iloc[0], "customer_name"].notna().all()
    m = pipeline.run(pipeline.get_template("mts"), _sample_frames("mts"))["log"]
    assert "Cancel Confirmation 0020" in set(m.activity)
    assert set(m["from_planned_order"]) == {"yes", "no"}
    assert m["material_description"].notna().all()
