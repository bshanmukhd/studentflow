"""Conformance of cases against the dataset's target model.

Each distinct variant is aligned once with pm4py (A* alignments on the Petri net of the BPMN model);
the result fans out to every case of that variant. Alignment moves are then classified:

    missing      a model step the case never did
    wrong_order  the step was done, but not where the model expects it (log move + model move of the same step)
    extra        a step done more often than allowed ("repeated"), or one the model does not contain ("not_in_model")
    reversal     a reversal / cancellation activity (pattern in the dataset settings)

Allowed repetitions are per step ("allowed times"): steps on a loop default to unlimited, others to 1.
Products the model does not describe (student projects) are checked against their own plan instead, see products.py.
Results are stored per dataset in conf_<id> (one row per case) and dev_<id> (one row per deviation).
"""

from __future__ import annotations

import json
import re
from typing import Any

import pandas as pd

from . import model as M
from . import products as P
from .db import cs, cursor, ev, quote

CLASSES = ("missing", "wrong_order", "extra", "reversal")
DEFAULT_REVERSAL = r"revers|cancel|storno|stornier"


def cf(ds_id: str) -> str:
    return quote(f"conf_{ds_id}")


def dv(ds_id: str) -> str:
    return quote(f"dev_{ds_id}")


def init_schema(cur) -> None:
    cur.execute(
        """CREATE TABLE IF NOT EXISTS models (
            dataset_id VARCHAR PRIMARY KEY,
            name VARCHAR,
            kind VARCHAR,        -- 'bpmn' | 'sequence'
            bpmn VARCHAR,
            steps JSON,          -- sequence models: [{activity, optional}]
            limits JSON,         -- {step label: allowed times | null = unlimited}
            ignore JSON,         -- log activities left out of the check
            filename VARCHAR,
            created_at TIMESTAMP DEFAULT current_timestamp
        )"""
    )


# --------------------------------------------------------------------------- model storage

def get_model(ds_id: str) -> dict[str, Any] | None:
    with cursor() as cur:
        r = cur.execute("SELECT name, kind, bpmn, steps, limits, ignore, filename, created_at FROM models WHERE dataset_id = ?", [ds_id]).fetchone()
    if not r:
        return None
    return {
        "name": r[0], "kind": r[1], "bpmn": r[2], "steps": json.loads(r[3]) if r[3] else None,
        "limits": json.loads(r[4]) if r[4] else {}, "ignore": json.loads(r[5]) if r[5] else [],
        "filename": r[6], "created_at": r[7].isoformat() if r[7] else None,
    }


def has_results(ds_id: str) -> bool:
    with cursor() as cur:
        return bool(cur.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name = ?", [f"conf_{ds_id}"]).fetchone()[0])


def save_model(ds: dict[str, Any], *, name: str, kind: str, bpmn: str, steps: list | None = None,
               limits: dict | None = None, ignore: list | None = None, filename: str | None = None) -> dict[str, Any]:
    g = M.parse_bpmn(bpmn)
    M.petri(bpmn)  # raises ModelError if pm4py cannot execute it
    labels = {t["label"] for t in M.tasks(g, bpmn)}
    limits = {k: v for k, v in (limits or {}).items() if k in labels}
    with cursor() as cur:
        cur.execute("DELETE FROM models WHERE dataset_id = ?", [ds["id"]])
        cur.execute(
            "INSERT INTO models (dataset_id, name, kind, bpmn, steps, limits, ignore, filename) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [ds["id"], name or g["name"] or "Target model", kind, bpmn, json.dumps(steps) if steps is not None else None,
             json.dumps(limits), json.dumps(ignore or []), filename],
        )
    compute(ds)
    return view(ds)


def save_sequence(ds: dict[str, Any], name: str, steps: list[dict[str, Any]], limits: dict | None = None, ignore: list | None = None) -> dict[str, Any]:
    steps = [{"activity": str(s.get("activity", "")).strip(), "optional": bool(s.get("optional"))} for s in steps]
    g = M.sequence_graph(steps)
    xml = M.graph_to_bpmn(g, name or "Target model")
    return save_model(ds, name=name, kind="sequence", bpmn=xml, steps=steps, limits=limits, ignore=ignore)


def update_model(ds: dict[str, Any], *, name: str | None = None, limits: dict | None = None, ignore: list | None = None) -> dict[str, Any]:
    m = get_model(ds["id"])
    if not m:
        raise M.ModelError("This dataset has no target model yet.")
    return save_model(ds, name=name or m["name"], kind=m["kind"], bpmn=m["bpmn"], steps=m["steps"],
                      limits=m["limits"] if limits is None else limits, ignore=m["ignore"] if ignore is None else ignore,
                      filename=m["filename"])


def delete_model(ds_id: str) -> None:
    with cursor() as cur:
        cur.execute("DELETE FROM models WHERE dataset_id = ?", [ds_id])
        cur.execute(f"DROP TABLE IF EXISTS {cf(ds_id)}")
        cur.execute(f"DROP TABLE IF EXISTS {dv(ds_id)}")


def effective_limits(task_list: list[dict[str, Any]], limits: dict[str, Any]) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for t in task_list:
        if t["label"] in limits:
            v = limits[t["label"]]
            out[t["label"]] = None if v in (None, "", 0) else max(1, int(v))
        else:
            out[t["label"]] = None if t["loop"] else 1
    return out


def view(ds: dict[str, Any], product: str | None = None) -> dict[str, Any] | None:
    """Everything the model page needs: graph, steps with limits, name matching against the log.
    With a product the model does not describe: that product's own steps (`product` is then set in the result)."""
    m = get_model(ds["id"])
    if not m:
        return None
    g = M.parse_bpmn(m["bpmn"])
    tl = M.tasks(g, m["bpmn"])
    lim = effective_limits(tl, m["limits"])
    with cursor() as cur:
        acts = cur.execute(f"SELECT activity, count(*) FROM {ev(ds['id'])} GROUP BY 1 ORDER BY 2 DESC").fetchall()
    by_norm = {M.norm(a): a for a, _ in acts}
    model_norm = {M.norm(t["label"]) for t in tl}
    for t in tl:
        t["log_activity"] = by_norm.get(M.norm(t["label"]))
        t["limit"] = lim[t["label"]]
        t["limit_default"] = t["label"] not in m["limits"]
    plans = P.plans(ds, tl)
    own = plans.get(product or "")
    if own:
        g = M.sequence_graph(own)
        tl = [{**s, "loop": False, "log_activity": by_norm.get(M.norm(s["label"])), "limit_default": True} for s in own]
    planned = {M.norm(s["label"]) for p in plans.values() for s in p}
    return {
        "product": product if own else None, "own_products": sorted(plans),
        "name": m["name"], "kind": m["kind"], "filename": m["filename"], "created_at": m["created_at"],
        "steps": m["steps"], "graph": g, "tasks": tl, "ignore": m["ignore"],
        "unmatched_log": [{"activity": a, "events": int(n)} for a, n in acts if M.norm(a) not in model_norm | planned],
        "reversal_pattern": ds["settings"].get("reversal_pattern") or DEFAULT_REVERSAL,
    }


# --------------------------------------------------------------------------- alignment + classification

def classify(seq: list[str], idx: list[int], alignment: list[tuple[Any, Any]], limits: dict[str, int | None],
             model_labels: set[str], reversal: re.Pattern[str], loop: set[str] | frozenset[str] = frozenset(),
             prev_step: dict[str, str | None] | None = None) -> tuple[list[dict[str, Any]], int]:
    """Alignment moves -> deviations. seq: log activities as the model names them; idx: their event_idx."""
    prev_step = prev_step or {}
    log_moves: list[dict[str, Any]] = []
    model_moves: list[dict[str, Any]] = []
    i = 0
    prev_log: str | None = None
    prev_model: str | None = None
    for lg, md in alignment:
        if lg != ">>" and md == ">>":
            log_moves.append({"activity": seq[i], "event_idx": idx[i], "after": prev_log, "expected_after": prev_model, "pos": i})
            prev_log = seq[i]
            i += 1
        elif lg == ">>" and md not in (None, ">>"):
            model_moves.append({"activity": md, "event_idx": None, "after": prev_log, "expected_after": prev_model, "pos": i})
            prev_model = md
        elif lg != ">>":  # synchronous
            prev_log, prev_model = seq[i], md
            i += 1

    devs: list[dict[str, Any]] = []
    cost = 0
    # wrong order: the same step is both missing from its place and present elsewhere
    used_l, used_m = set(), set()
    for mi, mm in enumerate(model_moves):
        for li, lm in enumerate(log_moves):
            if li not in used_l and lm["activity"] == mm["activity"]:
                used_l.add(li)
                used_m.add(mi)
                devs.append({"class": "wrong_order", "activity": lm["activity"], "event_idx": lm["event_idx"], "after": lm["after"],
                             "expected_after": mm["expected_after"], "detail": None, "n": None, "lim": None, "pos": lm["pos"]})
                cost += 2
                break
    counts: dict[str, int] = {}
    for a in seq:
        counts[a] = counts.get(a, 0) + 1
    rest = [lm for li, lm in enumerate(log_moves) if li not in used_l]
    # redoing a step right after reversing it is the correct fix: the reversal is reported, the redo is not
    redo = {k for k in range(1, len(seq)) if seq[k] in model_labels and seq[k - 1] not in model_labels and reversal.search(seq[k - 1])}
    flagged = {d["pos"] for d in devs} | redo
    # a loop step can repeat, so an unaligned occurrence is out of place (e.g. invoice before the first receipt)
    for lm in rest:
        if lm["activity"] in model_labels and lm["activity"] in loop and lm["pos"] not in redo:
            devs.append({"class": "wrong_order", "activity": lm["activity"], "event_idx": lm["event_idx"], "after": lm["after"],
                         "expected_after": prev_step.get(lm["activity"]), "detail": "out_of_place", "n": None, "lim": None, "pos": lm["pos"]})
            flagged.add(lm["pos"])
            cost += 1
    # repeated: occurrences beyond the allowed number (the latest ones), wherever they are
    for act in sorted(model_labels):
        lim = limits.get(act, 1)
        n_act = sum(1 for k, a in enumerate(seq) if a == act and k not in redo)
        if lim is None or n_act <= lim:
            continue
        occ = [k for k, a in enumerate(seq) if a == act and k not in flagged]
        excess = min(n_act - lim, len(occ))
        for k in occ[len(occ) - excess:]:
            devs.append({"class": "extra", "activity": act, "event_idx": idx[k], "after": seq[k - 1] if k else None,
                         "expected_after": None, "detail": "repeated", "n": n_act, "lim": lim, "pos": k})
            cost += 1
    for lm in rest:
        if lm["activity"] in model_labels:
            continue
        rev = bool(reversal.search(lm["activity"]))
        devs.append({"class": "reversal" if rev else "extra", "activity": lm["activity"], "event_idx": lm["event_idx"],
                     "after": lm["after"], "expected_after": None, "detail": None if rev else "not_in_model",
                     "n": counts[lm["activity"]], "lim": None, "pos": lm["pos"]})
        cost += 1
    for mi, mm in enumerate(model_moves):
        if mi not in used_m:
            # after the case's last event: the case stopped before this step, rather than skipping it
            detail = "not_reached" if mm["pos"] >= len(seq) else None
            devs.append({"class": "missing", "activity": mm["activity"], "event_idx": None, "after": mm["after"],
                         "expected_after": mm["expected_after"], "detail": detail, "n": 0, "lim": None, "pos": mm["pos"]})
            cost += 1
    devs.sort(key=lambda d: (d["pos"], d["class"] != "missing"))
    return devs, cost


def _prepare(ds: dict[str, Any]) -> dict[str, Any] | None:
    m = get_model(ds["id"])
    if not m:
        return None
    g = M.parse_bpmn(m["bpmn"])
    info = M.petri(m["bpmn"])
    tl = M.tasks(g, m["bpmn"])
    labels = set(info["labels"])
    limits = effective_limits(tl, m["limits"])
    return {
        "info": info, "tasks": tl, "limits": limits, "labels": labels,
        "plans": P.plans(ds, [{**t, "limit": limits[t["label"]]} for t in tl]),
        "loop": {t["label"] for t in tl if t["loop"]},
        "prev_step": {t["label"]: (tl[i - 1]["label"] if i else None) for i, t in enumerate(tl)},
        "to_model": {M.norm(lab): lab for lab in labels}, "ignore": {M.norm(a) for a in m["ignore"]}, "reversal": reversal_pattern(ds),
    }


def check_plan(steps: list[dict[str, Any]], acts: list[str], idxs: list[int], ignore: set[str],
               reversal: re.Pattern[str]) -> tuple[list[dict[str, Any]], float]:
    """Deviations and fitness of one case against a product's own plan."""
    to_plan = {M.norm(s["label"]): s["label"] for s in steps}
    keep = [(to_plan.get(M.norm(a), a), k) for a, k in zip(acts, idxs) if M.norm(a) not in ignore]
    seq = [a for a, _ in keep]
    devs, cost = classify(seq, [k for _, k in keep], P.align(seq, steps), {s["label"]: s["limit"] for s in steps},
                          set(to_plan.values()), reversal)
    denom = len(seq) + sum(not s["optional"] for s in steps)
    return devs, max(0.0, 1 - cost / denom) if denom else 1.0


def reversal_pattern(ds: dict[str, Any]) -> re.Pattern[str]:
    try:
        return re.compile(ds["settings"].get("reversal_pattern") or DEFAULT_REVERSAL, re.I)
    except re.error:
        return re.compile(DEFAULT_REVERSAL, re.I)


def _product_col(ds: dict[str, Any]) -> str:
    """SQL for the case's product; NULL in datasets without one."""
    return "c.product" if "products" in (ds.get("meta") or {}) else "CAST(NULL AS VARCHAR)"


def align_case(ds: dict[str, Any], case_id: str) -> list[dict[str, Any]] | None:
    """The case's alignment as two lanes: each move has the log event and/or the model step (for the swimlane)."""
    from pm4py.algo.conformance.alignments.petri_net import algorithm as al
    from pm4py.objects.log.obj import Event, Trace

    prep = _prepare(ds)
    if not prep:
        return None
    with cursor() as cur:
        rows = cur.execute(
            f"SELECT activity, event_idx FROM {ev(ds['id'])} WHERE case_id = ? ORDER BY event_idx", [case_id]).fetchall()
        product = cur.execute(f"SELECT {_product_col(ds)} FROM {cs(ds['id'])} c WHERE c.case_id = ?", [case_id]).fetchone()
    own = prep["plans"].get(product[0]) if product else None
    names = {M.norm(s["label"]): s["label"] for s in own} if own else prep["to_model"]
    keep = [(names.get(M.norm(a), a), k, a) for a, k in rows if M.norm(a) not in prep["ignore"]]
    if own:
        alignment = P.align([a for a, _, _ in keep], own)
    else:
        trace = Trace()
        for a, _, _ in keep:
            trace.append(Event({"concept:name": a}))
        alignment = al.apply_trace(trace, prep["info"]["net"], prep["info"]["im"], prep["info"]["fm"])["alignment"]
    moves, i = [], 0
    for lg, md in alignment:
        if lg == ">>" and md in (None, ">>"):
            continue  # silent transition
        if lg == ">>":
            moves.append({"kind": "model", "step": md, "event_idx": None, "activity": None})
        else:
            _, k, orig = keep[i]
            moves.append({"kind": "sync" if md != ">>" else "log", "step": md if md != ">>" else None, "event_idx": k, "activity": orig})
            i += 1
    return moves


def compute(ds: dict[str, Any]) -> dict[str, Any]:
    """Align every variant, store per-case results. Returns timing and counts."""
    import time

    from pm4py.algo.conformance.alignments.petri_net import algorithm as al
    from pm4py.objects.log.obj import Event, Trace

    t0 = time.perf_counter()
    ds_id = ds["id"]
    prep = _prepare(ds)
    if not prep:
        return {}
    info, limits, labels, loop, prev_step, to_model, ignore, reversal = (
        prep["info"], prep["limits"], prep["labels"], prep["loop"], prep["prev_step"], prep["to_model"], prep["ignore"], prep["reversal"])

    C, E = cs(ds_id), ev(ds_id)
    with cursor() as cur:
        reps = cur.execute(
            f"""WITH r AS (SELECT c.variant_id, {_product_col(ds)} AS product, min(c.case_id) AS case_id FROM {C} c GROUP BY 1, 2)
                SELECT r.variant_id, r.product, list(e.activity ORDER BY e.event_idx), list(e.event_idx ORDER BY e.event_idx)
                FROM r JOIN {E} e USING (case_id) GROUP BY 1, 2"""
        ).fetchall()

    conf_rows, dev_rows = [], []
    for vid, product, acts, idxs in reps:
        own = prep["plans"].get(product)
        if own:
            devs, fitness = check_plan(own, acts, idxs, ignore, reversal)
            conf_rows.append({"variant_id": vid, "product": product, "fitness": round(fitness, 4), "n_dev": len(devs)})
            for s, d in enumerate(devs):
                d.pop("pos")
                dev_rows.append({"variant_id": vid, "product": product, "seq": s, **d})
            continue
        keep = [(to_model.get(M.norm(a), a), k) for a, k in zip(acts, idxs) if M.norm(a) not in ignore]
        seq = [a for a, _ in keep]
        idx = [k for _, k in keep]
        trace = Trace()
        for a in seq:
            trace.append(Event({"concept:name": a}))
        res = al.apply_trace(trace, info["net"], info["im"], info["fm"])
        devs, cost = classify(seq, idx, res["alignment"], limits, labels, reversal, loop, prev_step)
        denom = len(seq) + info["shortest"]
        fitness = 1.0 if denom == 0 else max(0.0, 1 - cost / denom)
        conf_rows.append({"variant_id": vid, "product": product, "fitness": round(fitness, 4), "n_dev": len(devs)})
        for s, d in enumerate(devs):
            d.pop("pos")
            dev_rows.append({"variant_id": vid, "product": product, "seq": s, **d})

    conf_df = pd.DataFrame(conf_rows, columns=["variant_id", "product", "fitness", "n_dev"])
    dev_df = pd.DataFrame(dev_rows, columns=["variant_id", "product", "seq", "class", "activity", "event_idx", "after", "expected_after", "detail", "n", "lim"])
    with cursor() as cur:
        cur.register("conf_in", conf_df)
        cur.register("dev_in", dev_df)
        cur.execute(f"CREATE OR REPLACE TABLE {cf(ds_id)} AS SELECT c.case_id, CAST(v.fitness AS DOUBLE) AS fitness, CAST(v.n_dev AS INTEGER) AS n_dev FROM {C} c JOIN conf_in v ON v.variant_id = c.variant_id AND v.product IS NOT DISTINCT FROM {_product_col(ds)}")
        cur.execute(
            f"""CREATE OR REPLACE TABLE {dv(ds_id)} AS
                SELECT c.case_id, CAST(d.seq AS INTEGER) AS seq, CAST(d.class AS VARCHAR) AS class, CAST(d.activity AS VARCHAR) AS activity,
                       CAST(d.event_idx AS INTEGER) AS event_idx, CAST(d.after AS VARCHAR) AS after,
                       CAST(d.expected_after AS VARCHAR) AS expected_after, CAST(d.detail AS VARCHAR) AS detail,
                       CAST(d.n AS INTEGER) AS n, CAST(d.lim AS INTEGER) AS lim
                FROM {C} c JOIN dev_in d ON d.variant_id = c.variant_id AND d.product IS NOT DISTINCT FROM {_product_col(ds)}"""
        )
        cur.unregister("conf_in")
        cur.unregister("dev_in")
    return {"variants": len(reps), "seconds": round(time.perf_counter() - t0, 3)}


# --------------------------------------------------------------------------- queries

def overview_rate(ds: dict[str, Any], f: dict[str, Any]) -> float | None:
    if not has_results(ds["id"]):
        return None
    from .filters import where

    w, p = where(ds, f)
    with cursor() as cur:
        r = cur.execute(f"SELECT avg(CASE WHEN k.n_dev = 0 THEN 1.0 ELSE 0.0 END) FROM {cs(ds['id'])} c JOIN {cf(ds['id'])} k USING (case_id) WHERE {w}", p).fetchone()
    return None if r[0] is None else float(r[0])


def only_product(f: dict[str, Any]) -> str | None:
    """The product the filter narrows to, if it is exactly one: the page then shows that product's steps."""
    sel = (f.get("attrs") or {}).get("product") or []
    return str(sel[0]) if len(sel) == 1 else None


def results(ds: dict[str, Any], f: dict[str, Any]) -> dict[str, Any]:
    """Summary, deviation table, per-step overlay and fitness distribution for the filtered cases."""
    from .filters import where

    ds_id = ds["id"]
    if not has_results(ds_id):
        return {"available": False}
    C, K, D, E = cs(ds_id), cf(ds_id), dv(ds_id), ev(ds_id)
    w, p = where(ds, f)
    sub = f"SELECT c.case_id FROM {C} c WHERE {w}"
    v = view(ds, only_product(f)) or {}
    with cursor() as cur:
        n, fit, mean_fit, n_devs = cur.execute(
            f"""SELECT count(*), count(*) FILTER (WHERE k.n_dev = 0), avg(k.fitness), coalesce(sum(k.n_dev), 0)
                FROM {K} k WHERE k.case_id IN ({sub})""", p).fetchone()
        table = cur.execute(
            f"""SELECT class, activity, detail, count(DISTINCT case_id) AS cases, count(*) AS occurrences,
                       mode(after) AS typical_after, mode(expected_after) AS typical_expected, max(lim) AS lim
                FROM {D} WHERE case_id IN ({sub}) GROUP BY 1, 2, 3 ORDER BY cases DESC, occurrences DESC, class, activity""", p).fetchall()
        by_class = dict(cur.execute(f"SELECT class, count(DISTINCT case_id) FROM {D} WHERE case_id IN ({sub}) GROUP BY 1", p).fetchall())
        per_task = {r[0]: r[1:] for r in cur.execute(
            f"""SELECT activity,
                       count(DISTINCT case_id) FILTER (WHERE class = 'missing'),
                       count(DISTINCT case_id) FILTER (WHERE class = 'wrong_order'),
                       count(DISTINCT case_id) FILTER (WHERE class = 'extra')
                FROM {D} WHERE case_id IN ({sub}) GROUP BY 1""", p).fetchall()}
        done = dict(cur.execute(f"SELECT activity, count(DISTINCT case_id) FROM {E} WHERE case_id IN ({sub}) GROUP BY 1", p).fetchall())
        hist = cur.execute(
            f"""SELECT CASE WHEN fitness >= 1 THEN 10 ELSE least(9, CAST(floor(fitness * 10) AS INTEGER)) END AS b, count(*)
                FROM {K} WHERE case_id IN ({sub}) GROUP BY 1 ORDER BY 1""", p).fetchall()
    hist_d = dict(hist)
    steps = []
    for t in v.get("tasks", []):
        miss, wrong, extra = per_task.get(t["label"], (0, 0, 0))
        steps.append({"label": t["label"], "done": int(done.get(t["log_activity"] or t["label"], 0)),
                      "missing": int(miss), "wrong_order": int(wrong), "extra": int(extra)})
    return {
        "available": True,
        "summary": {"cases": n, "fit": fit, "rate": (fit / n) if n else None, "mean_fitness": mean_fit, "deviations": int(n_devs)},
        "by_class": {c: int(by_class.get(c, 0)) for c in CLASSES},
        "table": [
            {"class": r[0], "activity": r[1], "detail": r[2], "cases": r[3], "share": (r[3] / n) if n else 0,
             "occurrences": r[4], "after": r[5], "expected_after": r[6], "lim": r[7]}
            for r in table
        ],
        "steps": steps,
        "fitness_hist": [{"bucket": b, "cases": int(hist_d.get(b, 0))} for b in range(11)],
    }


def case_deviations(ds: dict[str, Any], case_id: str) -> dict[str, Any] | None:
    ds_id = ds["id"]
    if not has_results(ds_id):
        return None
    with cursor() as cur:
        head = cur.execute(f"SELECT fitness, n_dev FROM {cf(ds_id)} WHERE case_id = ?", [case_id]).fetchone()
        rows = cur.execute(
            f"""SELECT d.seq, d.class, d.activity, d.detail, d.event_idx, d.after, d.expected_after, d.n, d.lim,
                       e.ts, e.resource, e.document_number, e.document_type
                FROM {dv(ds_id)} d LEFT JOIN {ev(ds_id)} e ON e.case_id = d.case_id AND e.event_idx = d.event_idx
                WHERE d.case_id = ? ORDER BY d.seq""", [case_id]).fetchall()
    if not head:
        return None
    cols = ["seq", "class", "activity", "detail", "event_idx", "after", "expected_after", "n", "lim", "ts", "resource", "document_number", "document_type"]
    devs = [dict(zip(cols, r)) for r in rows]
    for d in devs:
        d["ts"] = d["ts"].isoformat() if d["ts"] is not None else None
    return {"fitness": head[0], "n_dev": head[1], "deviations": devs}


def suggest(ds: dict[str, Any]) -> dict[str, Any]:
    """A starting point for the editor: the happy path, with allowed times from the data."""
    from . import filters, mining

    C, E = cs(ds["id"]), ev(ds["id"])
    with cursor() as cur:
        acts = [r[0] for r in cur.execute(f"SELECT activity FROM {E} GROUP BY 1").fetchall()]
        sub = f"SELECT case_id FROM {C}"
        path = mining._happy_path(cur, ds, sub, [], acts)
        complete = filters.complete_sql(ds["id"], ds["settings"], "c")
        rows = cur.execute(
            f"""WITH k AS (SELECT e.case_id, e.activity, count(*) n FROM {E} e JOIN {C} c USING (case_id)
                           WHERE {complete} AND NOT coalesce(c.sf_instructor, false) GROUP BY 1, 2)
                SELECT activity, quantile_disc(n, 0.5) FROM k GROUP BY 1""").fetchall()
    med = dict(rows)
    return {
        "steps": [{"activity": a, "optional": False} for a in path],
        "limits": {a: int(med[a]) for a in path if med.get(a, 1) > 1},
    }
