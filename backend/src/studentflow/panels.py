"""Goods movements and production operations of one attempt: what SAP holds against what the BOM asks for.

- a movement belongs to the attempt that owns the document it refers to (purchase order, production order, delivery,
  sales order); without such a document, to the attempt in whose time the student posted one of its materials
- expected movements: goods receipt per purchase order item, goods issue per BOM component and goods receipt per
  production order, goods issue for the delivery. Parts without a purchase or production order yet count as well
- a confirmation that was cancelled has STOKZ = X; the cancellation is a row of its own whose STZHL names it
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import pandas as pd

TABLES = ("MATDOC", "AFKO", "AFVC", "CRHD", "AFRU", "JEST")  # what the two panels read
LABELS = {
    "101": ("Goods receipt", "Wareneingang"), "102": ("Goods receipt reversed", "Wareneingang storniert"),
    "201": ("Goods issue to cost center", "Warenausgang an Kostenstelle"),
    "261": ("Goods issue to production order", "Warenausgang an Fertigungsauftrag"),
    "262": ("Goods issue to production order reversed", "Warenausgang an Fertigungsauftrag storniert"),
    "311": ("Transfer between storage locations", "Umlagerung zwischen Lagerorten"),
    "343": ("Release blocked stock", "Sperrbestand freigeben"), "344": ("Block stock", "Bestand sperren"),
    "501": ("Goods receipt without PO", "Wareneingang ohne Bestellung"),
    "502": ("Goods receipt without PO reversed", "Wareneingang ohne Bestellung storniert"),
    "551": ("Scrapping", "Verschrottung"), "561": ("Initial stock", "Anfangsbestand"),
    "562": ("Initial stock reversed", "Anfangsbestand storniert"),
    "601": ("Goods issue for delivery", "Warenausgang zur Lieferung"),
    "602": ("Goods issue for delivery reversed", "Warenausgang zur Lieferung storniert"),
}
GR = {"po": ("Goods receipt for PO", "Wareneingang zur Bestellung"),
      "order": ("Goods receipt from production order", "Wareneingang aus Fertigungsauftrag")}
REVERSALS = {"102", "202", "262", "502", "552", "562", "602"}
REFS = (("po", "EBELN", "EBELP"), ("order", "AUFNR", None), ("delivery", "VBELN_IM", None), ("so", "KDAUF", "KDPOS"))
KINDS = [k for k, _, _ in REFS] + ["none"]
ORDER_STATUS = {"I0002": "REL", "I0010": "PCNF", "I0009": "CNF", "I0012": "DLV", "I0045": "TECO"}


def _s(v: Any) -> str | None:
    return None if v is None or pd.isna(v) or not str(v).strip() else str(v).strip()


def _num(v: Any) -> float | None:
    try:
        return float(str(v).replace(",", "")) if _s(v) else None
    except ValueError:
        return None


def _iso(ts: Any) -> str | None:
    return None if ts is None or pd.isna(ts) else pd.Timestamp(ts).isoformat(timespec="seconds")


def _flag(v: Any) -> bool:
    return (_s(v) or "").upper() == "X"


def _label(bwart: str, kind: str) -> dict[str, str]:
    en, de = GR.get(kind) if bwart == "101" and kind in GR else LABELS.get(bwart, ("Goods movement", "Warenbewegung"))
    return {"en": en, "de": de}


def _step(bwart: str, kind: str) -> str | None:
    """The checklist step a movement belongs to."""
    return {("101", "po"): "gr_po", ("102", "po"): "gr_po", ("101", "order"): "gr_prod", ("102", "order"): "gr_prod",
            ("261", "order"): "gi_prod", ("262", "order"): "gi_prod", ("601", "delivery"): "pgi", ("602", "delivery"): "pgi"}.get((bwart, kind))


# --------------------------------------------------------------------------- goods movements


def docs_of(a: dict[str, Any]) -> set[tuple[str, str]]:
    """The documents of an attempt as (reference kind, number)."""
    d = a["_docs"]
    return ({("po", x) for x in d["po"].EBELN} | {("order", x) for x in d["prod"].AUFNR} | {("delivery", x) for x in d["dlv"].VBELN}
            | {("so", a["sales_order"])})


def assign(a: dict[str, Any], md: pd.DataFrame, others: set[tuple[str, str]]) -> pd.DataFrame:
    """The material document lines of this attempt. `others`: documents of all other attempts, also
    of other students (someone may post a receipt for a classmate's order)."""
    own = docs_of(a)

    def linked(docs: set[tuple[str, str]]) -> pd.Series:
        hit = pd.Series(False, index=md.index)
        for kind, col, _ in REFS:
            hit |= md[col].isin({n for k, n in docs if k == kind})
        return hit

    posted = (md.USNAM == a["user"]) & md.MATNR.isin({n["material"] for n in a["tree"]}) & ~linked(others - own)
    if a["number"] > 1 and pd.notna(a["created"]):  # what came before the first sales order (initial stock) is the first attempt's
        posted &= md.ts >= a["created"] - pd.Timedelta(minutes=1)
    if a["until"] is not None and pd.notna(a["until"]):
        posted &= md.ts < a["until"]
    return md[linked(own) | posted]


def _rows(md: pd.DataFrame) -> list[dict[str, Any]]:
    out = []
    for r in md.sort_values(["ts", "MBLNR", "ZEILE"]).itertuples(index=False):
        kind, col, item = next(((k, c, i) for k, c, i in REFS if _s(getattr(r, c))), ("none", None, None))
        bwart = _s(r.BWART) or "?"
        out.append({"id": f"{r.MBLNR}/{r.MJAHR}/{r.ZEILE}", "type": bwart, "label": _label(bwart, kind), "material": _s(r.MATNR),
                    "qty": _num(r.MENGE), "unit": _s(r.MEINS), "plant": _s(r.WERKS), "sloc": _s(r.LGORT), "direction": _s(r.SHKZG),
                    "posted": _iso(r.posted), "ts": _iso(r.ts), "document": f"{r.MBLNR}/{r.MJAHR}", "user": _s(r.USNAM),
                    "ref": {"kind": kind, "number": _s(getattr(r, col)) if col else None, "item": _s(getattr(r, item)) if item else None},
                    "step": _step(bwart, kind), "state": "initial" if bwart == "561" else "posted", "pair": None, "duplicate": False,
                    "reversal": bool(_s(r.SMBLN)) or bwart in REVERSALS or _flag(r.REVERSAL_MOVEMENT) and bwart != "344",
                    "_of": (_s(r.SMBLN), _s(r.SJAHR), _s(r.SMBLP))})
    return out


def pair_reversals(rows: list[dict[str, Any]]) -> None:
    """Mark reversals and the movement each one reverses: named by SMBLN, else the latest open movement of the type
    before (102 -> 101) with the same material and reference. Reversing part of the quantity leaves it open."""
    by_id = {r["id"]: r for r in rows}
    left = {r["id"]: r["qty"] for r in rows}
    for i, r in enumerate(rows):
        if not r["reversal"]:
            continue
        r["state"] = "reversal"
        orig = by_id.get("/".join(x or "" for x in r["_of"]))
        if not orig and r["type"].isdigit():
            base = f"{int(r['type']) - 1:03d}"
            cand = [o for o in rows[:i] if o["type"] == base and o["state"] not in ("reversed", "reversal") and o["material"] == r["material"] and o["ref"] == r["ref"]]
            orig = next((o for o in reversed(cand) if o["qty"] == r["qty"]), cand[-1] if cand else None)
        if not orig:
            continue
        r["pair"], orig["pair"] = orig["id"], r["id"]
        if left[orig["id"]] is not None and r["qty"] is not None:
            left[orig["id"]] -= r["qty"]
        else:
            left[orig["id"]] = 0
        if left[orig["id"]] <= 0:
            orig["state"] = "reversed"


def mark_duplicates(rows: list[dict[str, Any]]) -> None:
    """The same material, type and reference posted again in another document (reversed postings do not count)."""
    seen: dict[tuple, set[str]] = defaultdict(set)
    for r in rows:
        if r["state"] == "posted" and r["ref"]["number"]:
            key = (r["type"], r["material"], *r["ref"].values())
            r["duplicate"] = bool(seen[key] - {r["document"]})
            seen[key].add(r["document"])


def expected(a: dict[str, Any]) -> list[dict[str, Any]]:
    d = a["_docs"]
    role = {n["material"]: n for n in a["tree"]}
    out: list[dict[str, Any]] = []

    def need(bwart: str, kind: str, number: str | None, material: str | None, item: str | None = None) -> None:
        out.append({"type": bwart, "label": _label(bwart, kind), "material": material, "step": _step(bwart, kind),
                    "ref": {"kind": kind, "number": number, "item": item}, "tcode": "VL02N" if bwart == "601" else "MIGO"})

    for r in d["po"].itertuples(index=False):
        need("101", "po", r.EBELN, _s(r.MATNR), _s(r.EBELP))
    made = list(d["prod"].sort_values("ts")[["AUFNR", "MATNR"]].itertuples(index=False, name=None))
    if a["bom_known"]:
        for m in [m for m, n in role.items() if n["role"] == "purchased" and m not in set(d["po"].MATNR)]:
            need("101", "po", None, m)
        made += [(None, m) for m, n in role.items() if n["role"] != "purchased" and m not in set(d["prod"].MATNR)]
    for aufnr, m in made:
        for c in (role.get(_s(m)) or {}).get("components") or [None]:
            need("261", "order", aufnr, c)
        need("101", "order", aufnr, _s(m))
    for v in list(d["dlv"].VBELN) or [None]:
        need("601", "delivery", v, a["material"])
    return out


def _meets(r: dict[str, Any], e: dict[str, Any]) -> bool:
    x, y = r["ref"], e["ref"]
    return (r["state"] == "posted" and r["type"] == e["type"] and y["number"] is not None and (x["kind"], x["number"]) == (y["kind"], y["number"])
            and (not x["item"] or not y["item"] or x["item"] == y["item"])
            and (e["type"] != "261" or not e["material"] or r["material"] == e["material"]))


def movements(a: dict[str, Any], md: pd.DataFrame, others: set[tuple[str, str]]) -> dict[str, Any]:
    rows = _rows(assign(a, md, others))
    pair_reversals(rows)
    mark_duplicates(rows)
    exp = expected(a)
    missing = [{**e, "state": "missing"} for e in exp if not any(_meets(r, e) for r in rows)]
    for r in rows:
        del r["_of"], r["reversal"]
    items = rows + missing
    # by document: purchase orders, production orders, deliveries; what has no document yet comes last in its kind
    items.sort(key=lambda r: (KINDS.index(r["ref"]["kind"]), r["ref"]["number"] is None, r["ref"]["number"] or "", r.get("ts") or "~"))
    return {"items": items, "done": len(exp) - len(missing), "total": len(exp)}


# --------------------------------------------------------------------------- production operations


def prepare(T: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Lookups for `operations`, once per analysis."""
    afvc = T["AFVC"][T["AFVC"].LOEKZ.isna()].sort_values(["AUFPL", "VORNR", "APLZL"])
    jest = T["JEST"][T["JEST"].INACT.isna()]
    return {"routing": dict(T["AFKO"][["AUFNR", "AUFPL"]].dropna().itertuples(index=False, name=None)),
            "ops": {k: list(g.itertuples(index=False)) for k, g in afvc.groupby("AUFPL")},
            "centers": dict(T["CRHD"][["OBJID", "ARBPL"]].dropna().itertuples(index=False, name=None)),
            "status": {k: set(g) for k, g in jest.groupby("OBJNR")["STAT"]}}


def is_cancellation(stzhl: pd.Series) -> pd.Series:
    """Rows that cancel another confirmation (STZHL = its counter). They carry the original's flags, so AUERU = X on
    such a row does not mean that anything is confirmed."""
    return stzhl.fillna("").str.strip("0") != ""


def operation_state(conf: pd.DataFrame) -> tuple[str, list[dict[str, Any]]]:
    """confirmed | partial | reversed | open, and the operation's confirmation rows."""
    cancels = is_cancellation(conf.STZHL)
    gone = set(conf.STZHL[cancels])
    rows = []
    for r, c in sorted(zip(conf.itertuples(index=False), cancels, strict=True), key=lambda x: _s(x[0].RMZHL) or ""):
        rows.append({"counter": r.RMZHL, "final": _flag(r.AUERU), "cancels": r.STZHL if c else None,
                     "cancelled": not c and (_flag(r.STOKZ) or r.RMZHL in gone), "yield": _num(r.LMNGA), "scrap": _num(r.XMNGA),
                     "unit": _s(r.MEINH), "ts": _iso(r.ts), "user": _s(r.ERNAM)})
    good = [r for r in rows if not r["cancelled"] and not r["cancels"]]
    if any(r["final"] for r in good):
        return "confirmed", rows
    return ("partial" if good else "reversed" if rows else "open"), rows


def operations(a: dict[str, Any], P: dict[str, Any], received: set[str], have: set[str]) -> dict[str, Any]:
    """`received`: orders with a goods receipt that still stands; `have`: the tables that were loaded."""
    d = a["_docs"]
    conf = d["conf"]
    out, done, total = [], 0, 0
    for o in d["prod"].sort_values("ts").itertuples(index=False):
        mine = conf[conf.AUFNR == o.AUFNR]
        after = "receipt" if o.AUFNR in received else "delivery" if len(d["dlv"]) else None
        ops = []
        for op in P["ops"].get(P["routing"].get(o.AUFNR), []):
            rows = mine[mine.RUECK == op.RUECK] if _s(op.RUECK) else mine[mine.VORNR == op.VORNR]
            state, hist = operation_state(rows) if "AFRU" in have else ("unknown", [])
            good = [h for h in hist if not h["cancelled"] and not h["cancels"]]
            last = (good or hist or [{}])[-1]
            ops.append({"id": f"{o.AUFNR}/{op.VORNR}", "key": f"{op.AUFPL}/{op.APLZL}", "vornr": op.VORNR, "text": _s(op.LTXA1),
                        "center": _s(P["centers"].get(op.ARBID)), "control": _s(op.STEUS), "state": state,
                        "yield": sum(h["yield"] or 0 for h in good), "scrap": sum(h["scrap"] or 0 for h in good), "unit": last.get("unit"),
                        "ts": last.get("ts"), "user": last.get("user"), "history": hist if len(hist) > 1 or state == "reversed" else [],
                        "late": after if state in ("open", "partial", "reversed") else None})
        n = sum(x["state"] == "confirmed" for x in ops)
        done, total = done + n, total + len(ops)
        st = P["status"].get(o.OBJNR, set()) if _s(o.OBJNR) else set()
        out.append({"order": o.AUFNR, "material": _s(o.MATNR), "qty": _num(o.PSMNG), "unit": _s(o.MEINS),
                    "status": [v for k, v in ORDER_STATUS.items() if k in st], "done": n, "total": len(ops), "ops": ops})
    readable = {"AFKO", "AFVC", "AFRU"} <= have  # else the counts would be wrong, not zero
    return {"orders": out, "done": done if readable else None, "total": total if readable else None}


# --------------------------------------------------------------------------- both, for all attempts


def add(by_user_run: dict[Any, list[dict[str, Any]]], T: dict[str, pd.DataFrame], md: pd.DataFrame, have: set[str]) -> None:
    """Add `movements` and `operations` to every attempt, and its movements to the timeline."""
    P = prepare(T)
    every = set().union(*(docs_of(a) for lst in by_user_run.values() for a in lst))
    for lst in by_user_run.values():
        docs = [docs_of(a) for a in lst]
        own = md.USNAM == lst[0]["user"]
        for kind, col, _ in REFS:
            own |= md[col].isin({n for dd in docs for k, n in dd if k == kind})
        mine = md[own]
        for a in lst:
            mv = movements(a, mine, every) if "MATDOC" in have else None
            received = {r["ref"]["number"] for r in (mv or {}).get("items", []) if r["type"] == "101" and r["ref"]["kind"] == "order" and r["state"] == "posted"}
            a["movements"] = mv
            a["operations"] = operations(a, P, received, have)
            for r in (mv or {}).get("items", []):
                if r["state"] != "missing":
                    a["timeline"].append({"ts": r["ts"], "kind": "goods_movement", "document": f"{r['document']} ({r['type']})", "material": r["material"], "ref": r["id"]})
            a["timeline"].sort(key=lambda e: e["ts"] or "")
