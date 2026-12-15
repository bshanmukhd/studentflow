"""Raw SAP table imports ("raw sets"): stored in the local database so an event log can be (re)built from them."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd

from . import config, pipeline, sap_labels, store
from .db import cursor, quote
from .ingest.readers import ReadError, read_table

READABLE = (".xlsx", ".xlsm", ".xls", ".csv", ".txt", ".tsv")
MAX_UNZIPPED = 500 * 1024 * 1024

KNOWN = {
    "EKKO", "EKPO", "EBAN", "EBKN", "EKBE", "EKKN", "EKET", "CDHDR", "CDPOS", "BSAK", "BSAD", "BSIK", "BSID", "BKPF", "BSEG", "RBKP",
    "RSEG", "LFA1", "KNA1", "VBAK", "VBAP", "VBFA", "VBEP", "LIKP", "LIPS", "VBRK", "VBRP", "AFPO", "AFKO", "AUFK", "JCDS",
    "JEST", "AFRU", "AFVC", "AFVV", "MATDOC", "MSEG", "MKPF", "MARA", "MARC", "MAKT", "MAST", "STKO", "STPO", "PLAF", "RESB", "QMEL", "QALS", "EQUI",
}


class RawError(Exception):
    pass


def init_schema(con) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS rawsets (
            id VARCHAR PRIMARY KEY, name VARCHAR, created_at TIMESTAMP DEFAULT current_timestamp, tables JSON
        )"""
    )


def _tbl(set_id: str, name: str) -> str:
    return f"raw_{set_id}_{re.sub(r'[^A-Za-z0-9]+', '_', name)}"


def table_name_for(filename: str, columns: list[str]) -> str:
    """SE16N_204_EKPO.xlsx -> EKPO; otherwise guess from the key columns; else the file name."""
    stem = Path(filename).stem.upper()
    toks = [t for t in re.split(r"[^A-Z0-9]+", stem) if t]
    for tok in reversed(toks):
        if tok in KNOWN:
            return tok
    cols = {c.upper() for c in columns}
    guesses = [("EKPO", {"EBELN", "EBELP", "MATNR", "NETPR"}), ("EKKO", {"EBELN", "BSTYP", "LIFNR", "SUBMI"}),
               ("EBAN", {"BANFN", "BNFPO"}), ("EKBE", {"EBELN", "VGABE", "BELNR"}), ("CDHDR", {"OBJECTCLAS", "OBJECTID", "CHANGENR"}),
               ("BSAK", {"AUGBL", "AUGDT", "LIFNR"}), ("LFA1", {"LIFNR", "NAME1", "LAND1"}), ("VBAK", {"VBELN", "AUART", "KUNNR"}),
               ("VBAP", {"VBELN", "POSNR", "MATNR", "KWMENG"}), ("LIKP", {"VBELN", "LFART", "WADAT_IST"}), ("VBRK", {"VBELN", "FKART"}),
               ("VBFA", {"VBELV", "VBELN", "VBTYP_N"}), ("AFPO", {"AUFNR", "KDAUF"}), ("AFRU", {"RUECK", "AUFNR", "VORNR"}),
               ("JCDS", {"OBJNR", "STAT", "CHGNR"}), ("MATDOC", {"MBLNR", "BWART", "MATNR"}), ("AUFK", {"AUFNR", "AUART"})]
    for name, need in guesses:
        if need <= cols:
            return name
    return re.sub(r"[^A-Z0-9_]+", "_", toks[-1] if toks else "TABLE")[:30]


def _expand(files: list[tuple[str, Path]], workdir: Path) -> tuple[list[tuple[str, Path]], list[dict[str, str]]]:
    """Unpack zip files (only readable tables; no paths outside workdir)."""
    out, skipped = [], []
    for name, path in files:
        if name.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(path) as z:
                    total = sum(i.file_size for i in z.infolist())
                    if total > MAX_UNZIPPED:
                        raise RawError(f"{name} unpacks to more than {MAX_UNZIPPED // 2**20} MB")
                    for i, info in enumerate(z.infolist()):
                        base = Path(info.filename).name
                        if info.is_dir() or base.startswith(".") or "__MACOSX" in info.filename:
                            continue
                        if not base.lower().endswith(READABLE):
                            skipped.append({"file": base, "reason": "not a table file"})
                            continue
                        dest = workdir / f"z{i}_{re.sub(r'[^A-Za-z0-9._-]+', '_', base)}"
                        with z.open(info) as src, open(dest, "wb") as dst:
                            dst.write(src.read())
                        out.append((base, dest))
            except zipfile.BadZipFile:
                skipped.append({"file": name, "reason": "not a valid zip file"})
        elif name.lower().endswith(READABLE):
            out.append((name, path))
        else:
            skipped.append({"file": name, "reason": "not a table file"})
    return out, skipped


def _save(set_id: str, entries: list[dict[str, Any]]) -> None:
    with cursor() as cur:
        cur.execute("UPDATE rawsets SET tables = ? WHERE id = ?", [json.dumps(entries), set_id])


def add_files(set_id: str | None, files: list[tuple[str, Path]], workdir: Path, name: str | None = None) -> dict[str, Any]:
    """Import tables into a new or existing raw set. A table with the same name replaces the old one."""
    expanded, skipped = _expand(files, workdir)
    if not expanded:
        raise RawError("No table files found. Upload .xlsx or .csv exports (or a .zip of them).")
    if set_id is None:
        set_id = uuid.uuid4().hex[:8]
        with cursor() as cur:
            cur.execute("INSERT INTO rawsets (id, name, tables) VALUES (?, ?, '[]')", [set_id, name or "SAP tables"])
    rs = get(set_id)
    entries = {e["name"]: e for e in rs["tables"]}
    added = []
    for fname, path in expanded:
        try:
            df = read_table(path)
        except ReadError as e:
            skipped.append({"file": fname, "reason": str(e)})
            continue
        tname = table_name_for(fname, [str(c).strip().upper() for c in df.columns])
        cols, n_labels = sap_labels.apply(tname, [str(c).strip() for c in df.columns])
        df.columns = [c.upper() for c in cols]
        df = df.loc[:, ~pd.Index(df.columns).duplicated()]
        with cursor() as cur:
            cur.register("raw_in", df.astype("string"))
            cur.execute(f"CREATE OR REPLACE TABLE {quote(_tbl(set_id, tname))} AS SELECT * FROM raw_in")
            cur.unregister("raw_in")
        entries[tname] = {"name": tname, "file": fname, "rows": len(df), "columns": list(df.columns), "labels_mapped": n_labels}
        added.append(tname)
    _save(set_id, sorted(entries.values(), key=lambda e: e["name"]))
    return {**get(set_id), "added": added, "skipped": skipped}


def list_sets() -> list[dict[str, Any]]:
    with cursor() as cur:
        rows = cur.execute("SELECT id, name, created_at, tables FROM rawsets ORDER BY created_at DESC").fetchall()
    return [_row(r) for r in rows]


def _row(r) -> dict[str, Any]:
    return {"id": r[0], "name": r[1], "created_at": str(r[2]), "tables": json.loads(r[3] or "[]")}


def get(set_id: str) -> dict[str, Any]:
    with cursor() as cur:
        r = cur.execute("SELECT id, name, created_at, tables FROM rawsets WHERE id = ?", [set_id]).fetchone()
    if not r:
        raise store.NotFound(set_id)
    d = _row(r)
    d["datasets"] = [{"id": x["id"], "name": x["name"]} for x in store.list_datasets() if (x.get("meta") or {}).get("pipeline", {}).get("raw_id") == set_id]
    return d


def rename(set_id: str, name: str | None = None, tables: dict[str, str] | None = None, remove: list[str] | None = None) -> dict[str, Any]:
    rs = get(set_id)
    entries = {e["name"]: e for e in rs["tables"]}
    with cursor() as cur:
        if name:
            cur.execute("UPDATE rawsets SET name = ? WHERE id = ?", [name, set_id])
        for old in remove or []:
            if old in entries:
                cur.execute(f"DROP TABLE IF EXISTS {quote(_tbl(set_id, old))}")
                entries.pop(old)
        for old, new in (tables or {}).items():
            new = re.sub(r"[^A-Z0-9_]+", "_", new.strip().upper())
            if old not in entries or not new or old == new:
                continue
            if new in entries:
                raise RawError(f"There is already a table {new}")
            cur.execute(f"ALTER TABLE {quote(_tbl(set_id, old))} RENAME TO {quote(_tbl(set_id, new))}")
            entries[new] = {**entries.pop(old), "name": new}
    _save(set_id, sorted(entries.values(), key=lambda e: e["name"]))
    return get(set_id)


def delete(set_id: str) -> None:
    rs = get(set_id)
    with cursor() as cur:
        for e in rs["tables"]:
            cur.execute(f"DROP TABLE IF EXISTS {quote(_tbl(set_id, e['name']))}")
        cur.execute("DELETE FROM rawsets WHERE id = ?", [set_id])


def table_preview(set_id: str, table: str, limit: int = 50) -> dict[str, Any]:
    rs = get(set_id)
    if table not in {e["name"] for e in rs["tables"]}:
        raise store.NotFound(table)
    with cursor() as cur:
        df = cur.execute(f"SELECT * FROM {quote(_tbl(set_id, table))} LIMIT ?", [limit]).df()
    df = df.loc[:, df.notna().any()]  # SE16N exports have hundreds of empty columns
    return {"columns": list(df.columns), "rows": df.astype(object).where(df.notna(), None).to_dict(orient="records")}


def frames(set_id: str) -> dict[str, pd.DataFrame]:
    rs = get(set_id)
    out = {}
    with cursor() as cur:
        for e in rs["tables"]:
            out[e["name"]] = cur.execute(f"SELECT * FROM {quote(_tbl(set_id, e['name']))}").df()
    return out


# --------------------------------------------------------------------------- build

def preview(set_id: str, template: dict[str, Any]) -> dict[str, Any]:
    from .ingest import eventlog

    res = pipeline.run(template, frames(set_id))
    log = res["log"]
    _, absent = _target_fit(template, log)
    if absent:
        res["report"]["warnings"].append(_model_note(absent))
    mapping = _mapping(res)
    sample = log.head(200).copy()
    sample["timestamp"] = sample["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")
    first = log.sort_values(["case_id", "timestamp"]).groupby("case_id").head(50)
    one_case = first[first["case_id"] == first["case_id"].iloc[0]] if len(first) else first
    q = eventlog.quality_report(_as_strings(log), mapping)
    return {
        **res["report"],
        "quality": q,
        "case_attributes": res["case_attributes"],
        "event_attributes": res["event_attributes"],
        "sample": _records(sample),
        "example_case": _records(one_case.assign(timestamp=one_case["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S"))),
    }


def _records(df: pd.DataFrame) -> list[dict[str, Any]]:
    return df.astype(object).where(df.notna(), None).to_dict(orient="records")


def _as_strings(log: pd.DataFrame) -> pd.DataFrame:
    out = log.copy()
    out["timestamp"] = out["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")
    return out


def _mapping(res: dict[str, Any]) -> dict[str, Any]:
    return {"case_id": "case_id", "activity": "activity", "timestamp": "timestamp", "resource": "user",
            "document_number": "document_number", "document_type": "document_type",
            "attributes": res["case_attributes"] + res["event_attributes"]}


def build(set_id: str, template: dict[str, Any], name: str | None = None, replace_id: str | None = None,
          meta_extra: dict[str, Any] | None = None) -> dict[str, Any]:
    from . import conformance, course
    from .api.uploads import import_frame

    rs = get(set_id)
    raw = frames(set_id)
    res = pipeline.run(template, raw)
    levels = {a: "case" for a in res["case_attributes"]} | {a: "event" for a in res["event_attributes"]}
    settings = dict(template.get("settings") or {})
    settings.setdefault("process", template.get("process"))
    # which version of the template built this dataset (a later edit to the template changes the hash)
    version = hashlib.sha256(json.dumps(template, sort_keys=True, default=str).encode()).hexdigest()[:12]
    meta = {"pipeline": {"raw_id": set_id, "template": template["id"], "template_version": version, "report": {k: v for k, v in res["report"].items() if k != "steps"},
                         "steps": res["report"]["steps"], "tables": [e["name"] for e in rs["tables"]]}} | (meta_extra or {})
    if "product" in res["case_attributes"]:
        meta["products"] = course.product_parts(raw)
    out = import_frame(_as_strings(res["log"]), _mapping(res), name or f"{rs['name']} · {pipeline._t(template.get('name'))['en']}",
                       template.get("process"), levels, drop_duplicates=True, source="pipeline",
                       filename=None, settings=settings, meta_extra=meta, replace_id=replace_id)
    ds = store.get_dataset(out["dataset_id"])
    bpmn, absent = _target_fit(template, res["log"])
    if absent:
        res["report"]["warnings"].append(_model_note(absent))
    elif bpmn and not replace_id and not conformance.get_model(ds["id"]):
        try:
            conformance.save_model(ds, name=Path(str(template["target_model"])).stem, kind="bpmn", bpmn=bpmn,
                                   limits=template.get("target_limits"), filename=Path(str(template["target_model"])).name)
        except Exception:  # noqa: BLE001 - a model problem must not block the import
            pass
    return {**out, "report": res["report"]}


def _target_fit(template: dict[str, Any], log: pd.DataFrame) -> tuple[str | None, list[str]]:
    """The template's target model and the model steps that never occur in the log.

    A shipped model describes one variant of an exercise. If some of its steps never happen at all (e.g. no
    technical completion in this course), attaching it would mark every student as deviating, so it is left out.
    """
    if not template.get("target_model"):
        return None, []
    p = config.SAMPLES_DIR / Path(str(template["target_model"])).name
    if not p.exists():
        return None, []
    from . import model as M

    bpmn = p.read_text(encoding="utf-8")
    try:
        need = {t["label"] for t in M.tasks(M.parse_bpmn(bpmn), bpmn)}
    except Exception:  # noqa: BLE001
        return None, []
    return bpmn, sorted(need - set(log["activity"]))


def _model_note(absent: list[str]) -> str:
    return ("The template's target model is not attached, because these steps never occur in the data: "
            + ", ".join(absent) + ". Build a target model on the Conformance page (\u201cUse typical counts from the data\u201d helps).")


def rebuild(ds_id: str) -> dict[str, Any]:
    ds = store.get_dataset(ds_id)
    p = (ds.get("meta") or {}).get("pipeline")
    if not p:
        raise RawError("This dataset was not built from raw SAP tables")
    get(p["raw_id"])
    return build(p["raw_id"], pipeline.get_template(p["template"]), ds["name"], replace_id=ds_id)
