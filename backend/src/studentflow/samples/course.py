"""Synthetic make-to-order client with three course groups, for the course view and its tests.

BPRO uses the configured prefixes (BP- tutorial, BPW- project). GPRO (GT-/GX-) and CAA (CT-/CP-) use prefixes the
default configuration does not know yet, so discovery has something to find. EXPECTED lists every student's status.
"""

from __future__ import annotations

from collections import defaultdict
from itertools import count

import pandas as pd

from ..course import STEP_IDS
from .raw import _frames

# (user, run, scenario). Scenarios: not_started, master, k<n> (first n steps done, recent), stuck<n>, complete,
# issue:<kind>, mismatch (complete, material with another student's number), retry (a dropped first attempt),
# x:<kind> for the goods movement and operation panels: no261 (one order without goods issue), rev101 (a purchase receipt
# reversed and not posted again), dupgr (a receipt posted twice, plus initial stock), partial (an operation only partially
# confirmed), revconf (an operation's confirmation cancelled and not repeated), noacct (complete, but no account assignment
# to the sales order: documents are found by material); twoso: a complete first sales order, then a second one stuck
# after its first purchase order (the other requisition is not converted)
PLAN = {
    "BPRO": {"prefix": {"tutorial": "BP-", "project": "BPW-"}, "students": {
        "BPRO-01": ("complete", "complete"),
        "BPRO-02": ("retry", "k7"),
        "BPRO-03": ("complete", "issue:reversed"),
        "BPRO-04": ("complete", "master"),
        "BPRO-05": ("complete", "not_started"),
        "BPRO-06": ("stuck4", "not_started"),
        "BPRO-07": ("issue:cancelled", "deep"),
        "BPRO-08": ("mismatch", "not_started"),
        "BPRO-11": ("x:no261", "x:partial"),
        "BPRO-12": ("x:rev101", "x:dupgr"),
        "BPRO-13": ("x:revconf", "k5"),
        "BPRO-14": ("twoso", "x:noacct"),
    }, "roster_only": ["BPRO-09", "BPRO-10"]},
    "GPRO": {"prefix": {"tutorial": "GT-", "project": "GX-"}, "students": {
        "GPRO-01": ("complete", "complete"),
        "GPRO-02": ("complete", "k5"),
        "GPRO-03": ("k9", "not_started"),
        "GPRO-04": ("issue:repeated", "master"),
    }, "roster_only": ["GPRO-05"]},
    "CAA": {"prefix": {"tutorial": "CT-", "project": "CP-"}, "students": {
        "CAA-01": ("complete", "stuck3"),
        "CAA-02": ("complete", "complete"),
        "CAA-03": ("not_started", "not_started"),
        "CAA-04": ("master", "not_started"),
    }, "roster_only": []},
}
EXPECTED = {  # scenario -> status
    "complete": "complete", "retry": "complete", "mismatch": "complete_issues", "deep": "complete",
    "not_started": "not_started", "master": "master_data",
    "x:no261": "stuck", "x:rev101": "stuck", "x:partial": "complete", "x:dupgr": "complete", "x:revconf": "complete_issues",
    "twoso": "stuck", "x:noacct": "complete",
}


def expected_status(scenario: str) -> str:
    if scenario in EXPECTED:
        return EXPECTED[scenario]
    if scenario.startswith("issue:"):
        return "complete_issues"
    if scenario.startswith("stuck"):
        return "stuck"
    return "in_progress"


def _bom(prefix: str, run: str, sid: str, deep: bool) -> tuple[str, dict[str, list[str]], dict[str, str]]:
    """Finished material, BOM {parent: components}, procurement {material: E|F}."""
    m = lambda name: f"{prefix}{name}-{sid}"
    if run == "tutorial":
        fin = m("MBIKE")
        bom = {fin: [m("ENGINE"), m("FRAME")], m("ENGINE"): [m("PISTON")]}
        kind = {fin: "E", m("ENGINE"): "E", m("FRAME"): "F", m("PISTON"): "F"}
    elif deep:  # one more BOM level: gearbox -> gear set -> shaft -> steel
        fin = m("GEARBOX")
        bom = {fin: [m("GEARSET"), m("CASE")], m("GEARSET"): [m("SHAFT")], m("SHAFT"): [m("STEEL")]}
        kind = {fin: "E", m("GEARSET"): "E", m("SHAFT"): "E", m("CASE"): "F", m("STEEL"): "F"}
    else:
        fin = m("EBIKE")
        bom = {fin: [m("MOTOR"), m("BATTERY")], m("MOTOR"): [m("COIL")]}
        kind = {fin: "E", m("MOTOR"): "E", m("BATTERY"): "F", m("COIL"): "F"}
    return fin, bom, kind


def tables(now: pd.Timestamp | None = None) -> dict[str, pd.DataFrame]:
    now = now if now is not None else pd.Timestamp.now(tz="Europe/Berlin").tz_localize(None).floor("min")
    R: dict[str, list[dict]] = defaultdict(list)
    n = {k: count(start) for k, start in (("so", 10001), ("pr", 10000001), ("po", 4500000001), ("ord", 1000001),
                                           ("md", 4900000001), ("dl", 80000001), ("bi", 90000001), ("stl", 1), ("rueck", 1), ("wc", 1))}
    d = lambda ts: ts.strftime("%Y%m%d")
    t = lambda ts: ts.strftime("%H%M%S")

    def master(user: str, fin: str, bom: dict, kind: dict) -> None:
        for mat, k in kind.items():
            R["MARA"].append({"MATNR": mat, "ERNAM": user, "ERSDA": d(now - pd.Timedelta(days=30)), "MTART": "FERT" if mat == fin else "HALB"})
            R["MARC"].append({"MATNR": mat, "WERKS": "1000", "BESKZ": k, "EKGRP": None, "DISPO": None})
            R["MAKT"].append({"MATNR": mat, "SPRAS": "E", "MAKTX": mat.split("-")[1].title()})
        for parent, comps in bom.items():
            stl = f"{next(n['stl']):08d}"
            R["MAST"].append({"MATNR": parent, "WERKS": "1000", "STLAN": "1", "STLNR": stl, "STLAL": "01", "ANNAM": user})
            R["STKO"].append({"STLTY": "M", "STLNR": stl, "STLAL": "01", "STKOZ": "1", "BMENG": "1", "ANNAM": user})
            for i, c in enumerate(comps, 1):
                R["STPO"].append({"STLTY": "M", "STLNR": stl, "STLKN": str(i), "STPOZ": str(i), "IDNRK": c, "MENGE": "1", "ANNAM": user})

    centers: dict[str, str] = {}

    def center(name: str) -> str:
        if name not in centers:
            centers[name] = f"{next(n['wc']):08d}"
            R["CRHD"].append({"OBJTY": "A", "OBJID": centers[name], "ARBPL": name})
        return centers[name]

    def mdoc(ts, user, bwart, mat, of: dict | None = None, line_of: dict | None = None, **ref) -> dict:
        R["MATDOC"].append({"MBLNR": line_of["MBLNR"] if line_of else str(next(n["md"])), "MJAHR": str(ts.year),
                            "ZEILE": f"{int(line_of['ZEILE']) + 1:04d}" if line_of else "0001", "MATNR": mat, "BWART": bwart,
                            "WERKS": "1000", "LGORT": "RM00" if bwart == "561" or ref.get("ebeln") else "FG00", "MENGE": "10.000", "MEINS": "EA",
                            "SHKZG": "H" if bwart in ("261", "601", "102") else "S", "BUDAT": d(ts), "EBELP": "00010" if ref.get("ebeln") else None,
                            "SMBLN": of and of["MBLNR"], "SJAHR": of and of["MJAHR"], "SMBLP": of and of["ZEILE"],
                            "CPUDT": d(ts), "CPUTM": t(ts), "USNAM": user, "AUFNR": ref.get("aufnr"), "EBELN": ref.get("ebeln"),
                            "VBELN_IM": ref.get("vbeln"), "KDAUF": None})
        return R["MATDOC"][-1]

    def attempt(user: str, fin: str, bom: dict, kind: dict, steps: int, start: pd.Timestamp, issue: str | None = None) -> None:
        bought = [m for m, k in kind.items() if k == "F"]
        made = [m for m, k in kind.items() if k == "E"][::-1]  # components before what they go into
        ts = iter(start + pd.Timedelta(minutes=20 * i) for i in range(1000))
        so = str(next(n["so"]))
        done = STEP_IDS[:steps]
        s = next(ts)
        R["VBAK"].append({"VBELN": so, "ERNAM": user, "ERDAT": d(s), "ERZET": t(s), "AUART": "OR", "KUNNR": None})
        R["VBAP"].append({"VBELN": so, "POSNR": "000010", "MATNR": fin, "KWMENG": "1", "ERDAT": d(s)})
        if "mrp" in done:
            s = next(ts)
            for m in bought:
                pr = str(next(n["pr"]))
                R["EBAN"].append({"BANFN": pr, "BNFPO": "00010", "MATNR": m, "ERNAM": "MRP Controll", "ESTKZ": "B", "LOEKZ": None, "DISPO": None,
                                  "MENGE": "10.000", "MEINS": "EA", "BADAT": d(s), "EBELN": None, "EBELP": None,
                                  "ERDAT": d(s), "CREATIONDATE": d(s - pd.Timedelta(hours=1)), "CREATIONTIME": t(s - pd.Timedelta(hours=1))})
                if issue != "noacct":
                    R["EBKN"].append({"BANFN": pr, "BNFPO": "00010", "ZEBKN": "01", "VBELN": so})
        pos = {}
        if "po" in done:
            s = next(ts)
            for m in bought[:1] if issue == "po1" else bought:
                for _ in range(2 if issue == "repeated" else 1):
                    po = str(next(n["po"]))
                    pos[m] = po
                    R["EKKO"].append({"EBELN": po, "ERNAM": user, "BSTYP": "F", "LIFNR": "0000100001"})
                    R["EKPO"].append({"EBELN": po, "EBELP": "00010", "MATNR": m, "BSTYP": "F", "LOEKZ": None, "MENGE": "10.000", "MEINS": "EA",
                                      "NETWR": "250.00", "CREATIONDATE": d(s - pd.Timedelta(hours=1)), "CREATIONTIME": t(s - pd.Timedelta(hours=1))})
                    if issue != "noacct":
                        R["EKKN"].append({"EBELN": po, "EBELP": "00010", "ZEKKN": "01", "VBELN": so})
                    pr = next((r for r in R["EBAN"] if r["MATNR"] == m and not r["EBELN"]), None)
                    if pr:
                        pr.update(EBELN=po, EBELP="00010")
        if "gr_po" in done:
            s = next(ts)
            for po in {*(r["EBELN"] for r in R["EKPO"] if r["MATNR"] in bought)}:
                mdoc(s, user, "101", next(r["MATNR"] for r in R["EKPO"] if r["EBELN"] == po), ebeln=po)
            if issue == "rev101":
                first = next(r for r in R["MATDOC"] if r["EBELN"] == pos[bought[0]])
                mdoc(next(ts), user, "102", bought[0], of=first, ebeln=pos[bought[0]])
            if issue == "dupgr":
                mdoc(next(ts), user, "101", bought[0], ebeln=pos[bought[0]])
                mdoc(next(ts), user, "561", bought[1])
        orders = {}
        if "prod" in done:
            s = next(ts)
            for m in made:
                o = f"{next(n['ord']):012d}"
                orders[m] = o
                R["AUFK"].append({"AUFNR": o, "ERNAM": user, "ERDAT": d(s), "ERFZEIT": t(s), "AUART": "PP01", "OBJNR": f"OR{o}"})
                R["AFPO"].append({"AUFNR": o, "POSNR": "0001", "MATNR": m, "KDAUF": None if issue == "noacct" else so, "PSMNG": "10.000",
                                  "WEMNG": "10.000" if "gr_prod" in done else "0.000", "MEINS": "EA"})
                R["AFKO"].append({"AUFNR": o, "AUFPL": o[2:]})
                for i, (vornr, text, wc) in enumerate((("0010", "Prepare parts", "PREP"), ("0020", "Assemble", "ASSY")), 1):
                    R["AFVC"].append({"AUFPL": o[2:], "APLZL": f"{i:08d}", "VORNR": vornr, "LTXA1": text, "ARBID": center(wc),
                                      "RUECK": f"{next(n['rueck']):010d}", "STEUS": "PP01", "LOEKZ": None})
                for stat, ok in (("I0002", True), ("I0009", "confirm" in done), ("I0012", "gr_prod" in done)):
                    if ok:
                        R["JEST"].append({"OBJNR": f"OR{o}", "STAT": stat, "INACT": None})
        for m, o in orders.items():  # part by part: a part is received before the next one uses it
            if "confirm" in done:
                s = next(ts)
                odd = issue if m == made[-1] else None  # what goes wrong, goes wrong on the finished product's last operation
                for op in [x for x in R["AFVC"] if x["AUFPL"] == o[2:]]:
                    # (cancelled, cancels counter, final): a cancellation is a row of its own with the original's flags
                    last = op["VORNR"] == "0020"
                    rows = [(None, None, "X")]
                    if issue == "cancelled" and last:
                        rows = [("X", None, "X"), (None, "00000001", "X"), (None, None, "X")]
                    elif odd == "revconf" and last:
                        rows = [("X", None, "X"), (None, "00000001", "X")]
                    elif odd == "partial" and last:
                        rows = [(None, None, None)]
                    for k, (stokz, stzhl, final) in enumerate(rows, 1):
                        R["AFRU"].append({"RUECK": op["RUECK"], "RMZHL": f"{k:08d}", "AUFNR": o, "VORNR": op["VORNR"], "ERSDA": d(s), "ERZET": t(s),
                                          "ERNAM": user, "STOKZ": stokz, "STZHL": stzhl or "00000000", "AUERU": final, "MEINH": "EA",
                                          "LMNGA": "0.000" if stokz or stzhl else "10.000" if final else "6.000", "XMNGA": "0.000" if final else "1.000"})
            if "gi_prod" in done and not (issue == "no261" and m == made[0]):
                s = next(ts)
                doc = None
                for c in bom[m]:  # one document with a line per component, like SAP posts it
                    doc = mdoc(s, user, "261", c, line_of=doc, aufnr=o)
            if "gr_prod" in done:
                mdoc(next(ts), user, "101", m, aufnr=o)
        dl = str(next(n["dl"]))
        if "delivery" in done:
            s = next(ts)
            R["LIKP"].append({"VBELN": dl, "ERDAT": d(s), "ERZET": t(s), "ERNAM": user})
            R["LIPS"].append({"VBELN": dl, "POSNR": "000010", "VGBEL": so, "MATNR": fin})
        if "pgi" in done:
            mdoc(next(ts), user, "601", fin, vbeln=dl)
            if issue == "reversed":
                mdoc(next(ts), user, "602", fin, vbeln=dl)
                mdoc(next(ts), user, "601", fin, vbeln=dl)
        if "billing" in done:
            s = next(ts)
            bi = str(next(n["bi"]))
            R["VBRK"].append({"VBELN": bi, "FKART": "F2", "ERDAT": d(s), "ERZET": t(s), "ERNAM": user})
            R["VBRP"].append({"VBELN": bi, "POSNR": "000010", "AUBEL": so})

    for group in PLAN.values():
        for user, scen in group["students"].items():
            sid = user.split("-")[1]
            for run, sc in zip(("tutorial", "project"), scen, strict=True):
                if sc == "not_started":
                    continue
                msid = "99" if sc == "mismatch" else sid
                fin, bom, kind = _bom(group["prefix"][run], run, msid, deep=sc == "deep")
                master(user, fin, bom, kind)
                if sc == "master":
                    continue
                base = now - pd.Timedelta(days=12 if run == "tutorial" else 2)
                full = len(STEP_IDS)
                if sc == "retry":
                    attempt(user, fin, bom, kind, 3, base - pd.Timedelta(days=5))
                if sc == "twoso":
                    attempt(user, fin, bom, kind, full, now - pd.Timedelta(days=40))
                    attempt(user, fin, bom, kind, 4, now - pd.Timedelta(days=20), issue="po1")
                    continue
                if sc.startswith("stuck"):
                    attempt(user, fin, bom, kind, int(sc[5:]), now - pd.Timedelta(days=20))
                elif sc.startswith("k"):
                    attempt(user, fin, bom, kind, int(sc[1:]), now - pd.Timedelta(hours=8))
                else:
                    attempt(user, fin, bom, kind, full, base, issue=sc.split(":")[1] if ":" in sc else None)
    # noise for discovery: an unknown user group and the instructor
    R["MARA"].append({"MATNR": "XYZ-TEST-01", "ERNAM": "TMP-01", "ERSDA": d(now), "MTART": "FERT"})
    R["MARA"].append({"MATNR": "DEMO-MBIKE", "ERNAM": "INSTRUCTOR", "ERSDA": d(now), "MTART": "FERT"})
    R["ROSTER"] = [{"USER": u, "LABEL": None} for us in roster().values() for u in us]
    return _frames(R)


def roster() -> dict[str, list[str]]:
    return {g.lower(): [*p["students"], *p["roster_only"]] for g, p in PLAN.items()}
