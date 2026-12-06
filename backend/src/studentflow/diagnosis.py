"""Diagnosis rules (config/diagnosis.yaml) -> plain-language issues per case, in English and German.

Rules of type missing / order / max_repetitions / max_duration / zscore look at the case's events;
`deviation` rules turn conformance deviations (needs a target model) into sentences. Specific rules run
first; their `suppresses` entries stop the generic deviation rules from saying the same thing twice.
Results are cached per dataset until the rules file, the dataset settings or the target model change.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
import yaml

from . import config, conformance, filters
from .db import cursor
from .store import cs, ev

SEVERITIES = ("high", "medium", "low")


class RuleError(ValueError):
    pass


# --------------------------------------------------------------------------- rules file

_rules_cache: tuple[float, dict[str, Any]] | None = None


def rules_path():
    return config.CONFIG_DIR / "diagnosis.yaml"


def load_rules() -> dict[str, Any]:
    """Parsed and checked rules file; re-read when it changes on disk."""
    global _rules_cache
    p = rules_path()
    mtime = p.stat().st_mtime if p.exists() else 0.0
    if _rules_cache and _rules_cache[0] == mtime:
        return _rules_cache[1]
    out = {**parse_rules(p.read_text(encoding="utf-8") if p.exists() else ""), "mtime": mtime}
    _rules_cache = (mtime, out)
    return out


def parse_rules(text: str) -> dict[str, Any]:
    """Parse and check the text of a rules file (raises RuleError with the rule and the problem)."""
    try:
        doc = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise RuleError(f"diagnosis.yaml is not valid YAML: {e}") from None
    if not isinstance(doc, dict):
        raise RuleError("diagnosis.yaml must be a mapping with `rules:`")
    rules = doc.get("rules") or []
    seen = set()
    for r in rules:
        if not isinstance(r, dict):
            raise RuleError(f"diagnosis.yaml: every entry under `rules:` must be a mapping (problem at {r!r})")
        rid = r.get("id")
        if not rid or rid in seen:
            raise RuleError(f"diagnosis.yaml: every rule needs a unique id (problem at {rid!r})")
        seen.add(rid)
        if r.get("type") not in ("missing", "order", "max_repetitions", "max_duration", "zscore", "deviation"):
            raise RuleError(f"diagnosis.yaml: rule {rid}: unknown type {r.get('type')!r}")
        if r.get("severity", "medium") not in SEVERITIES:
            raise RuleError(f"diagnosis.yaml: rule {rid}: severity must be one of {', '.join(SEVERITIES)}")
        for key in ("activity", "when", "first", "then", "from", "to", "anchor"):
            if isinstance(r.get(key), str):
                try:
                    re.compile(r[key])
                except re.error as e:
                    raise RuleError(f"diagnosis.yaml: rule {rid}: invalid pattern in {key}: {e}") from None
    return {"rules": rules, "tcodes": doc.get("tcodes") or []}


def parse_duration(v: Any) -> float:
    """'24h', '90min', '3d', '45s' or a number of seconds -> seconds."""
    if isinstance(v, (int, float)):
        return float(v)
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(s|sec|min|m|h|d)?\s*", str(v))
    if not m:
        raise RuleError(f"Cannot read duration {v!r} (use e.g. 24h, 90min, 3d)")
    n, unit = float(m.group(1)), (m.group(2) or "s")
    return n * {"s": 1, "sec": 1, "m": 60, "min": 60, "h": 3600, "d": 86400}[unit]


def fmt_duration(s: float | None) -> str:
    if s is None or pd.isna(s):
        return "–"
    s = abs(float(s))
    if s < 60:
        return f"{int(round(s))} s"
    if s < 3600:
        return f"{int(round(s / 60))} min"
    if s < 48 * 3600:
        h, m = divmod(int(round(s / 60)), 60)
        return f"{h} h {m} min" if m and h < 10 else f"{h} h"
    d, h = divmod(int(round(s / 3600)), 24)
    return f"{d} d {h} h" if h else f"{d} d"


def fmt_date(ts: Any, lang: str) -> str:
    if ts is None or pd.isna(ts):
        return "–"
    t = pd.Timestamp(ts)
    return t.strftime("%d.%m.%Y %H:%M") if lang == "de" else t.strftime("%Y-%m-%d %H:%M")


class _Blank(dict):
    def __missing__(self, key: str) -> str:
        return "–"


def _fill(tpl: Any, vals: dict[str, Any], lang: str) -> str | None:
    if tpl is None:
        return None
    text = tpl.get(lang) or tpl.get("en") if isinstance(tpl, dict) else str(tpl)
    v = _Blank({k: ("" if x is None else x) for k, x in vals.items()})
    v["date"] = fmt_date(vals.get("_ts"), lang)
    try:
        out = str(text).format_map(v)
    except (ValueError, IndexError):
        out = str(text)
    return re.sub(r"\s{2,}", " ", out).replace(" .", ".").replace(" ,", ",").strip()


# --------------------------------------------------------------------------- data

@dataclass
class Ev:
    activity: str
    ts: Any
    resource: str | None
    document_number: str | None
    document_type: str | None
    event_idx: int


@dataclass
class Case:
    case_id: str
    student: str | None
    complete: bool
    instructor: bool
    duration_s: float | None
    n_events: int
    events: list[Ev] = field(default_factory=list)
    devs: list[dict[str, Any]] = field(default_factory=list)


def load_cases(ds: dict[str, Any]) -> dict[str, Case]:
    C, E = cs(ds["id"]), ev(ds["id"])
    complete = filters.complete_sql(ds["id"], ds["settings"], "c")
    with cursor() as cur:
        cdf = cur.execute(
            f"SELECT c.case_id, c.sf_student, {complete} AS is_complete, coalesce(c.sf_instructor, false), c.duration_s, c.n_events FROM {C} c"
        ).fetchall()
        edf = cur.execute(
            f"SELECT case_id, activity, ts, resource, document_number, document_type, event_idx FROM {E} ORDER BY case_id, event_idx"
        ).fetchall()
        devs = []
        if conformance.has_results(ds["id"]):
            devs = cur.execute(
                f"SELECT case_id, seq, class, activity, detail, event_idx, after, expected_after, n, lim FROM {conformance.dv(ds['id'])} ORDER BY case_id, seq"
            ).fetchall()
    cases = {r[0]: Case(r[0], r[1], bool(r[2]), bool(r[3]), r[4], int(r[5])) for r in cdf}
    for cid, act, ts, res, doc, dtype, idx in edf:
        cases[cid].events.append(Ev(act, ts, res, doc, dtype, int(idx)))
    keys = ["seq", "class", "activity", "detail", "event_idx", "after", "expected_after", "n", "lim"]
    for r in devs:
        cases[r[0]].devs.append(dict(zip(keys, r[1:])))
    return cases


# --------------------------------------------------------------------------- evaluation

def _bind(pattern: str | None, acts: list[str]) -> list[str]:
    if not pattern:
        return []
    rx = re.compile(pattern, re.I)
    return [a for a in acts if rx.search(a)]


def _first(c: Case, acts: set[str]) -> Ev | None:
    return next((e for e in c.events if e.activity in acts), None)


def _tcode(rule: dict[str, Any], activity: str | None, catalog: list[dict[str, Any]]) -> str | None:
    if rule.get("tcode"):
        return str(rule["tcode"])
    if rule.get("type") in ("max_duration", "zscore"):
        return None  # waiting time: no single transaction fixes it
    for t in catalog:
        if activity and re.search(t["match"], activity, re.I):
            return str(t["tcode"])
    return None


def _measure(c: Case, m: Any, bind) -> float | None:
    if m == "throughput":
        return c.duration_s
    if m == "events":
        return float(c.n_events)
    if isinstance(m, dict) and "between" in m:
        a = _first(c, set(bind(m["between"]["from"])))
        b = _first(c, set(bind(m["between"]["to"])))
        if a and b:
            return (pd.Timestamp(b.ts) - pd.Timestamp(a.ts)).total_seconds()
    return None


def _robust_z(x: float, vals: list[float]) -> float | None:
    if len(vals) < 5:
        return None
    med = statistics.median(vals)
    mad = statistics.median([abs(v - med) for v in vals])
    scale = 1.4826 * mad if mad > 0 else (statistics.pstdev(vals) or 0)
    return None if scale == 0 else (x - med) / scale


_cache: dict[str, tuple[Any, dict[str, list[dict[str, Any]]], dict[str, Case]]] = {}


def _cache_key(ds: dict[str, Any]) -> Any:
    m = conformance.get_model(ds["id"])
    model_key = (m["created_at"], json.dumps(m["limits"], sort_keys=True), json.dumps(m["ignore"])) if m else None
    return (load_rules()["mtime"], json.dumps(ds["settings"], sort_keys=True, default=str), model_key)


def evaluate(ds: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """case_id -> issues (sorted by severity, then time)."""
    return evaluate_full(ds)[0]


def evaluate_full(ds: dict[str, Any]) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Case]]:
    """Issues and the loaded cases (events + deviations), cached together."""
    key = _cache_key(ds)
    hit = _cache.get(ds["id"])
    if hit and hit[0] == key:
        return hit[1], hit[2]
    cases = load_cases(ds)
    res = _evaluate(ds, cases)
    _cache[ds["id"]] = (key, res, cases)
    return res, cases


def fired(issues: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
    """rule -> number of issues."""
    return dict(Counter(i["rule"] for lst in issues.values() for i in lst))


def check_text(ds: dict[str, Any], text: str) -> dict[str, Any]:
    """Run an unsaved rules file on the dataset: issues per rule, with example students, nothing stored."""
    rf = parse_rules(text)
    _, cases = evaluate_full(ds)
    res = _evaluate(ds, cases, rf)
    by_rule: dict[str, dict[str, Any]] = {r["id"]: {"issues": 0, "cases": 0, "examples": []} for r in rf["rules"]}
    for cid, lst in res.items():
        for rid in {i["rule"] for i in lst}:
            b = by_rule.setdefault(rid, {"issues": 0, "cases": 0, "examples": []})
            b["cases"] += 1
            if len(b["examples"]) < 3:
                b["examples"].append({"case_id": cid, "message": next(i["message"] for i in lst if i["rule"] == rid)})
        for i in lst:
            by_rule[i["rule"]]["issues"] += 1
    return {"rules": len(rf["rules"]), "by_rule": by_rule}


def save_text(text: str) -> None:
    """Check, keep a dated copy of the old file in data/backups/, then write."""
    parse_rules(text)
    p = rules_path()
    if p.exists():
        bk = config.DATA_DIR / "backups"
        bk.mkdir(parents=True, exist_ok=True)
        (bk / f"diagnosis-{pd.Timestamp.now():%Y%m%d-%H%M%S}.yaml").write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    p.write_text(text, encoding="utf-8")


def invalidate(ds_id: str) -> None:
    _cache.pop(ds_id, None)


def _evaluate(ds: dict[str, Any], cases: dict[str, Case], rf: dict[str, Any] | None = None) -> dict[str, list[dict[str, Any]]]:
    rf = rf or load_rules()
    catalog = rf["tcodes"]
    process = (ds.get("process") or ds["settings"].get("process") or "").lower()
    acts_freq = Counter(e.activity for c in cases.values() for e in c.events)
    acts = [a for a, _ in acts_freq.most_common()]

    bind_cache: dict[str, list[str]] = {}

    def bind(p: str) -> list[str]:
        if p not in bind_cache:
            bind_cache[p] = _bind(p, acts)
        return bind_cache[p]

    cohort = [c for c in cases.values() if c.complete and not c.instructor]
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    suppress: dict[str, list[tuple[str, re.Pattern[str]]]] = defaultdict(list)

    def emit(c: Case, rule: dict[str, Any], vals: dict[str, Any], e: Ev | None, activity: str | None, step: str | None = None) -> None:
        vals = dict(vals)
        if e is not None:
            vals.setdefault("document_number", e.document_number)
            vals.setdefault("document_type", e.document_type)
            vals.setdefault("user", e.resource)
            vals["_ts"] = e.ts
        vals.setdefault("activity", activity)
        tc = _tcode(rule, activity, catalog)
        vals["tcode"] = tc or ""
        out[c.case_id].append({
            "rule": rule["id"], "severity": rule.get("severity", "medium"), "activity": activity, "step": step or activity,
            "event_idx": e.event_idx if e else None, "ts": pd.Timestamp(e.ts).isoformat() if e else None,
            "resource": e.resource if e else None, "document_number": e.document_number if e else vals.get("anchor_document"),
            "document_type": e.document_type if e else None, "tcode": tc,
            "message": {lang: _fill(rule.get("message"), vals, lang) for lang in ("en", "de")},
            "fix": {lang: _fill(rule.get("fix"), vals, lang) for lang in ("en", "de")} if rule.get("fix") else None,
        })
        for s in rule.get("suppresses") or []:
            suppress[c.case_id].append((s.get("class", ""), re.compile(s.get("activity", ".*"), re.I)))

    specific = [r for r in rf["rules"] if r["type"] != "deviation"]
    generic = [r for r in rf["rules"] if r["type"] == "deviation"]

    for rule in specific:
        procs = [p.lower() for p in rule.get("process") or []]
        if procs and process not in procs:
            continue
        t = rule["type"]
        if t == "missing":
            target = set(bind(rule["activity"]))
            when = set(bind(rule["when"])) if rule.get("when") else None
            if not target or (rule.get("when") and not when):
                continue
            name = next(a for a in acts if a in target)
            for c in cases.values():
                anchor = _first(c, when) if when is not None else None
                if when is not None and anchor is None:
                    continue
                if not any(e.activity in target for e in c.events):
                    emit(c, rule, {"anchor_document": anchor.document_number if anchor else None, "activity": name}, anchor, name)
        elif t == "order":
            a_set, b_set = set(bind(rule["first"])), set(bind(rule["then"]))
            if not a_set or not b_set:
                continue
            for c in cases.values():
                a, b = _first(c, a_set), _first(c, b_set)
                if a and b and pd.Timestamp(b.ts) < pd.Timestamp(a.ts):
                    dur = (pd.Timestamp(a.ts) - pd.Timestamp(b.ts)).total_seconds()
                    emit(c, rule, {"other": a.activity, "other_document": a.document_number, "duration": fmt_duration(dur)}, b, b.activity)
        elif t == "max_repetitions":
            target = set(bind(rule["activity"]))
            lim = int(rule.get("max", 1))
            for c in cases.values():
                hits = [e for e in c.events if e.activity in target]
                if len(hits) > lim:
                    emit(c, rule, {"count": len(hits), "limit": lim}, hits[-1], hits[-1].activity)
        elif t == "max_duration":
            a_set, b_set = set(bind(rule["from"])), set(bind(rule["to"]))
            if not a_set or not b_set:
                continue
            limit = parse_duration(rule["max"])
            m = {"between": {"from": rule["from"], "to": rule["to"]}}
            vals = [v for c in cohort if (v := _measure(c, m, bind)) is not None]
            med = statistics.median(vals) if vals else None
            for c in cases.values():
                a, b = _first(c, a_set), _first(c, b_set)
                if a and b:
                    dur = (pd.Timestamp(b.ts) - pd.Timestamp(a.ts)).total_seconds()
                    if dur > limit:
                        emit(c, rule, {"duration": fmt_duration(dur), "cohort_median": fmt_duration(med), "other": b.activity,
                                       "other_document": b.document_number}, a, a.activity, step=b.activity)
        elif t == "zscore":
            m = rule.get("measure", "throughput")
            vals = [v for c in cohort if (v := _measure(c, m, bind)) is not None]
            med = statistics.median(vals) if vals else None
            for c in cases.values():
                x = _measure(c, m, bind)
                z = _robust_z(x, vals) if x is not None else None
                if z is not None and z > float(rule.get("z", 3)):
                    is_dur = m != "events"
                    emit(c, rule, {"duration": fmt_duration(x) if is_dur else x, "count": x,
                                   "cohort_median": fmt_duration(med) if is_dur else med, "z": round(z, 1)},
                         c.events[-1] if c.events else None, None)

    # generic deviation rules: each deviation is explained once, by the first matching rule
    for c in cases.values():
        if not c.devs:
            continue
        used: set[int] = set()
        by_idx = {e.event_idx: e for e in c.events}
        for rule in generic:
            mt = rule.get("match") or {}
            rx = re.compile(mt["activity"], re.I) if mt.get("activity") else None
            emitted_case = False
            emitted_act: set[str] = set()
            for d in c.devs:
                if d["seq"] in used:
                    continue
                if mt.get("class") and d["class"] != mt["class"]:
                    continue
                want = mt.get("detail")
                if want is not None and (d["detail"] or "skipped") != want:
                    continue
                groups: dict[str, str] = {}
                if rx:
                    mm = rx.search(d["activity"])
                    if not mm:
                        continue
                    groups = {k: v for k, v in mm.groupdict().items() if v is not None}
                used.add(d["seq"])
                if any(cls == d["class"] and p.search(d["activity"]) for cls, p in suppress.get(c.case_id, [])):
                    if rule.get("first_only") == "case":
                        emitted_case = True
                    continue
                if (rule.get("first_only") == "case" and emitted_case) or (rule.get("first_only") == "activity" and d["activity"] in emitted_act):
                    continue
                emitted_case = True
                emitted_act.add(d["activity"])
                e = by_idx.get(d["event_idx"]) if d["event_idx"] is not None else None
                vals = {**groups, "after": d["after"], "expected_after": d["expected_after"] or "Start", "count": d["n"], "limit": d["lim"]}
                if rule.get("anchor"):
                    pat = rule["anchor"].format_map(_Blank({k: re.escape(v) for k, v in groups.items()}))
                    anchor = _first(c, set(_bind(pat, acts)))
                    vals["anchor_document"] = anchor.document_number if anchor else None
                    if e is None and anchor is not None:
                        vals["_ts"] = anchor.ts
                emit(c, rule, vals, e, d["activity"], step=d["activity"])

    order = {s: i for i, s in enumerate(SEVERITIES)}
    for cid in out:
        out[cid].sort(key=lambda i: (order.get(i["severity"], 9), i["ts"] or "9999"))
    return dict(out)


def counts(issues: list[dict[str, Any]]) -> dict[str, int]:
    c = Counter(i["severity"] for i in issues)
    return {s: int(c.get(s, 0)) for s in SEVERITIES}


def is_serious(issues: list[dict[str, Any]]) -> bool:
    return any(i["severity"] in ("high", "medium") for i in issues)

