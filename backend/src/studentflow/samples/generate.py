"""Synthetic sample data: P2P (client 204 style) and MTO (BPRO, client 101 style).

~50 students each, fully deterministic (fixed seed). A handful of students get a
deliberate, documented problem; `expected_issues.json` lists them so the tests can
check the student view finds exactly those problems.

Run:  uv run python -m studentflow.samples.generate [out_dir]
"""

from __future__ import annotations

import csv
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

COLUMNS_P2P = [
    "case_id", "activity", "timestamp", "user", "document_number", "document_type",
    "po_number", "po_item", "student", "semester", "material", "vendor_id", "vendor_name",
    "quantity", "net_value_usd", "instructor_case",
]
COLUMNS_MTO = [
    "case_id", "activity", "timestamp", "user", "document_number", "document_type",
    "student", "semester", "sales_order", "material", "customer", "purchasing_group",
    "mrp_controller", "order_quantity", "instructor_case",
]

VENDORS = [("1003089", "Mid-West Supply"), ("1003090", "Rocky Mountain Bikes"), ("1003091", "Space Bike Composites"), ("1003092", "Olympic Protective Gear")]

# student number -> list of issue ids that were planted on purpose
P2P_ISSUES: dict[int, list[str]] = {
    703: ["po_without_pr"],
    707: ["invoice_before_gr"],
    712: ["rfq_repeated"],
    716: ["gr_reversed"],
    721: ["stopped_after_po"],
    725: ["long_gap_po_gr"],
    730: ["invoice_cancelled"],
    734: ["payment_missing"],
    738: ["partial_delivery"],
}
MTO_ISSUES: dict[int, list[str]] = {
    4: ["goods_issue_missing"],
    9: ["operation_not_confirmed"],
    13: ["po_without_pr"],
    17: ["mrp_repeated"],
    21: ["goods_issue_reversed"],
    26: ["billing_missing"],
    30: ["long_gap_so_mrp"],
    35: ["wrong_order_motorbike_before_engine_gr"],
}


def semester(ts: datetime) -> str:
    if ts.month >= 10:
        return f"WS {ts.year}/{str(ts.year + 1)[-2:]}"
    if ts.month <= 3:
        return f"WS {ts.year - 1}/{str(ts.year)[-2:]}"
    return f"SS {ts.year}"


class Clock:
    """Advances in small, human-looking steps (students click through in minutes)."""

    def __init__(self, start: datetime, rng: random.Random):
        self.t = start
        self.rng = rng

    def step(self, lo: int = 40, hi: int = 420) -> datetime:
        self.t += timedelta(seconds=self.rng.randint(lo, hi))
        return self.t

    def jump(self, **kw) -> datetime:
        self.t += timedelta(**kw)
        return self.t


def _fmt(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S")


# --------------------------------------------------------------------------- P2P

def p2p_rows(rng: random.Random) -> list[dict]:
    rows: list[dict] = []
    counters = {"pr": 10000100, "rfq": 6000000100, "po": 4500000100, "mat": 5000000100, "inv": 5105600100, "pay": 1500000100}

    def nxt(k: str) -> int:
        counters[k] += 1
        return counters[k]

    students = [(n, False) for n in range(701, 751)] + [(0, True)]
    for num, instructor in students:
        user = "INSTRUCTOR" if instructor else f"LEARN-{num}"
        issues = P2P_ISSUES.get(num, [])
        base = datetime(2025, 10, 20) if num % 2 or instructor else datetime(2026, 4, 20)
        start = base + timedelta(days=rng.randint(0, 40), hours=rng.randint(8, 15), minutes=rng.randint(0, 59))
        c = Clock(start, rng)
        po = nxt("po")
        case = f"{po}-10"
        vendor = VENDORS[rng.randrange(len(VENDORS))]
        qty = rng.choice([100, 150, 200])
        mat = "CHLK1000" if instructor else f"CHLK1{num}"
        attrs = {
            "po_number": str(po), "po_item": "10", "student": user, "semester": semester(start),
            "material": mat, "vendor_id": vendor[0], "vendor_name": vendor[1], "quantity": qty,
            "net_value_usd": qty * 32, "instructor_case": "yes" if instructor else "no",
        }

        def ev(act: str, t: datetime, doc: str, dtype: str, by: str | None = user) -> None:
            rows.append({"case_id": case, "activity": act, "timestamp": _fmt(t), "user": by or "",
                         "document_number": doc, "document_type": dtype, **attrs})

        if "po_without_pr" not in issues:
            ev("Create Purchase Requisition", c.t, f"{nxt('pr')}/10", "PR")
        n_rfq = 6 if "rfq_repeated" in issues else 3
        rfqs = [nxt("rfq") for _ in range(n_rfq)]
        for r in rfqs:
            ev("Create RFQ", c.step(), str(r), "RFQ")
        for r in rfqs[:3]:
            ev("Maintain Quotation", c.step(), str(r), "Quotation")
        for r in rfqs[1:3]:
            ev("Reject Quotation", c.step(30, 120), str(r), "Quotation")
        ev("Create Purchase Order", c.step(), str(po), "PO")
        if "stopped_after_po" in issues:
            continue
        if "long_gap_po_gr" in issues:
            c.jump(hours=48)
        year = c.t.year

        def gr(t: datetime) -> None:
            ev("Post Goods Receipt", t, f"{nxt('mat')}/{year}", "Material document")

        def invoice(t: datetime) -> None:
            ev("Enter Invoice", t, f"{nxt('inv')}/{year}", "Invoice")

        if "invoice_before_gr" in issues:
            invoice(c.step())
            c.jump(days=2)
            gr(c.step())
        else:
            if "partial_delivery" in issues:
                gr(c.step())
            gr(c.step())
            if "gr_reversed" in issues:
                ev("Reverse Goods Receipt", c.step(), f"{nxt('mat')}/{year}", "Material document")
                gr(c.step())
            invoice(c.step())
            if "invoice_cancelled" in issues:
                ev("Cancel Invoice", c.step(), f"{nxt('inv')}/{year}", "Invoice")
                invoice(c.step())
        if "payment_missing" in issues:
            continue
        pay_day = c.t.replace(hour=23, minute=59, second=59)
        ev("Clear Invoice (Payment)", pay_day, f"{nxt('pay')}/{year}", "Clearing document", by=None)
    return rows


# --------------------------------------------------------------------------- MTO

def mto_rows(rng: random.Random) -> list[dict]:
    rows: list[dict] = []
    k = {"so": 1100, "pr": 10010100, "po": 4500010100, "mat": 4900010100, "pord": 1000400, "dlv": 80000100, "bill": 90000100, "conf": 70000}

    def nxt(key: str) -> int:
        k[key] += 1
        return k[key]

    students = [(n, False) for n in range(1, 51)] + [(0, True)]
    for num, instructor in students:
        nn = f"{num:02d}"
        user = "INSTRUCTOR" if instructor else f"BPRO-{nn}"
        issues = MTO_ISSUES.get(num, [])
        attempts = 2 if num in (5, 40) else 1
        base = datetime(2025, 11, 3) if num % 3 else datetime(2026, 5, 4)
        start = base + timedelta(days=rng.randint(0, 30), hours=rng.randint(8, 14), minutes=rng.randint(0, 59))
        for attempt in range(attempts):
            c = Clock(start + timedelta(days=7 * attempt), rng)
            so = nxt("so")
            case = f"{user}/{so}"
            year = c.t.year
            attrs = {
                "student": user, "semester": semester(c.t), "sales_order": str(so),
                "material": f"BPW-MBIKE-{nn}", "customer": "25000" + nn, "purchasing_group": f"E{nn}",
                "mrp_controller": f"C{nn}", "order_quantity": rng.choice([5, 10]),
                "instructor_case": "yes" if instructor else "no",
            }
            first_attempt_abandoned = attempts == 2 and attempt == 0

            def ev(act: str, t: datetime, doc: str, dtype: str) -> None:
                rows.append({"case_id": case, "activity": act, "timestamp": _fmt(t), "user": user,
                             "document_number": doc, "document_type": dtype, **attrs})

            ev("Create Sales Order", c.t, str(so), "Sales order")
            if "long_gap_so_mrp" in issues:
                c.jump(days=3)
            for _ in range(4 if "mrp_repeated" in issues else 1):
                ev("Run MRP", c.step(), f"C{nn}", "MRP run")
            if first_attempt_abandoned:
                continue
            po = nxt("po")
            if "po_without_pr" not in issues:
                ev("Create Purchase Requisition", c.step(10, 60), f"{nxt('pr')}/10", "PR")
            ev("Create Purchase Order", c.step(), str(po), "PO")
            ev("Post Goods Receipt (Purchased Parts)", c.step(), f"{nxt('mat')}/{year}", "Material document")

            def production(label: str, ops: list[str], skip_op: str | None = None) -> None:
                order = nxt("pord")
                ev(f"Create Production Order ({label})", c.step(), str(order), "Production order")
                ev(f"Release Production Order ({label})", c.step(20, 90), str(order), "Production order")
                ev(f"Goods Issue for Production ({label})", c.step(), f"{nxt('mat')}/{year}", "Material document")
                for op in ops:
                    if op == skip_op:
                        continue
                    ev(f"Confirm Operation {op} ({label})", c.step(), f"{order}/{op}", "Confirmation")
                ev(f"Goods Receipt Production Order ({label})", c.step(), f"{nxt('mat')}/{year}", "Material document")

            if "wrong_order_motorbike_before_engine_gr" in issues:
                # motorbike order is created before the engine is received into stock
                eng = nxt("pord")
                ev("Create Production Order (Engine)", c.step(), str(eng), "Production order")
                ev("Release Production Order (Engine)", c.step(20, 90), str(eng), "Production order")
                ev("Goods Issue for Production (Engine)", c.step(), f"{nxt('mat')}/{year}", "Material document")
                ev("Confirm Operation 0010 (Engine)", c.step(), f"{eng}/0010", "Confirmation")
                ev("Confirm Operation 0020 (Engine)", c.step(), f"{eng}/0020", "Confirmation")
                mb = nxt("pord")
                ev("Create Production Order (Motorbike)", c.step(), str(mb), "Production order")
                ev("Goods Receipt Production Order (Engine)", c.step(), f"{nxt('mat')}/{year}", "Material document")
                ev("Release Production Order (Motorbike)", c.step(20, 90), str(mb), "Production order")
                ev("Goods Issue for Production (Motorbike)", c.step(), f"{nxt('mat')}/{year}", "Material document")
                for op in ("0010", "0020", "0030"):
                    ev(f"Confirm Operation {op} (Motorbike)", c.step(), f"{mb}/{op}", "Confirmation")
                ev("Goods Receipt Production Order (Motorbike)", c.step(), f"{nxt('mat')}/{year}", "Material document")
            else:
                production("Engine", ["0010", "0020"], "0020" if "operation_not_confirmed" in issues else None)
                production("Motorbike", ["0010", "0020", "0030"])

            dlv = nxt("dlv")
            ev("Create Delivery", c.step(), str(dlv), "Delivery")
            if "goods_issue_missing" in issues:
                continue
            ev("Post Goods Issue (Delivery)", c.step(), f"{nxt('mat')}/{year}", "Material document")
            if "goods_issue_reversed" in issues:
                ev("Reverse Goods Issue (Delivery)", c.step(), f"{nxt('mat')}/{year}", "Material document")
                ev("Post Goods Issue (Delivery)", c.step(), f"{nxt('mat')}/{year}", "Material document")
            if "billing_missing" in issues:
                continue
            ev("Create Billing Document", c.step(), str(nxt("bill")), "Billing document")
    return rows


def write_all(out_dir: Path | str) -> dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for key, cols, fn in (("p2p", COLUMNS_P2P, p2p_rows), ("mto", COLUMNS_MTO, mto_rows)):
        rows = fn(random.Random(42))
        path = out / f"sample_{key}_eventlog.csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        files[key] = path
        # the target model as BPMN, to try the upload on the Conformance page
        from ..model import graph_to_bpmn, sequence_graph
        from .targets import TARGETS, steps

        (out / f"sample_{key}_target.bpmn").write_text(graph_to_bpmn(sequence_graph(steps(key)), TARGETS[key]["name"]), encoding="utf-8")
    # Order-to-Cash and Make-to-Stock (samples/more.py)
    from . import more

    for key, (cols, rows) in more.logs().items():
        path = out / f"sample_{key}_eventlog.csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        files[key] = path
        (out / f"sample_{key}_target.bpmn").write_text(graph_to_bpmn(sequence_graph(steps(key)), TARGETS[key]["name"]), encoding="utf-8")
    expected = {
        "p2p": {f"LEARN-{k}": v for k, v in P2P_ISSUES.items()},
        "mto": {f"BPRO-{k:02d}": v for k, v in MTO_ISSUES.items()},
        "o2c": {f"LEARN-{k}": v for k, v in more.O2C_ISSUES.items()},
        "mts": {f"LEARN-{k}": v for k, v in more.MTS_ISSUES.items()},
    }
    (out / "expected_issues.json").write_text(json.dumps(expected, indent=2))
    # the raw SAP tables behind the logs, to try the SAP pipelines (M6)
    from . import raw

    files.update({f"{k}_raw": v for k, v in raw.write_all(out).items()})
    return files


if __name__ == "__main__":
    print(write_all(sys.argv[1] if len(sys.argv) > 1 else "samples"))
