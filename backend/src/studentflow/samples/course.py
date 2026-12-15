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
# issue:<kind>, mismatch (complete, material with another student's number), retry (a dropped first attempt)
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
                                           ("md", 4900000001), ("dl", 80000001), ("bi", 90000001), ("stl", 1), ("rueck", 1))}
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

    def mdoc(ts, user, bwart, mat, **ref) -> None:
        R["MATDOC"].append({"MBLNR": str(next(n["md"])), "MJAHR": str(ts.year), "ZEILE": "1", "MATNR": mat, "BWART": bwart,
                            "CPUDT": d(ts), "CPUTM": t(ts), "USNAM": user, "AUFNR": ref.get("aufnr"), "EBELN": ref.get("ebeln"),
                            "VBELN_IM": ref.get("vbeln"), "KDAUF": None})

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
                R["EBAN"].append({"BANFN": str(next(n["pr"])), "BNFPO": "00010", "MATNR": m, "ERNAM": "MRP Controll", "ESTKZ": "B", "LOEKZ": None, "DISPO": None,
                                  "ERDAT": d(s), "CREATIONDATE": d(s - pd.Timedelta(hours=1)), "CREATIONTIME": t(s - pd.Timedelta(hours=1))})
        pos = {}
        if "po" in done:
            s = next(ts)
            for m in bought:
                for _ in range(2 if issue == "repeated" else 1):
                    po = str(next(n["po"]))
                    pos[m] = po
                    R["EKKO"].append({"EBELN": po, "ERNAM": user, "BSTYP": "F"})
                    R["EKPO"].append({"EBELN": po, "EBELP": "00010", "MATNR": m, "BSTYP": "F", "LOEKZ": None,
                                      "CREATIONDATE": d(s - pd.Timedelta(hours=1)), "CREATIONTIME": t(s - pd.Timedelta(hours=1))})
        if "gr_po" in done:
            s = next(ts)
            for po in {*(r["EBELN"] for r in R["EKPO"] if r["MATNR"] in bought)}:
                mdoc(s, user, "101", next(r["MATNR"] for r in R["EKPO"] if r["EBELN"] == po), ebeln=po)
        orders = {}
        if "prod" in done:
            s = next(ts)
            for m in made:
                o = f"{next(n['ord']):012d}"
                orders[m] = o
                R["AUFK"].append({"AUFNR": o, "ERNAM": user, "ERDAT": d(s), "ERFZEIT": t(s), "AUART": "PP01", "OBJNR": f"OR{o}"})
                R["AFPO"].append({"AUFNR": o, "POSNR": "0001", "MATNR": m, "KDAUF": None})
        for m, o in orders.items():  # part by part: a part is received before the next one uses it
            if "confirm" in done:
                s = next(ts)
                for stokz in ["X", None] if issue == "cancelled" else [None]:
                    R["AFRU"].append({"RUECK": str(next(n["rueck"])), "RMZHL": "1", "AUFNR": o, "VORNR": "0010", "ERSDA": d(s), "ERZET": t(s),
                                      "ERNAM": user, "STOKZ": stokz, "AUERU": "X"})
            if "gi_prod" in done:
                mdoc(next(ts), user, "261", (bom.get(m) or [m])[0], aufnr=o)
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
                if sc.startswith("stuck"):
                    attempt(user, fin, bom, kind, int(sc[5:]), now - pd.Timedelta(days=20))
                elif sc.startswith("k"):
                    attempt(user, fin, bom, kind, int(sc[1:]), now - pd.Timedelta(hours=8))
                else:
                    attempt(user, fin, bom, kind, full, base, issue=sc.split(":")[1] if sc.startswith("issue:") else None)
    # noise for discovery: an unknown user group and the instructor
    R["MARA"].append({"MATNR": "XYZ-TEST-01", "ERNAM": "TMP-01", "ERSDA": d(now), "MTART": "FERT"})
    R["MARA"].append({"MATNR": "DEMO-MBIKE", "ERNAM": "INSTRUCTOR", "ERSDA": d(now), "MTART": "FERT"})
    R["ROSTER"] = [{"USER": u, "LABEL": None} for us in roster().values() for u in us]
    return _frames(R)


def roster() -> dict[str, list[str]]:
    return {g.lower(): [*p["students"], *p["roster_only"]] for g, p in PLAN.items()}
