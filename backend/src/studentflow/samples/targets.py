"""Target models for the synthetic samples (the case-study process as the course expects it)."""

from __future__ import annotations

from typing import Any

P2P_STEPS = [
    "Create Purchase Requisition", "Create RFQ", "Maintain Quotation", "Reject Quotation", "Create Purchase Order",
    "Post Goods Receipt", "Enter Invoice", "Clear Invoice (Payment)",
]
# three vendors are asked for quotations, two are rejected; a partial delivery means two receipts
P2P_LIMITS = {"Create RFQ": 3, "Maintain Quotation": 3, "Reject Quotation": 2, "Post Goods Receipt": 2}


def _production(label: str, ops: list[str]) -> list[str]:
    return [f"Create Production Order ({label})", f"Release Production Order ({label})", f"Goods Issue for Production ({label})"] + [
        f"Confirm Operation {op} ({label})" for op in ops
    ] + [f"Goods Receipt Production Order ({label})"]


MTO_STEPS = (
    ["Create Sales Order", "Run MRP", "Create Purchase Requisition", "Create Purchase Order", "Post Goods Receipt (Purchased Parts)"]
    + _production("Engine", ["0010", "0020"])
    + _production("Motorbike", ["0010", "0020", "0030"])
    + ["Create Delivery", "Post Goods Issue (Delivery)", "Create Billing Document"]
)
MTO_LIMITS: dict[str, int | None] = {}

O2C_STEPS = ["Create Quotation", "Create Sales Order", "Create Delivery", "Post Goods Issue", "Create Billing Document", "Post Incoming Payment"]
MTS_STEPS = [
    "Create Production Order", "Release Production Order", "Goods Issue for Production",
    "Confirm Operation 0010", "Confirm Operation 0020", "Confirm Operation 0030", "Goods Receipt Production Order", "Complete Technically",
]

TARGETS: dict[str, dict[str, Any]] = {
    "p2p": {"name": "P2P case study (target)", "steps": P2P_STEPS, "limits": P2P_LIMITS},
    "mto": {"name": "MTO case study (target)", "steps": MTO_STEPS, "limits": MTO_LIMITS},
    "o2c": {"name": "O2C case study (target)", "steps": O2C_STEPS, "limits": {"Create Delivery": 2, "Post Goods Issue": 2}},
    "mts": {"name": "Make-to-stock production (target)", "steps": MTS_STEPS, "limits": {"Goods Receipt Production Order": 2}},
}


def steps(key: str) -> list[dict[str, Any]]:
    return [{"activity": a, "optional": False} for a in TARGETS[key]["steps"]]
