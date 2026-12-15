"""Student view and cohort overview: status, expected-step checklist, swimlane, diagnosis, cohort comparison.

A student can have several cases (e.g. a second attempt). The *main* case is the latest complete one,
otherwise the latest one; status and checklist describe the main case.

Status (traffic light):
    complete         main case complete, no high/medium issues
    complete_issues  main case complete, with high/medium issues
    incomplete       main case not complete
    not_started      on the roster (dataset setting) but no case at all
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import replace
from typing import Any

import pandas as pd

from . import conformance, diagnosis, feedback, filters, products
from .db import cs, cursor, ev
from .model import norm

STATE_ORDER = ("missing", "not_reached", "wrong_order", "reversed", "repeated", "done")
_STOP = {"post", "create", "enter", "run", "the", "of", "for", "and", "document", "order"}


# --------------------------------------------------------------------------- roster

def roster(settings: dict[str, Any]) -> list[str]:
    """Expand the roster setting: names, or ranges like LEARN-701..750 / BPRO-01..50."""
    out: list[str] = []
    items = settings.get("roster") or []
    for item in [items] if isinstance(items, str) else items:
        for tok in re.split(r"[,\n;]+", str(item)):
            tok = tok.strip()
            if not tok:
                continue
            m = re.fullmatch(r"(.*?)(\d+)\s*\.\.\s*(\d+)", tok)
            if m:
                prefix, a, b = m.group(1), m.group(2), m.group(3)
                width = len(a)
                for n in range(int(a), int(b) + 1):
                    out.append(f"{prefix}{n:0{width}d}")
            else:
                out.append(tok)
    return list(dict.fromkeys(out))


# --------------------------------------------------------------------------- expected steps

def expected_steps(ds: dict[str, Any]) -> dict[str, Any]:
    """Steps from the target model, or (no model) the happy path with typical counts. `own`: product -> its own steps,
    for products those steps do not describe (student projects)."""
    v = conformance.view(ds)
    if v:
        return {"source": "model", "own": products.plans(ds, v["tasks"]), "steps": [{"label": t["label"], "activity": t["log_activity"] or t["label"], "limit": t["limit"], "optional": t["optional"]} for t in v["tasks"]]}
    s = conformance.suggest(ds)
    steps = [{"label": x["activity"], "activity": x["activity"], "limit": s["limits"].get(x["activity"], 1), "optional": False} for x in s["steps"]]
    return {"source": "happy_path", "steps": steps, "own": products.plans(ds, steps)}


def steps_and_states(ds: dict[str, Any], es: dict[str, Any], case: diagnosis.Case, product: str | None) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """The steps expected of this case (its product's own, if it has any) and the state of each."""
    own = es["own"].get(product)
    if own is None or es["source"] == "model":
        return own or es["steps"], case_states(own or es["steps"], case, es["source"] == "model")
    devs, _ = conformance.check_plan(own, [e.activity for e in case.events], [e.event_idx for e in case.events], set(),
                                     conformance.reversal_pattern(ds))
    return own, case_states(own, replace(case, devs=devs), True)


def _tokens(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9äöüß]+", s.lower()) if w not in _STOP and not re.match(r"revers|cancel|storn|delet", w)}


def reversal_step(activity: str, after: str | None, labels: list[str]) -> str | None:
    """Which expected step a reversal undoes: best word overlap ('Reverse Goods Receipt' -> 'Post Goods Receipt')."""
    tok = _tokens(activity)
    best, score = None, 0.0
    for lab in labels:
        lt = _tokens(lab)
        if not lt:
            continue
        ov = len(tok & lt)
        sc = ov / len(lt) + (0.01 if lab == after else 0)
        if ov and sc > score:
            best, score = lab, sc
    return best or (after if after in labels else None)


def case_states(steps: list[dict[str, Any]], case: diagnosis.Case, model: bool) -> dict[str, str]:
    labels = [s["label"] for s in steps]
    counts = Counter(norm(e.activity) for e in case.events)
    st: dict[str, set[str]] = {lab: set() for lab in labels}
    if model:
        for d in case.devs:
            if d["class"] == "missing" and d["activity"] in st:
                st[d["activity"]].add("not_reached" if d["detail"] == "not_reached" else "missing")
            elif d["class"] == "wrong_order" and d["activity"] in st:
                st[d["activity"]].add("wrong_order")
            elif d["class"] == "extra" and d["detail"] == "repeated" and d["activity"] in st:
                st[d["activity"]].add("repeated")
            elif d["class"] == "reversal":
                lab = reversal_step(d["activity"], d["after"], labels)
                if lab:
                    st[lab].add("reversed")
    first: dict[str, Any] = {}
    for e in case.events:
        first.setdefault(norm(e.activity), e.ts)
    out = {}
    for i, s in enumerate(steps):
        n = counts.get(norm(s["activity"]), 0)
        flags = st[s["label"]]
        if not model:
            if n == 0:
                flags.add("missing")
            elif s["limit"] is not None and n > s["limit"]:
                flags.add("repeated")
            # done before a step that the expected sequence puts earlier
            t0 = first.get(norm(s["activity"]))
            if t0 is not None and any(first.get(norm(p["activity"])) is not None and first[norm(p["activity"])] > t0 for p in steps[:i]):
                flags.add("wrong_order")
        if not flags and n == 0:
            flags.add("missing")
        out[s["label"]] = next((x for x in STATE_ORDER if x in flags), "done")
    return out


# --------------------------------------------------------------------------- cohort

def _case_rows(ds: dict[str, Any], f: dict[str, Any] | None, student: str | None = None) -> pd.DataFrame:
    C = cs(ds["id"])
    complete = filters.complete_sql(ds["id"], ds["settings"], "c")
    if student is not None:
        w, p = "c.sf_student = ?", [student]
    else:
        w, p = filters.where(ds, f or {})
    with cursor() as cur:
        df = cur.execute(
            f"""SELECT c.case_id, coalesce(c.sf_student, c.case_id) AS student, c.start_ts, c.end_ts, c.duration_s, c.n_events, c.sf_semester AS semester,
                       {complete} AS is_complete, coalesce(c.sf_instructor, false) AS instructor, {conformance._product_col(ds)} AS product
                FROM {C} c WHERE {w} ORDER BY c.start_ts""", p).fetchdf()
    return df


def _main_case(rows: pd.DataFrame) -> str:
    done = rows[rows["is_complete"]]
    pick = done if len(done) else rows
    return str(pick.sort_values("start_ts").iloc[-1]["case_id"])


def status_of(complete: bool, issues: list[dict[str, Any]]) -> str:
    if not complete:
        return "incomplete"
    return "complete_issues" if diagnosis.is_serious(issues) else "complete"


def cohort(ds: dict[str, Any], f: dict[str, Any]) -> dict[str, Any]:
    issues, cases = diagnosis.evaluate_full(ds)
    issues, _ = feedback.split(ds["id"], issues)
    es = expected_steps(ds)
    rows = _case_rows(ds, f)
    mains = {student: _main_case(grp) for student, grp in rows.groupby("student", sort=False)}
    product_of = dict(zip(rows["case_id"], rows["product"].astype(object).where(rows["product"].notna(), None)))
    # one column per step while everyone makes the same product; with several, a production step is one column for all parts
    plans = {product_of[m] if product_of[m] in es["own"] else None for m in mains.values()}
    mixed = len(plans) > 1
    steps = es["own"].get(next(iter(plans), None)) or es["steps"]
    if mixed:
        steps = [{**s, "label": lab, "activity": lab} for lab, s in {products.column(s["label"]): s for s in steps}.items()]
    stuck_days = float(ds["settings"].get("stuck_days") or 7)
    with cursor() as cur:  # "now" = the latest event of the student's semester, so past semesters still make sense
        now = dict(cur.execute(f"SELECT sf_semester, max(end_ts) FROM {cs(ds['id'])} GROUP BY 1").fetchall())
    out = []
    for student, grp in rows.groupby("student", sort=False):
        main = mains[student]
        c = cases[main]
        iss = issues.get(main, [])
        own, states = steps_and_states(ds, es, c, product_of[main])
        cell = states
        if mixed:  # the worst state among the parts
            cell = {}
            for lab, st in states.items():
                col = products.column(lab)
                cell[col] = min(cell.get(col, st), st, key=STATE_ORDER.index)
        done = sum(1 for v in states.values() if v not in ("missing", "not_reached"))
        out.append({
            "student": student, "status": status_of(c.complete, iss), "main_case": main, "cases": int(len(grp)),
            "pct_done": done / len(own) if own else None, "issues": diagnosis.counts(iss),
            "top_issue": iss[0]["message"] if iss else None,
            "throughput_s": c.duration_s, "last_activity": pd.Timestamp(grp["end_ts"].max()).isoformat(),
            "cells": [cell[s["label"]] for s in steps],
        })
        sem = grp["semester"].iloc[-1]
        idle = (pd.Timestamp(now[None if pd.isna(sem) else sem]) - pd.Timestamp(grp["end_ts"].max())).total_seconds() / 86400
        out[-1]["stuck"] = (not c.complete) and idle > stuck_days
        out[-1]["idle_days"] = round(idle, 1)
    present = {r["student"] for r in out}
    with cursor() as cur:
        known = {r[0] for r in cur.execute(f"SELECT DISTINCT sf_student FROM {cs(ds['id'])} WHERE sf_student IS NOT NULL").fetchall()}
    wanted = set(f.get("students") or [])
    for s in roster(ds["settings"]):
        if s in present or s in known or (wanted and s not in wanted):
            continue
        out.append({"student": s, "status": "not_started", "main_case": None, "cases": 0, "pct_done": 0.0,
                    "issues": {k: 0 for k in diagnosis.SEVERITIES}, "top_issue": None, "throughput_s": None,
                    "last_activity": None, "cells": ["not_started"] * len(steps), "stuck": False, "idle_days": None})
    summary = []
    for i, s in enumerate(steps):
        cnt = Counter(r["cells"][i] for r in out if r["status"] != "not_started")
        summary.append({"label": s["label"], **{k: int(cnt.get(k, 0)) for k in STATE_ORDER}})
    return {
        "steps": steps, "source": es["source"], "students": out, "step_summary": summary,
        "status_counts": dict(Counter(r["status"] for r in out)),
        "stuck_days": stuck_days, "stuck": sum(r["stuck"] for r in out),
    }


# --------------------------------------------------------------------------- search

def search(ds: dict[str, Any], q: str, limit: int = 20) -> list[dict[str, Any]]:
    q = (q or "").strip()
    if not q:
        return []
    C, E = cs(ds["id"]), ev(ds["id"])
    with cursor() as cur:
        studs = cur.execute(f"SELECT sf_student, count(*) FROM {C} WHERE sf_student IS NOT NULL GROUP BY 1 ORDER BY 1").fetchall()
        docs = []
        if len(q) >= 4:
            docs = cur.execute(
                f"""SELECT DISTINCT c.sf_student, e.document_number, e.activity FROM {E} e JOIN {C} c USING (case_id)
                    WHERE c.sf_student IS NOT NULL AND (e.document_number ILIKE ? OR e.case_id ILIKE ?) LIMIT 10""",
                [f"{q}%", f"{q}%"]).fetchall()
    found: dict[str, dict[str, Any]] = {}
    ql = q.lower()
    digits = re.findall(r"\d+", q)
    letters = re.sub(r"[\d\W_]+", "", ql)
    for s, n in studs:
        sl = str(s).lower()
        sd = re.findall(r"\d+", sl)
        if sl == ql:
            found[s] = {"student": s, "cases": n, "match": "student", "rank": 0}
        elif digits and sd and int(sd[-1]) == int(digits[-1]) and (not letters or letters in re.sub(r"[\d\W_]+", "", sl)):
            found.setdefault(s, {"student": s, "cases": n, "match": "number", "rank": 1})
        elif len(ql) >= 2 and ql in sl:
            found.setdefault(s, {"student": s, "cases": n, "match": "student", "rank": 2})
    counts = dict(studs)
    for s, doc, act in docs:
        found.setdefault(s, {"student": s, "cases": counts.get(s, 0), "match": "document", "document": doc, "activity": act, "rank": 3})
    for s in roster(ds["settings"]):
        if s.lower() == ql or (digits and re.findall(r"\d+", s) and int(re.findall(r"\d+", s)[-1]) == int(digits[-1]) and s not in found and (not letters or letters in s.lower())):
            found.setdefault(s, {"student": s, "cases": 0, "match": "roster", "rank": 4})
    return sorted(found.values(), key=lambda r: (r["rank"], r["student"]))[:limit]


# --------------------------------------------------------------------------- one student

def _stats(vals: list[float], x: float | None) -> dict[str, Any]:
    if not vals:
        return {"n": 0, "value": x}
    s = pd.Series(vals, dtype=float)
    q = s.quantile([0.1, 0.25, 0.5, 0.75, 0.9]).tolist()
    return {"n": int(len(s)), "value": x, "p10": q[0], "p25": q[1], "median": q[2], "p75": q[3], "p90": q[4],
            "rank": None if x is None else float((s < x).mean()), "above": None if x is None else float((s > x).mean())}


def _log_act(steps: list[dict[str, Any]], label: str) -> str:
    return next((x["activity"] for x in steps if x["label"] == label), label)


def resolve(ds: dict[str, Any], q: str) -> str | None:
    """Exact (case-insensitive) or unambiguous number match: '703', 'learn-703', 'bpro-09' -> canonical ID."""
    hits = [h for h in search(ds, q) if h["rank"] in (0, 1) or (h["match"] == "roster" and h["student"].lower() == q.strip().lower())]
    exact = [h for h in hits if h["student"].lower() == q.strip().lower()]
    if exact:
        return exact[0]["student"]
    return hits[0]["student"] if len({h["student"] for h in hits}) == 1 else None


def report(ds: dict[str, Any], student: str, case_id: str | None = None, f: dict[str, Any] | None = None) -> dict[str, Any] | None:
    student = resolve(ds, student) or student
    rows = _case_rows(ds, None, student)
    if rows.empty:
        if student in roster(ds["settings"]):
            return {"student": student, "status": "not_started", "cases": [], "main_case": None}
        return None
    issues, cases = diagnosis.evaluate_full(ds)
    issues, gone = feedback.split(ds["id"], issues)
    main = case_id if case_id in set(rows["case_id"]) else _main_case(rows)
    c = cases[main]
    iss = issues.get(main, [])
    es = expected_steps(ds)
    model = es["source"] == "model"
    product = rows.loc[rows["case_id"] == main, "product"].iloc[0]
    product = None if pd.isna(product) else str(product)
    steps, states = steps_and_states(ds, es, c, product)

    # checklist: each expected step with its events (time, user, document)
    by_act: dict[str, list[diagnosis.Ev]] = {}
    for e in c.events:
        by_act.setdefault(norm(e.activity), []).append(e)

    def evd(e: diagnosis.Ev) -> dict[str, Any]:
        return {"event_idx": e.event_idx, "activity": e.activity, "ts": pd.Timestamp(e.ts).isoformat(), "resource": e.resource,
                "document_number": e.document_number, "document_type": e.document_type}

    checklist = []
    for s in steps:
        evs = by_act.get(norm(s["activity"]), [])
        checklist.append({"label": s["label"], "state": states[s["label"]], "count": len(evs), "limit": s["limit"],
                          "optional": s["optional"], "events": [evd(e) for e in evs],
                          "issues": [i["rule"] for i in iss if i["step"] and norm(i["step"]) == norm(s["activity"])]})

    # events with their deviation class, for the timeline
    dev_at = {d["event_idx"]: d for d in c.devs if d["event_idx"] is not None}
    events = []
    prev = None
    for e in c.events:
        d = dev_at.get(e.event_idx)
        t = pd.Timestamp(e.ts)
        events.append({**evd(e), "gap_s": (t - prev).total_seconds() if prev is not None else None,
                       "dev": d["class"] if d else None, "dev_detail": d["detail"] if d else None})
        prev = t

    lanes = None
    if model:
        moves = conformance.align_case(ds, main) or []
        idx_ev = {e["event_idx"]: e for e in events}
        missing = {d["activity"]: d for d in c.devs if d["class"] == "missing"}
        done_acts = {norm(e.activity) for e in c.events}
        lanes = []
        for mv in moves:
            if mv["kind"] == "model":
                d = missing.get(mv["step"])
                # the step was done, just elsewhere -> show where the model expected it
                mark = ("expected_here" if norm(mv["step"]) in done_acts or norm(_log_act(steps, mv["step"])) in done_acts
                        else "not_reached" if d and d["detail"] == "not_reached" else "missing")
                lanes.append({**mv, "mark": mark, "event": None})
            else:
                e = idx_ev.get(mv["event_idx"])
                mark = (e["dev"] if e and e["dev"] else ("ok" if mv["kind"] == "sync" else "allowed"))
                lanes.append({**mv, "mark": mark, "event": e})

    # cohort comparison: complete, non-instructor cases in the current filter
    crow = _case_rows(ds, f or {})
    co = crow[crow["is_complete"] & ~crow["instructor"]]
    compare = {
        "throughput": _stats([float(v) for v in co["duration_s"].dropna()], c.duration_s),
        "events": _stats([float(v) for v in co["n_events"]], float(c.n_events)),
    }

    case_list = []
    for _, r in rows.sort_values("start_ts").iterrows():
        ci = issues.get(r["case_id"], [])
        case_list.append({"case_id": r["case_id"], "start_ts": pd.Timestamp(r["start_ts"]).isoformat(), "complete": bool(r["is_complete"]),
                          "status": status_of(bool(r["is_complete"]), ci), "issues": diagnosis.counts(ci)})
    return {
        "student": student, "status": status_of(c.complete, iss), "main_case": main, "cases": case_list,
        "source": es["source"], "product": product if product in es["own"] else None, "checklist": checklist, "issues": iss, "issue_counts": diagnosis.counts(iss),
        "dismissed": gone.get(main, []),
        "events": events, "lanes": lanes, "compare": compare,
        "throughput_s": c.duration_s, "n_events": c.n_events,
    }


STATE_TEXT = {
    "en": {"done": "done", "missing": "missing", "not_reached": "not reached", "wrong_order": "wrong order", "repeated": "repeated", "reversed": "reversed"},
    "de": {"done": "erledigt", "missing": "fehlt", "not_reached": "nicht erreicht", "wrong_order": "falsche Reihenfolge", "repeated": "wiederholt", "reversed": "storniert"},
}
STATUS_TEXT = {
    "en": {"complete": "complete", "complete_issues": "complete with issues", "incomplete": "incomplete", "not_started": "not started"},
    "de": {"complete": "abgeschlossen", "complete_issues": "abgeschlossen mit Problemen", "incomplete": "unvollständig", "not_started": "nicht begonnen"},
}
SEV_TEXT = {"en": {"high": "high", "medium": "medium", "low": "low"}, "de": {"high": "hoch", "medium": "mittel", "low": "niedrig"}}


def report_csv(r: dict[str, Any], lang: str = "en") -> str:
    """Spreadsheet-friendly report: German Excel expects ';'."""
    lang = "de" if lang == "de" else "en"
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";" if lang == "de" else ",")
    H = {"en": ["section", "item", "state / severity", "activity", "time", "SAP user", "document", "text", "transaction"],
         "de": ["Bereich", "Punkt", "Status / Schwere", "Aktivität", "Zeit", "SAP-Benutzer", "Beleg", "Text", "Transaktion"]}[lang]
    sec = {"en": ("student", "issue", "step", "event"), "de": ("Studierende/r", "Problem", "Schritt", "Ereignis")}[lang]
    w.writerow(H)
    w.writerow([sec[0], r["student"], STATUS_TEXT[lang][r["status"]], "", "", "", r.get("main_case") or "", "", ""])
    for i in r.get("issues", []):
        fix = (i["fix"] or {}).get(lang) if i.get("fix") else ""
        w.writerow([sec[1], i["rule"], SEV_TEXT[lang][i["severity"]], i["activity"] or "", i["ts"] or "", i["resource"] or "",
                    i["document_number"] or "", f"{i['message'][lang]} {('→ ' + fix) if fix else ''}".strip(), i["tcode"] or ""])
    for s in r.get("checklist", []):
        e = s["events"][0] if s["events"] else {}
        w.writerow([sec[2], s["label"], STATE_TEXT[lang][s["state"]], s["label"], e.get("ts", ""), e.get("resource") or "",
                    e.get("document_number") or "", f"{s['count']}×", ""])
    for e in r.get("events", []):
        w.writerow([sec[3], e["event_idx"] + 1, e["dev"] or "", e["activity"], e["ts"], e["resource"] or "", e["document_number"] or "", e["document_type"] or "", ""])
    return "﻿" + buf.getvalue()
