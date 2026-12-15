"""Synthetic raw SAP tables (SE16N-style) behind the two sample event logs.

Each event of a sample log is written as the table rows SAP would hold for it (creation times of EBAN/EKPO in UTC,
everything else in system time, payments with a clearing date only). Building the log again with the P2P / MTO
templates gives back the sample, which the tests check. The tables are synthetic: no real student data.
"""

from __future__ import annotations

import io
import zipfile
from collections import defaultdict
from pathlib import Path

import pandas as pd

SYSTEM_TZ = "Europe/Berlin"


def _utc(ts: pd.Timestamp) -> pd.Timestamp:
    return ts.tz_localize(SYSTEM_TZ, ambiguous=False, nonexistent="shift_forward").tz_convert("UTC").tz_localize(None)


def _d(ts: pd.Timestamp) -> str:
    return ts.strftime("%Y-%m-%d 00:00:00")  # how SE16N -> Excel exports dates


def _t(ts: pd.Timestamp) -> str:
    return ts.strftime("%H:%M:%S")


def _split(doc: str) -> tuple[str, str]:
    a, _, b = str(doc).partition("/")
    return a, b


def _frames(rows: dict[str, list[dict]]) -> dict[str, pd.DataFrame]:
    return {k: pd.DataFrame(v).astype("string") for k, v in rows.items() if v}


# --------------------------------------------------------------------------- P2P

def p2p_tables(log: pd.DataFrame) -> dict[str, pd.DataFrame]:
    log = log.copy()
    log["ts"] = pd.to_datetime(log["timestamp"])
    R: dict[str, list[dict]] = defaultdict(list)
    changenr = iter(range(700000, 800000))
    vendors = {}
    for cid, ev in log.sort_values("ts").groupby("case_id", sort=False):
        first = ev.iloc[0]
        po, item = str(first.po_number), str(first.po_item)
        student = first.student
        submi = f"RFQ{str(student)[-3:]}-{po[-3:]}"
        vendors[str(first.vendor_id)] = first.vendor_name
        qty = float(first.quantity)
        val = float(first.net_value_usd)
        pr = ev[ev.activity == "Create Purchase Requisition"]
        rfqs = list(dict.fromkeys(ev.loc[ev.activity == "Create RFQ", "document_number"]))
        rejected = set(ev.loc[ev.activity == "Reject Quotation", "document_number"])
        banfn, bnfpo = _split(pr.iloc[0].document_number) if len(pr) else ("", "")
        for _, e in ev.iterrows():
            a, ts, user, doc = e.activity, e.ts, e.user if isinstance(e.user, str) else None, e.document_number
            if a == "Create Purchase Requisition":
                u = _utc(ts)
                R["EBAN"].append({"BANFN": banfn, "BNFPO": bnfpo, "BSART": "NB", "ERNAM": user, "ERDAT": _d(ts), "MATNR": e.material,
                                  "MENGE": str(int(qty)), "CREATIONDATE": _d(u), "CREATIONTIME": _t(u), "EBELN": po, "EBELP": item})
            elif a == "Create RFQ":
                u = _utc(ts)
                R["EKKO"].append({"EBELN": doc, "BSTYP": "A", "BSART": "AN", "ERNAM": user, "AEDAT": _d(ts), "LIFNR": e.vendor_id, "SUBMI": submi})
                R["EKPO"].append({"EBELN": doc, "EBELP": "10", "BSTYP": "A", "MATNR": e.material, "MENGE": "0", "NETPR": str(round(val / qty, 2)),
                                  "ABSKZ": "X" if doc in rejected else None, "CREATIONDATE": _d(u), "CREATIONTIME": _t(u)})
                R["CDHDR"].append({"OBJECTCLAS": "EINKBELEG", "OBJECTID": doc, "CHANGENR": str(next(changenr)), "USERNAME": user,
                                   "UDATE": _d(ts), "UTIME": _t(ts), "TCODE": "ME41", "CHANGE_IND": "I"})
            elif a in ("Maintain Quotation", "Reject Quotation", "Change RFQ"):
                R["CDHDR"].append({"OBJECTCLAS": "EINKBELEG", "OBJECTID": doc, "CHANGENR": str(next(changenr)), "USERNAME": user,
                                   "UDATE": _d(ts), "UTIME": _t(ts), "TCODE": "ME42" if a == "Change RFQ" else "ME47", "CHANGE_IND": "U"})
            elif a == "Create Purchase Order":
                u = _utc(ts)
                R["EKKO"].append({"EBELN": po, "BSTYP": "F", "BSART": "NB", "ERNAM": user, "AEDAT": _d(ts), "LIFNR": e.vendor_id, "SUBMI": None})
                R["EKPO"].append({"EBELN": po, "EBELP": item, "BSTYP": "F", "MATNR": e.material, "MENGE": str(int(qty)),
                                  "NETPR": str(round(val / qty, 2)), "NETWR": str(val), "BANFN": banfn or None, "BNFPO": bnfpo or None,
                                  "ANFNR": rfqs[0] if rfqs else None, "ANFPS": "10" if rfqs else None,
                                  "ELIKZ": "X" if (ev.activity == "Post Goods Receipt").any() else None, "LOEKZ": None,
                                  "CREATIONDATE": _d(u), "CREATIONTIME": _t(u)})
                R["CDHDR"].append({"OBJECTCLAS": "EINKBELEG", "OBJECTID": po, "CHANGENR": str(next(changenr)), "USERNAME": user,
                                   "UDATE": _d(ts), "UTIME": _t(ts), "TCODE": "ME21N", "CHANGE_IND": "I"})
            elif a in ("Post Goods Receipt", "Reverse Goods Receipt", "Enter Invoice", "Cancel Invoice"):
                belnr, gjahr = _split(doc)
                gr = "Goods Receipt" in a
                R["EKBE"].append({"EBELN": po, "EBELP": item, "VGABE": "1" if gr else "2", "GJAHR": gjahr, "BELNR": belnr,
                                  "BWART": ("102" if a.startswith("Reverse") else "101") if gr else None,
                                  "SHKZG": "H" if a in ("Reverse Goods Receipt", "Cancel Invoice") else "S",
                                  "MENGE": str(int(qty)), "CPUDT": _d(ts), "CPUTM": _t(ts), "ERNAM": user, "BUDAT": _d(ts)})
            elif a == "Clear Invoice (Payment)":
                augbl, _ = _split(doc)
                for _, inv in ev[ev.activity.isin(["Enter Invoice", "Cancel Invoice"])].iterrows():
                    belnr, gjahr = _split(inv.document_number)
                    R["BSAK"].append({"BUKRS": "US00", "LIFNR": e.vendor_id, "AUGDT": _d(ts), "AUGBL": augbl, "GJAHR": gjahr,
                                      "BELNR": belnr, "BLART": "RE", "SHKZG": "H", "DMBTR": f"{val:,.2f}"})
                R["BSAK"].append({"BUKRS": "US00", "LIFNR": e.vendor_id, "AUGDT": _d(ts), "AUGBL": augbl, "GJAHR": _split(doc)[1],
                                  "BELNR": augbl, "BLART": "KZ", "SHKZG": "S", "DMBTR": f"{val:,.2f}"})
    R["LFA1"] = [{"LIFNR": k, "NAME1": v, "LAND1": "US", "KTOKK": "KRED"} for k, v in vendors.items()]
    return _frames(R)


# --------------------------------------------------------------------------- MTO

MTO_PARTS = {"Engine": "BPW-ENGINE", "Motorbike": "BPW-MBIKE"}


def mto_tables(log: pd.DataFrame) -> dict[str, pd.DataFrame]:
    log = log.copy()
    log["ts"] = pd.to_datetime(log["timestamp"])
    R: dict[str, list[dict]] = defaultdict(list)
    banfn_mrp = iter(range(10090001, 10099999))
    matdoc_line = defaultdict(int)
    chg = iter(range(500000, 900000))
    rueck = iter(range(100000, 900000))
    mats = {}
    k = 0
    for cid, ev in log.sort_values("ts").groupby("case_id", sort=False):
        k += 1
        first = ev.iloc[0]
        so = str(first.sales_order)
        student = first.student
        fin = first.material
        suffix = str(fin).rsplit("-", 1)[-1]
        mats[fin] = ("Motorbike", first.purchasing_group, first.mrp_controller)
        orders: dict[str, str] = {}
        delivery = None
        # every 4th case leaves the sales-order references empty, like students who skipped them in SAP:
        # the template then assigns those documents to the student's latest sales order before them
        link_so = k % 4 != 0
        for _, e in ev.iterrows():
            a, ts, user, doc = e.activity, e.ts, e.user, str(e.document_number)
            if a == "Create Sales Order":
                R["VBAK"].append({"VBELN": so, "AUART": "OR", "ERDAT": _d(ts), "ERZET": _t(ts), "ERNAM": user, "KUNNR": e.customer, "VKORG": "DN00"})
                R["VBAP"].append({"VBELN": so, "POSNR": "10", "MATNR": fin, "KWMENG": str(e.order_quantity), "ERDAT": _d(ts)})
            elif a in ("Run MRP", "Create Purchase Requisition"):
                u = _utc(ts)
                if a == "Run MRP":
                    banfn, bnfpo, estkz = str(next(banfn_mrp)), "10", "B"
                else:
                    banfn, bnfpo = _split(doc)
                    estkz = "R"
                R["EBAN"].append({"BANFN": banfn, "BNFPO": bnfpo, "BSART": "NB", "ESTKZ": estkz, "ERNAM": user, "ERDAT": _d(ts),
                                  "MATNR": f"BPW-PARTS-{suffix}", "DISPO": e.mrp_controller, "EKGRP": e.purchasing_group,
                                  "LOEKZ": None, "CREATIONDATE": _d(u), "CREATIONTIME": _t(u)})
                if link_so:
                    R["EBKN"].append({"BANFN": banfn, "BNFPO": bnfpo, "ZEBKN": "1", "VBELN": so, "VBELP": "10"})
            elif a == "Create Purchase Order":
                u = _utc(ts)
                R["EKKO"].append({"EBELN": doc, "BSTYP": "F", "BSART": "NB", "ERNAM": user, "AEDAT": _d(ts), "EKGRP": e.purchasing_group})
                R["EKPO"].append({"EBELN": doc, "EBELP": "10", "BSTYP": "F", "MATNR": f"BPW-PARTS-{suffix}", "KNTTP": "E", "LOEKZ": None,
                                  "CREATIONDATE": _d(u), "CREATIONTIME": _t(u)})
                if link_so:
                    R["EKKN"].append({"EBELN": doc, "EBELP": "10", "ZEKKN": "1", "VBELN": so, "VBELP": "10"})
            elif a.startswith("Create Production Order"):
                part = a[a.index("(") + 1:-1]
                mat = f"{MTO_PARTS[part]}-{suffix}"
                mats[mat] = (part, e.purchasing_group, e.mrp_controller)
                orders[part] = doc
                R["AUFK"].append({"AUFNR": doc, "AUART": "PP01", "ERNAM": user, "ERDAT": _d(ts), "ERFZEIT": _t(ts), "OBJNR": f"OR{int(doc):012d}"})
                R["AFPO"].append({"AUFNR": doc, "POSNR": "0001", "MATNR": mat, "KDAUF": so if link_so else None, "KDPOS": "10" if link_so else None})
            elif a.startswith("Release Production Order"):
                R["JCDS"].append({"OBJNR": f"OR{int(doc):012d}", "STAT": "I0002", "CHGNR": str(next(chg)), "USNAM": user,
                                  "UDATE": _d(ts), "UTIME": _t(ts), "INACT": None, "CHIND": "I"})
            elif a.startswith("Confirm Operation"):
                aufnr, vornr = _split(doc)
                R["AFRU"].append({"RUECK": str(next(rueck)), "RMZHL": "1", "AUFNR": aufnr, "VORNR": vornr, "ERSDA": _d(ts), "ERZET": _t(ts),
                                  "ERNAM": user, "STOKZ": None, "AUERU": "X"})
            elif a == "Create Delivery":
                delivery = doc
                R["LIKP"].append({"VBELN": doc, "LFART": "LF", "ERDAT": _d(ts), "ERZET": _t(ts), "ERNAM": user, "KUNNR": e.customer})
                R["LIPS"].append({"VBELN": doc, "POSNR": "10", "MATNR": fin, "VGBEL": so, "VGPOS": "10"})
            elif a == "Create Billing Document":
                R["VBRK"].append({"VBELN": doc, "FKART": "F2", "ERDAT": _d(ts), "ERZET": _t(ts), "ERNAM": user, "KUNAG": e.customer})
                R["VBRP"].append({"VBELN": doc, "POSNR": "10", "AUBEL": so, "AUPOS": "10", "MATNR": fin})
            else:  # material documents
                mblnr, mjahr = _split(doc)
                matdoc_line[doc] += 1
                row = {"MBLNR": mblnr, "MJAHR": mjahr, "ZEILE": str(matdoc_line[doc]), "CPUDT": _d(ts), "CPUTM": _t(ts), "USNAM": user,
                       "BWART": None, "MATNR": None, "EBELN": None, "AUFNR": None, "KDAUF": None, "VBELN_IM": None}
                if a == "Post Goods Receipt (Purchased Parts)":
                    po = ev.loc[ev.activity == "Create Purchase Order", "document_number"]
                    row |= {"BWART": "101", "MATNR": f"BPW-PARTS-{suffix}", "EBELN": po.iloc[-1] if len(po) else None, "KDAUF": so if link_so else None}
                elif a.startswith("Goods Issue for Production") or a.startswith("Goods Receipt Production Order"):
                    part = a[a.index("(") + 1:-1]
                    row |= {"BWART": "261" if a.startswith("Goods Issue") else "101", "AUFNR": orders.get(part),
                            "MATNR": f"{MTO_PARTS[part]}-{suffix}"}
                elif a in ("Post Goods Issue (Delivery)", "Reverse Goods Issue (Delivery)"):
                    row |= {"BWART": "601" if a.startswith("Post") else "602", "MATNR": fin, "VBELN_IM": delivery, "KDAUF": so}
                else:
                    raise ValueError(f"no table rule for sample activity {a}")
                R["MATDOC"].append(row)
    R["MAKT"] = [{"MATNR": m, "SPRAS": "E", "MAKTX": v[0]} for m, v in mats.items()]
    # master data: each student's materials and BOMs (motorbike -> engine + parts, engine -> parts)
    creator = {m: "BPRO-" + m.rsplit("-", 1)[-1] for m in mats}
    for m in sorted({*mats, *(f"BPW-PARTS-{m.rsplit('-', 1)[-1]}" for m in mats)}):
        R["MARA"].append({"MATNR": m, "ERNAM": creator.get(m, "BPRO-" + m.rsplit("-", 1)[-1]), "ERSDA": "2025-11-01", "MTART": "HALB"})
    for i, m in enumerate(sorted(mats), 1):
        suffix = m.rsplit("-", 1)[-1]
        comps = [f"BPW-ENGINE-{suffix}", f"BPW-PARTS-{suffix}"] if m.startswith("BPW-MBIKE") else [f"BPW-PARTS-{suffix}"]
        stlnr = f"{i:08d}"
        R["MAST"].append({"MATNR": m, "WERKS": "DL00", "STLAN": "1", "STLNR": stlnr, "STLAL": "01", "ANDAT": "2025-11-01", "ANNAM": creator[m]})
        R["STKO"].append({"STLTY": "M", "STLNR": stlnr, "STLAL": "01", "STKOZ": "1", "BMENG": "1", "ANDAT": "2025-11-01", "ANNAM": creator[m]})
        for k, c in enumerate(comps, 1):
            R["STPO"].append({"STLTY": "M", "STLNR": stlnr, "STLKN": str(k), "STPOZ": str(k), "IDNRK": c, "MENGE": "1", "POSTP": "L",
                              "ANDAT": "2025-11-01", "ANNAM": creator[m]})
    R["MARC"] = [{"MATNR": m, "WERKS": "DL00", "EKGRP": v[1], "DISPO": v[2], "BESKZ": "E", "SOBSL": None} for m, v in mats.items()]
    return _frames(R)


def write_zip(tables: dict[str, pd.DataFrame], path: Path | str, prefix: str) -> Path:
    path = Path(path)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, df in sorted(tables.items()):
            buf = io.StringIO()
            df.to_csv(buf, index=False)
            z.writestr(f"{prefix}_{name}.csv", buf.getvalue())
    return path


def write_all(samples_dir: Path | str) -> dict[str, Path]:
    d = Path(samples_dir)
    out = {}
    from .more import mts_tables, o2c_tables

    for key, fn in (("p2p", p2p_tables), ("mto", mto_tables), ("o2c", o2c_tables), ("mts", mts_tables)):
        log = pd.read_csv(d / f"sample_{key}_eventlog.csv", dtype=str, keep_default_na=False).replace("", None)
        out[key] = write_zip(fn(log), d / f"sample_{key}_sap_tables.zip", f"SE16N_SAMPLE_{key.upper()}")
    return out
