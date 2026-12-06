"""Synthetic Order-to-Cash and Make-to-Stock samples (GBI client 204 style, LEARN-7xx students).

Like generate.py: deterministic, ~40 students each plus the instructor, a few deliberate problems
(listed in O2C_ISSUES / MTS_ISSUES). The O2C sample also hides one pattern for the Root Cause page:
in the summer semester, customer "Rocky Mountain Bike Shop" mostly does not pay (no incoming payment). `o2c_tables` / `mts_tables` write each event as the SAP rows
behind it, so the o2c / mts templates can be checked to rebuild the logs exactly.
"""

from __future__ import annotations

import random
from collections import defaultdict
from datetime import datetime, timedelta

import pandas as pd

from .generate import Clock, _fmt, semester
from .raw import _d, _frames, _split, _t

COLUMNS_O2C = [
    "case_id", "activity", "timestamp", "user", "document_number", "document_type",
    "student", "semester", "sales_order", "customer", "customer_name", "material", "quantity", "net_value",
    "instructor_case",
]
COLUMNS_MTS = [
    "case_id", "activity", "timestamp", "user", "document_number", "document_type",
    "student", "semester", "production_order", "material", "material_description", "quantity", "plant",
    "from_planned_order", "instructor_case",
]

CUSTOMERS = [("25000", "Philly Bikes"), ("25001", "Beantown Bikes"), ("25002", "Rocky Mountain Bike Shop"), ("25003", "Silicon Valley Bikes")]
PRODUCTS = [("DXTR", "Deluxe Touring Bike (black)", 3000), ("PRTR", "Professional Touring Bike (black)", 5000), ("ORMN", "Men's Off Road Bike", 3200)]

O2C_ISSUES: dict[int, list[str]] = {
    703: ["no_quotation"],
    708: ["billing_before_gi"],
    712: ["gi_reversed"],
    717: ["billing_cancelled"],
    721: ["payment_missing"],
    726: ["stopped_after_delivery"],
    730: ["partial_delivery"],
    735: ["so_changed"],
}
MTS_ISSUES: dict[int, list[str]] = {
    704: ["gi_missing"],
    709: ["operation_not_confirmed"],
    713: ["gr_before_confirmation"],
    718: ["confirmation_cancelled"],
    722: ["not_completed"],
    727: ["partial_gr"],
    731: ["not_released_first"],
}


def _students(rng: random.Random, first: int, last: int):
    for num in list(range(first, last + 1)) + [0]:
        instructor = num == 0
        base = datetime(2025, 11, 10) if num % 2 or instructor else datetime(2026, 5, 11)
        start = base + timedelta(days=rng.randint(0, 35), hours=rng.randint(8, 15), minutes=rng.randint(0, 59))
        yield num, instructor, ("INSTRUCTOR" if instructor else f"LEARN-{num}"), start


# --------------------------------------------------------------------------- O2C logs

def o2c_rows(rng: random.Random) -> list[dict]:
    rows: list[dict] = []
    k = {"qt": 20000100, "so": 5000100, "dlv": 80001100, "bill": 90001100, "mat": 4900020100, "pay": 1400000100}

    def nxt(key: str) -> int:
        k[key] += 1
        return k[key]

    for num, instructor, user, start in _students(rng, 701, 740):
        issues = O2C_ISSUES.get(num, [])
        c = Clock(start, rng)
        cust = CUSTOMERS[num % len(CUSTOMERS)]
        prod = PRODUCTS[num % len(PRODUCTS)]
        qty = rng.choice([5, 10, 15])
        so = nxt("so")
        attrs = {
            "student": user, "semester": semester(c.t), "sales_order": str(so), "customer": cust[0], "customer_name": cust[1],
            "material": f"{prod[0]}1{num % 1000:03d}" if not instructor else f"{prod[0]}1000", "quantity": str(qty),
            "net_value": str(qty * prod[2]), "instructor_case": "yes" if instructor else "no",
        }
        case = str(so)

        def ev(act: str, t: datetime, doc: str | None, dtype: str, u: str | None = user) -> None:
            rows.append({"case_id": case, "activity": act, "timestamp": _fmt(t), "user": u, "document_number": doc, "document_type": dtype, **attrs})

        if "no_quotation" not in issues:
            ev("Create Quotation", c.t, str(nxt("qt")), "Quotation")
            c.step(300, 1800)
        ev("Create Sales Order", c.t, str(so), "Sales order")
        if "so_changed" in issues:
            ev("Change Sales Order", c.step(), str(so), "Sales order change")
        year = c.t.year
        deliveries = 2 if "partial_delivery" in issues else 1
        dlvs = []
        for _ in range(deliveries):
            d = nxt("dlv")
            dlvs.append(d)
            ev("Create Delivery", c.step(), str(d), "Delivery")
        if "stopped_after_delivery" in issues:
            continue
        bill = None
        if "billing_before_gi" in issues:
            bill = nxt("bill")
            ev("Create Billing Document", c.step(), str(bill), "Billing document")
        for d in dlvs:
            ev("Post Goods Issue", c.step(), f"{nxt('mat')}/{year}", "Material document")
            if "gi_reversed" in issues:
                ev("Reverse Goods Issue", c.step(), f"{nxt('mat')}/{year}", "Material document")
                ev("Post Goods Issue", c.step(), f"{nxt('mat')}/{year}", "Material document")
        if bill is None:
            bill = nxt("bill")
            ev("Create Billing Document", c.step(), str(bill), "Billing document")
        if "billing_cancelled" in issues:
            ev("Cancel Billing Document", c.step(), str(nxt("bill")), "Billing document")
            bill = nxt("bill")
            ev("Create Billing Document", c.step(), str(bill), "Billing document")
        # planted pattern for the Root Cause page: in the summer semester one customer rarely pays
        late_payer = cust[1] == "Rocky Mountain Bike Shop" and attrs["semester"].startswith("SS") and num % 5 != 0
        if "payment_missing" in issues or late_payer:
            continue
        pay_day = c.jump(days=rng.randint(0, 3)).replace(hour=23, minute=59, second=59)
        ev("Post Incoming Payment", pay_day, f"{nxt('pay')}/{pay_day.year}", "Clearing document", None)
    return rows


# --------------------------------------------------------------------------- MTS logs

def mts_rows(rng: random.Random) -> list[dict]:
    rows: list[dict] = []
    k = {"ord": 1000500, "mat": 4900030100, "plan": 300}

    def nxt(key: str) -> int:
        k[key] += 1
        return k[key]

    for num, instructor, user, start in _students(rng, 701, 740):
        issues = MTS_ISSUES.get(num, [])
        c = Clock(start, rng)
        prod = PRODUCTS[num % len(PRODUCTS)]
        aufnr = nxt("ord")
        qty = rng.choice([10, 20, 25])
        planned = num % 3 != 0
        if planned:
            nxt("plan")
        attrs = {
            "student": user, "semester": semester(c.t), "production_order": str(aufnr),
            "material": f"{prod[0]}1{num % 1000:03d}" if not instructor else f"{prod[0]}1000", "material_description": prod[1],
            "quantity": str(qty), "plant": "DL00", "from_planned_order": "yes" if planned else "no", "instructor_case": "yes" if instructor else "no",
        }
        case = str(aufnr)
        year = c.t.year

        def ev(act: str, t: datetime, doc: str, dtype: str) -> None:
            rows.append({"case_id": case, "activity": act, "timestamp": _fmt(t), "user": user, "document_number": doc, "document_type": dtype, **attrs})

        ev("Create Production Order", c.t, str(aufnr), "Production order")
        release_after = "not_released_first" in issues
        if not release_after:
            ev("Release Production Order", c.step(), str(aufnr), "Production order")
        if "gi_missing" not in issues:
            ev("Goods Issue for Production", c.step(), f"{nxt('mat')}/{year}", "Material document")
        if release_after:
            ev("Release Production Order", c.step(), str(aufnr), "Production order")
        ops = ["0010", "0020", "0030"]
        if "operation_not_confirmed" in issues:
            ops = ["0010", "0030"]
        gr_early = "gr_before_confirmation" in issues
        if gr_early:
            ev("Goods Receipt Production Order", c.step(), f"{nxt('mat')}/{year}", "Material document")
        for op in ops:
            ev(f"Confirm Operation {op}", c.step(), f"{aufnr}/{op}", "Confirmation")
            if op == "0020" and "confirmation_cancelled" in issues:
                ev(f"Cancel Confirmation {op}", c.step(), f"{aufnr}/{op}", "Confirmation")
                ev(f"Confirm Operation {op}", c.step(), f"{aufnr}/{op}", "Confirmation")
        if not gr_early:
            for _ in range(2 if "partial_gr" in issues else 1):
                ev("Goods Receipt Production Order", c.step(), f"{nxt('mat')}/{year}", "Material document")
        if "not_completed" not in issues:
            ev("Complete Technically", c.step(), str(aufnr), "Production order")
    return rows


# --------------------------------------------------------------------------- SAP tables behind the logs

def o2c_tables(log: pd.DataFrame) -> dict[str, pd.DataFrame]:
    log = log.copy()
    log["ts"] = pd.to_datetime(log["timestamp"])
    R: dict[str, list[dict]] = defaultdict(list)
    chg = iter(range(800000, 900000))
    belnr = iter(range(100000100, 100999999))
    custs = {}
    line = defaultdict(int)
    for _, ev in log.sort_values("ts").groupby("case_id", sort=False):
        f = ev.iloc[0]
        so, mat, qty, val = str(f.sales_order), f.material, str(f.quantity), float(f.net_value)
        custs[f.customer] = f.customer_name
        quotes = ev.loc[ev.activity == "Create Quotation", "document_number"].tolist()
        dlvs = ev.loc[ev.activity == "Create Delivery", "document_number"].tolist()
        gi_n = 0
        bills = []
        for _, e in ev.iterrows():
            a, ts, user, doc = e.activity, e.ts, e.user, e.document_number
            if a == "Create Quotation":
                R["VBAK"].append({"VBELN": doc, "AUART": "QT", "VBTYP": "B", "ERDAT": _d(ts), "ERZET": _t(ts), "ERNAM": user, "KUNNR": f.customer, "NETWR": str(val)})
                R["VBAP"].append({"VBELN": doc, "POSNR": "10", "MATNR": mat, "KWMENG": qty, "NETWR": str(val), "VGBEL": None})
            elif a == "Create Sales Order":
                R["VBAK"].append({"VBELN": so, "AUART": "OR", "VBTYP": "C", "ERDAT": _d(ts), "ERZET": _t(ts), "ERNAM": user, "KUNNR": f.customer, "NETWR": str(val)})
                R["VBAP"].append({"VBELN": so, "POSNR": "10", "MATNR": mat, "KWMENG": qty, "NETWR": str(val), "VGBEL": quotes[0] if quotes else None})
            elif a == "Change Sales Order":
                R["CDHDR"].append({"OBJECTCLAS": "VERKBELEG", "OBJECTID": so, "CHANGENR": str(next(chg)), "USERNAME": user,
                                   "UDATE": _d(ts), "UTIME": _t(ts), "TCODE": "VA02", "CHANGE_IND": "U"})
            elif a == "Create Delivery":
                R["LIKP"].append({"VBELN": doc, "LFART": "LF", "ERDAT": _d(ts), "ERZET": _t(ts), "ERNAM": user, "KUNNR": f.customer})
                R["LIPS"].append({"VBELN": doc, "POSNR": "10", "MATNR": mat, "LFIMG": qty, "VGBEL": so, "VGPOS": "10"})
            elif a in ("Post Goods Issue", "Reverse Goods Issue"):
                mblnr, mjahr = _split(doc)
                post = a == "Post Goods Issue"
                # the n-th goods issue belongs to the n-th delivery (a reversal and repost stay on the same one)
                dlv = dlvs[min(gi_n, len(dlvs) - 1)]
                if post and not (ev.activity == "Reverse Goods Issue").any():
                    gi_n += 1
                line[doc] += 1
                R["MATDOC"].append({"MBLNR": mblnr, "MJAHR": mjahr, "ZEILE": str(line[doc]), "CPUDT": _d(ts), "CPUTM": _t(ts), "USNAM": user,
                                    "BWART": "601" if post else "602", "MATNR": mat, "VBELN_IM": dlv, "AUFNR": None, "EBELN": None})
            elif a in ("Create Billing Document", "Cancel Billing Document"):
                cancel = a.startswith("Cancel")
                R["VBRK"].append({"VBELN": doc, "FKART": "S1" if cancel else "F2", "ERDAT": _d(ts), "ERZET": _t(ts), "ERNAM": user,
                                  "KUNAG": f.customer, "SFAKN": bills[-1] if cancel and bills else None, "NETWR": str(val)})
                R["VBRP"].append({"VBELN": doc, "POSNR": "10", "AUBEL": so, "AUPOS": "10", "VGBEL": dlvs[-1] if dlvs else None, "MATNR": mat})
                if not cancel:
                    bills.append(doc)
            elif a == "Post Incoming Payment":
                augbl, _ = _split(doc)
                # invoice line (cleared by the payment) and the payment line itself
                R["BSAD"].append({"BUKRS": "US00", "KUNNR": f.customer, "AUGDT": _d(ts), "AUGBL": augbl, "GJAHR": str(ts.year),
                                  "BELNR": str(next(belnr)), "BLART": "RV", "VBELN": bills[-1], "SHKZG": "S", "DMBTR": f"{val:,.2f}"})
                R["BSAD"].append({"BUKRS": "US00", "KUNNR": f.customer, "AUGDT": _d(ts), "AUGBL": augbl, "GJAHR": str(ts.year),
                                  "BELNR": augbl, "BLART": "DZ", "VBELN": None, "SHKZG": "H", "DMBTR": f"{val:,.2f}"})
            else:
                raise ValueError(f"no table rule for {a}")
    R["KNA1"] = [{"KUNNR": k_, "NAME1": v, "LAND1": "US"} for k_, v in custs.items()]
    return _frames(R)


def mts_tables(log: pd.DataFrame) -> dict[str, pd.DataFrame]:
    log = log.copy()
    log["ts"] = pd.to_datetime(log["timestamp"])
    R: dict[str, list[dict]] = defaultdict(list)
    chg = iter(range(600000, 700000))
    rueck = iter(range(200000, 900000))
    plnum = iter(range(300, 9999))
    mats = {}
    line = defaultdict(int)
    for _, ev in log.sort_values("ts").groupby("case_id", sort=False):
        f = ev.iloc[0]
        aufnr = str(f.production_order)
        objnr = f"OR{int(aufnr):012d}"
        mats[f.material] = f.material_description
        last_conf: dict[str, str] = {}
        for _, e in ev.iterrows():
            a, ts, user, doc = e.activity, e.ts, e.user, e.document_number
            if a == "Create Production Order":
                R["AUFK"].append({"AUFNR": aufnr, "AUART": "PP01", "AUTYP": "10", "ERNAM": user, "ERDAT": _d(ts), "ERFZEIT": _t(ts), "OBJNR": objnr, "WERKS": f.plant})
                pl = str(next(plnum)) if f.from_planned_order == "yes" else None
                R["AFKO"].append({"AUFNR": aufnr, "PLNUM": pl, "GSTRP": _d(ts), "GLTRP": _d(ts + pd.Timedelta(days=5)), "FTRMI": None})
                R["AFPO"].append({"AUFNR": aufnr, "POSNR": "0001", "MATNR": f.material, "PSMNG": str(f.quantity), "KDAUF": None, "PLNUM": pl, "DWERK": f.plant})
            elif a in ("Release Production Order", "Complete Technically"):
                R["JCDS"].append({"OBJNR": objnr, "STAT": "I0002" if a.startswith("Release") else "I0045", "CHGNR": str(next(chg)), "USNAM": user,
                                  "UDATE": _d(ts), "UTIME": _t(ts), "INACT": None, "CHIND": "I"})
                if a.startswith("Release"):  # actual release date, as in a real AFKO (FTRMI)
                    next(k for k in reversed(R["AFKO"]) if k["AUFNR"] == aufnr)["FTRMI"] = _d(ts)
            elif a.startswith("Confirm Operation") or a.startswith("Cancel Confirmation"):
                _, vornr = _split(doc)
                cancel = a.startswith("Cancel")
                rk = last_conf.get(vornr) if cancel else str(next(rueck))
                R["AFRU"].append({"RUECK": rk, "RMZHL": "2" if cancel else "1", "AUFNR": aufnr, "VORNR": vornr, "ERSDA": _d(ts), "ERZET": _t(ts),
                                  "ERNAM": user, "STOKZ": "X" if cancel else None, "LMNGA": str(f.quantity)})
                if not cancel:
                    last_conf[vornr] = rk
            elif a in ("Goods Issue for Production", "Goods Receipt Production Order"):
                mblnr, mjahr = _split(doc)
                line[doc] += 1
                R["MATDOC"].append({"MBLNR": mblnr, "MJAHR": mjahr, "ZEILE": str(line[doc]), "CPUDT": _d(ts), "CPUTM": _t(ts), "USNAM": user,
                                    "BWART": "261" if a.startswith("Goods Issue") else "101", "MATNR": f.material, "AUFNR": aufnr, "VBELN_IM": None, "EBELN": None})
            else:
                raise ValueError(f"no table rule for {a}")
    R["MAKT"] = [{"MATNR": m, "SPRAS": "E", "MAKTX": d} for m, d in mats.items()]
    return _frames(R)


def logs() -> dict[str, tuple[list[str], list[dict]]]:
    return {"o2c": (COLUMNS_O2C, o2c_rows(random.Random(43))), "mts": (COLUMNS_MTS, mts_rows(random.Random(44)))}
