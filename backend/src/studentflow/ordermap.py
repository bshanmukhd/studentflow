"""Documents of one sales order (an attempt) per course step, listed under the activities of its process map.

Documents come from the attempt's own lookup (course._evaluate): linked to the sales order by account assignment
(EBKN/EKKN, AFPO.KDAUF), else by the student's BOM materials, user and time ("matched by material").
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .panels import _iso, _num, _s, is_cancellation

TABLES = ("EBKN", "EKKN")  # account assignment: without it, documents are matched by material only
STEP_IDS = ["so", "mrp", "pr", "po", "gr_po", "prod", "confirm", "gi_prod", "gr_prod", "delivery", "pgi", "billing"]
SHOW = {"so": "VA03", "mrp": "MD04", "pr": "ME53N", "po": "ME23N", "gr_po": "MB03", "prod": "CO03", "confirm": "CO14",
        "gi_prod": "MB03", "gr_prod": "MB03", "delivery": "VL03N", "pgi": "MB03", "billing": "VF03"}


def _gr_state(moves: list[dict[str, Any]], ebeln: str, ebelp: str | None) -> str:
    """received | reversed | open: goods receipts (101) on this purchase order item that still stand."""
    rows = [r for r in moves if r["type"] == "101" and r["ref"]["kind"] == "po" and r["ref"]["number"] == ebeln
            and (not r["ref"]["item"] or not ebelp or r["ref"]["item"] == ebelp)]
    if any(r["state"] == "posted" for r in rows):
        return "received"
    return "reversed" if rows else "open"


def documents(a: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    d, so = a["_docs"], a["sales_order"]
    moves = [r for r in (a.get("movements") or {}).get("items", []) if r["state"] != "missing"]
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    out["so"].append({"kind": "so", "number": so, "material": a["material"], "ts": _iso(a["created"]), "user": a["user"]})
    for r in d["pr"].sort_values("ts").itertuples(index=False):
        doc = {"kind": "pr", "number": f"{r.BANFN}/{r.BNFPO}", "material": _s(r.MATNR), "qty": _num(r.MENGE), "unit": _s(r.MEINS),
               "date": _s(r.BADAT), "ts": _iso(r.ts), "user": _s(r.ERNAM), "by_mrp": r.BANFN in d["mrp"],
               "po": f"{r.EBELN}/{r.EBELP}" if _s(r.EBELN) else None,
               "match": "account" if (r.BANFN, r.BNFPO) in d["linked"]["pr"] else "material"}
        out["pr"].append(doc)
        if doc["by_mrp"]:
            out["mrp"].append(doc)
    for r in d["po"].sort_values("ts").itertuples(index=False):
        out["po"].append({"kind": "po", "number": f"{r.EBELN}/{r.EBELP}", "vendor": _s(r.LIFNR), "material": _s(r.MATNR),
                          "qty": _num(r.MENGE), "unit": _s(r.MEINS), "net": _num(r.NETWR), "ts": _iso(r.ts), "user": _s(r.ERNAM),
                          "gr": _gr_state(moves, r.EBELN, _s(r.EBELP)),
                          "match": "account" if (r.EBELN, r.EBELP) in d["linked"]["po"] else "material"})
    ops = {o["order"]: o for o in (a.get("operations") or {}).get("orders", [])}
    made = dict(zip(d["prod"].AUFNR, d["prod"].MATNR, strict=True))
    for r in d["prod"].sort_values("ts").itertuples(index=False):
        o = ops.get(r.AUFNR, {})
        out["prod"].append({"kind": "prod", "number": r.AUFNR, "material": _s(r.MATNR), "qty": _num(r.PSMNG), "delivered": _num(r.WEMNG),
                            "unit": _s(r.MEINS), "ts": _iso(r.ts), "user": _s(r.ERNAM), "status": o.get("status") or ["CRTD"],
                            "ops_done": o.get("done"), "ops_total": o.get("total"),
                            "match": "account" if _s(r.KDAUF) == so else "material"})
    conf = d["conf"]
    cancels = is_cancellation(conf.STZHL)
    for (r, c) in sorted(zip(conf.itertuples(index=False), cancels, strict=True), key=lambda x: (str(x[0].ts), x[0].RMZHL)):
        out["confirm"].append({"kind": "confirm", "number": r.AUFNR, "item": _s(r.VORNR), "counter": _s(r.RMZHL),
                               "material": _s(made.get(r.AUFNR)), "qty": _num(r.LMNGA), "unit": _s(r.MEINH), "ts": _iso(r.ts),
                               "user": _s(r.ERNAM), "final": (_s(r.AUERU) or "") == "X",
                               "state": "cancellation" if c else "cancelled" if (_s(r.STOKZ) or "") == "X" else "posted"})
    for r in moves:
        if r["step"] in STEP_IDS:
            out[r["step"]].append({"kind": "movement", "number": r["document"], "id": r["id"], "type": r["type"], "label": r["label"],
                                   "material": r["material"], "qty": r["qty"], "unit": r["unit"], "ts": r["ts"], "user": r["user"],
                                   "state": r["state"], "ref": r["ref"]})
    for r in d["dlv"].sort_values("ts").itertuples(index=False):
        out["delivery"].append({"kind": "delivery", "number": r.VBELN, "material": a["material"], "ts": _iso(r.ts), "user": _s(r.ERNAM)})
    for r in d["bill"].sort_values("ts").itertuples(index=False):
        out["billing"].append({"kind": "billing", "number": r.VBELN, "type": _s(r.FKART), "material": a["material"], "ts": _iso(r.ts),
                               "user": _s(r.ERNAM), "state": "cancellation" if _s(r.FKART) == "S1" else "posted"})
    return dict(out)


def build(a: dict[str, Any]) -> dict[str, Any]:
    docs = documents(a)
    return {"docs": docs, "tcode": SHOW}
