"""Expected steps for products the target model does not describe (a student's own project, another course's tutorial).

The model describes one product, e.g. the motorbike with its engine. Every other product follows the same process with
its own in-house parts, taken from its BOM when the dataset is built (meta["products"], see course.product_parts):
the steps before production and after it stay, and the production steps are repeated per part. Parts are made in any
order, but a part needs its components first. Such a plan is a list of steps, each with the steps it comes `after`.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from .db import cs, cursor, ev

PART_STEP = re.compile(
    r"(Create Production Order|Release Production Order|Confirm Operation|Goods Issue for Production|Goods Receipt Production Order)(?: (\S+))? \((.+)\)")
CONFIRM = "Confirm Operation"


def part_label(material: str) -> str:
    """The part's name in activity names; must match the CASE expression in config/pipelines/mto.yaml."""
    if "-ENGINE-" in material:
        return "Engine"
    if "-MBIKE-" in material:
        return "Motorbike"
    return re.sub(r"-[A-Z0-9][A-Z0-9]$", "", material)


def plan(steps: list[dict[str, Any]], parts: list[dict[str, Any]], ops: dict[str, list[str]]) -> list[dict[str, Any]]:
    """steps: the model's [{label, limit, optional}]; parts: [{part, needs}], components first; ops: operations per part."""
    hits = [i for i, s in enumerate(steps) if PART_STEP.fullmatch(s["label"])]
    verbs = list(dict.fromkeys(PART_STEP.fullmatch(steps[i]["label"])[1] for i in hits))
    out: list[dict[str, Any]] = []

    def add(label: str, after: list[str], limit: int | None = 1, optional: bool = False) -> str:
        out.append({"label": label, "activity": label, "limit": limit, "optional": optional, "after": after})
        return label

    prev: list[str] = []
    for s in steps[:hits[0]]:  # how many requisitions, orders and receipts are right depends on the BOM: no limit
        prev = [add(s["label"], prev, None if prev else s["limit"], s["optional"])]
    first, bought = [s["label"] for s in out[:1]], prev
    last: dict[str, str] = {}
    for p in parts:
        name = p["part"]
        start = add(f"{verbs[0]} ({name})", first)
        ready = [start] + [last[n] for n in p["needs"] if n in last]
        middle = []
        for v in verbs[1:-1]:
            if v == CONFIRM:
                op_prev = ready
                for op in ops.get(name) or ["0010"]:
                    op_prev = [add(f"{v} {op} ({name})", op_prev)]
                    middle += op_prev
            else:
                middle.append(add(f"{v} ({name})", ready))
        last[name] = add(f"{verbs[-1]} ({name})", middle or ready) if len(verbs) > 1 else start
    prev = bought + [last[parts[-1]["part"]]]
    for s in steps[hits[-1] + 1:]:
        prev = [add(s["label"], prev, s["limit"], s["optional"])]
    return out


def plans(ds: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """product -> its own plan, for every product in the dataset that the steps do not describe."""
    known = (ds.get("meta") or {}).get("products")
    described = {m[3] for s in steps if (m := PART_STEP.fullmatch(s["label"]))}
    if known is None or not described:
        return {}
    with cursor() as cur:
        rows = cur.execute(
            f"""SELECT c.product, e.activity, min(e.ts) FROM {cs(ds['id'])} c JOIN {ev(ds['id'])} e USING (case_id)
                WHERE c.product IS NOT NULL GROUP BY 1, 2 ORDER BY 3""").fetchall()
    seen: dict[str, list[str]] = defaultdict(list)
    ops: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for product, activity, _ in rows:
        made = seen[product]
        m = PART_STEP.fullmatch(activity)
        if m and m[3] not in made:
            made.append(m[3])
        if m and m[1] == CONFIRM and m[2]:
            ops[product][m[3]].add(m[2])
    out = {}
    for product, made in seen.items():
        root = part_label(product + "-00")
        if root in described:
            continue
        # shortcut: without a BOM the parts are those the students produced; load MAST/STPO to find skipped ones.
        # Operations always come from the confirmations, so one that nobody confirmed is not missed: load routings for that.
        parts = known.get(product) or [{"part": p, "needs": []} for p in [*(x for x in made if x != root), root]]
        out[product] = plan(steps, parts, {p: sorted(v) for p, v in ops[product].items()})
    return out


def align(seq: list[str], steps: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """The case against a plan, as (log, model) moves like a pm4py alignment, so conformance.classify reads both."""
    occ: dict[str, list[int]] = defaultdict(list)
    for k, a in enumerate(seq):
        occ[a].append(k)
    later: dict[str, set[str]] = defaultdict(set)  # every step that follows, directly or not
    for s in reversed(steps):
        for p in s["after"]:
            later[p] |= {s["label"]} | later[s["label"]]
    sync: set[int] = set()
    insert: dict[int, list[str]] = defaultdict(list)
    for s in steps:
        lab = s["label"]
        start = max((occ[p][0] for p in s["after"] if p in occ), default=-1)
        k = next((k for k in occ.get(lab, ()) if k > start), None)
        if k is not None:
            sync.add(k)
        elif lab in occ:  # only done too early
            insert[start + 1].append(lab)
        elif not s["optional"]:
            insert[min((occ[x][0] for x in later[lab] if x in occ), default=len(seq))].append(lab)
    moves: list[tuple[str, str]] = []
    for k in range(len(seq) + 1):
        moves += [(">>", lab) for lab in insert.get(k, ())]
        if k < len(seq):
            moves.append((seq[k], seq[k] if k in sync else ">>"))
    return moves


def column(label: str) -> str:
    """Cohort column shared by students with different products: the step without its part."""
    m = PART_STEP.fullmatch(label)
    return m[1] if m else label


def most_common(variants: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Students sharing a product (a tutorial) are judged by the BOM most of them have."""
    key = Counter(tuple((p["part"], tuple(p["needs"])) for p in v) for v in variants).most_common(1)[0][0]
    return [{"part": p, "needs": list(n)} for p, n in key]
