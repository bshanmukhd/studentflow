"""Root cause analysis: which case attributes go together with an issue.

An *issue* is a set of cases: a top-issue KPI condition, a diagnosis rule (optionally for one step), or any
condition. Every attribute value (semester, student, month, vendor, material, user, numeric ranges, and
optionally activities present) is compared between cases with and without the issue:

    share   issue rate among cases with the value        base   issue rate among all cases
    lift    share / base                                 diff   share - base (percentage points)
    excess  issue cases above what the base rate predicts (n * (share - base)); the ranking key
    p       Fisher's exact test, two-sided (small classes: is it likely chance?)

A small decision tree (Gini, depth <= 3, binary splits "attribute = value") explains the issue in a few rules.
Every factor carries a condition, so the UI can open the cases behind it or apply it as a filter.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import chi2_contingency, fisher_exact

from . import diagnosis, filters, kpi, pipeline
from .conditions import ConditionError, compile_cond
from .db import cursor
from .store import cs, ev

MIN_N = 3
SKIP_COLS = {"case_id", "start_ts", "end_ts", "n_events", "n_activities", "variant", "last_activity", "duration_s", "variant_id", "sf_instructor"}


# --------------------------------------------------------------------------- issues

def _rule_names() -> dict[str, dict[str, str]]:
    try:
        rules = diagnosis.load_rules()["rules"]
    except Exception:  # noqa: BLE001 - a broken rules file is reported on the student page
        return {}
    return {r["id"]: (r.get("name") or {"en": r["id"].replace("_", " ").capitalize(), "de": r["id"].replace("_", " ").capitalize()}) for r in rules}


def issues(ds: dict[str, Any], f: dict[str, Any]) -> list[dict[str, Any]]:
    """Issues to pick from, with how many cases (in the filter) have them."""
    ids = _case_ids(ds, f)
    out = []
    for k in kpi.all_kpis(ds):
        if not k.get("issue") or k.get("type") != "share":
            continue
        try:
            n = len(ids & _cases_for(ds, k["cond"]))
        except (ConditionError, Exception):  # noqa: BLE001 - a KPI that does not fit this dataset
            continue
        if n:
            out.append({"key": f"kpi:{k['id']}", "source": "kpi", "name": k["name"], "cond": k["cond"], "cases": n})
    names = _rule_names()
    per: dict[tuple[str, str | None], set[str]] = defaultdict(set)
    steps_of: dict[str, set[str]] = defaultdict(set)
    for cid, iss in diagnosis.evaluate(ds).items():
        if cid not in ids:
            continue
        for i in iss:
            per[(i["rule"], None)].add(cid)
            if i.get("step"):
                per[(i["rule"], i["step"])].add(cid)
                steps_of[i["rule"]].add(i["step"])
    kpi_sets = {}
    for i in out:
        try:
            kpi_sets[i["key"]] = (i["name"]["en"].lower(), frozenset(ids & _cases_for(ds, i["cond"])))
        except Exception:  # noqa: BLE001
            pass
    for (rule, step), cids in per.items():
        if step is not None and len(steps_of[rule]) < 2:
            continue  # the rule is about one step anyway
        nm = names.get(rule, {"en": rule, "de": rule})
        name = {lang: f"{nm[lang]}: {step}" if step else nm[lang] for lang in ("en", "de")}
        if (name["en"].lower(), frozenset(cids)) in kpi_sets.values():
            continue  # the same problem is already listed as a KPI
        cond = {"issue": {"rule": rule, "step": step} if step else {"rule": rule}}
        out.append({"key": f"rule:{rule}" + (f":{step}" if step else ""), "source": "rule", "name": name, "cond": cond, "cases": len(cids)})
    out.sort(key=lambda x: (-x["cases"], x["key"]))
    return out


def _case_ids(ds: dict[str, Any], f: dict[str, Any]) -> set[str]:
    w, p = filters.where(ds, f)
    with cursor() as cur:
        return {r[0] for r in cur.execute(f"SELECT c.case_id FROM {cs(ds['id'])} c WHERE {w}", p).fetchall()}


def _cases_for(ds: dict[str, Any], cond: Any) -> set[str]:
    sql = compile_cond(ds, cond)
    with cursor() as cur:
        return {r[0] for r in cur.execute(f"SELECT c.case_id FROM {cs(ds['id'])} c WHERE {sql}").fetchall()}


# --------------------------------------------------------------------------- features

def _from_steps(meta: dict[str, Any]) -> set[str]:
    """Template attributes computed from the case's own steps ("delivered" = has DLV) restate how far the case got,
    so they are not causes; step presence is its own factor group."""
    tid = (meta.get("pipeline") or {}).get("template")
    try:
        derived = pipeline.get_template(tid).get("derived") or {} if tid else {}
    except pipeline.TemplateError:
        return set()
    return {k for k, v in derived.items() if isinstance(v, dict) and ("has" in v or "first" in v)}


def _features(ds: dict[str, Any], f: dict[str, Any], activities: bool) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """One boolean column per factor (attribute = value), plus the factor descriptions."""
    C, E = cs(ds["id"]), ev(ds["id"])
    w, p = filters.where(ds, f)
    meta = ds.get("meta", {})
    settings = ds.get("settings", {})
    numeric = set(meta.get("numeric_attributes", []))
    dup = {settings.get("student_attr"), settings.get("semester_attr"), settings.get("instructor_attr")} | _from_steps(meta)
    with cursor() as cur:
        df = cur.execute(f"SELECT c.*, strftime(c.start_ts, '%Y-%m') AS __month FROM {C} c WHERE {w}", p).df()
        users = cur.execute(
            f"SELECT DISTINCT e.case_id, e.resource FROM {E} e WHERE e.resource IS NOT NULL AND e.case_id IN (SELECT c.case_id FROM {C} c WHERE {w})", p
        ).df()
        acts = cur.execute(f"SELECT DISTINCT e.case_id, e.activity FROM {E} e WHERE e.case_id IN (SELECT c.case_id FROM {C} c WHERE {w})", p).df() if activities else None
    df = df.set_index("case_id")
    cols: dict[str, pd.Series] = {}
    facs: list[dict[str, Any]] = []

    seen: dict[bytes, dict[str, Any]] = {}

    def add(group: str, attr: str, label: str, value: str, mask: pd.Series, cond: Any) -> None:
        mask = mask.fillna(False).astype(bool)
        sig = np.packbits(mask.to_numpy()).tobytes()
        if group == "attribute" and sig in seen and seen[sig]["group"] == "attribute":
            # same cases as an earlier value (vendor id and vendor name): one factor, both names
            prim = seen[sig]
            if _is_code(prim["value"]) and not _is_code(value):
                # prefer the readable name ("Rocky Mountain Bike Shop") over the number ("25002")
                old = {k: prim[k] for k in ("attr", "attr_label", "value", "cond")}
                prim.update({"attr": attr, "attr_label": label, "value": value, "cond": cond})
                prim.setdefault("also", []).append({k: old[k] for k in ("attr", "attr_label", "value")})
            else:
                prim.setdefault("also", []).append({"attr": attr, "attr_label": label, "value": value})
            return
        key = f"{group}|{attr}|{value}"
        cols[key] = mask
        fac = {"key": key, "group": group, "attr": attr, "attr_label": label, "value": value, "cond": cond}
        seen.setdefault(sig, fac)
        facs.append(fac)

    cat_cols = [("sf_semester", "semester"), ("sf_student", "student")]
    for a in meta.get("case_attributes", []):
        if a in dup or a in SKIP_COLS or a.startswith("sf_") or a not in df.columns:
            continue
        cat_cols.append((a, a))
    for col, label in cat_cols:
        if col not in df.columns:
            continue
        if label in numeric or col in numeric:
            vals = pd.to_numeric(df[col], errors="coerce")
            qs = sorted(set(np.nanquantile(vals.dropna(), [0.25, 0.5, 0.75]).tolist())) if vals.notna().sum() >= 8 else []
            edges = [-math.inf, *qs, math.inf]
            for lo, hi in zip(edges, edges[1:]):
                m = (vals > lo) & (vals <= hi)
                if m.sum() == 0:
                    continue
                txt = (f"≤ {_n(hi)}" if lo == -math.inf else f"> {_n(lo)}" if hi == math.inf else f"{_n(lo)} – {_n(hi)}")
                cond = {"range": {"attr": col, "gt": None if lo == -math.inf else lo, "le": None if hi == math.inf else hi}}
                add("attribute", col, label, txt, m, cond)
            continue
        s = df[col].astype("string")
        nu = s.nunique(dropna=True)
        if nu <= 1 or nu > 400 or (col != "sf_student" and nu > 0.5 * len(df)):
            continue  # constant, or an ID-like column (document numbers) that cannot explain anything
        for v in s.dropna().unique():
            add("attribute", col, label, str(v), s == v, {"attr_in": {"attr": col, "values": [str(v)]}})
    for m in df["__month"].dropna().unique():
        add("time", "month", "month", str(m), df["__month"] == m, {"month": str(m)})
    # users: only when someone other than the case's student worked on cases (e.g. instructor, partner)
    if not users.empty:
        stud = df["sf_student"].astype("string") if "sf_student" in df.columns else pd.Series(pd.NA, index=df.index, dtype="string")
        for name, cids in users.groupby("resource")["case_id"].apply(set).items():
            if set(df.index[stud == name]) == cids:
                continue  # exactly the student's own cases: already a student factor
            add("user", "user", "user", str(name), pd.Series(df.index.isin(list(cids)), index=df.index), {"user": str(name)})
    if acts is not None and not acts.empty:
        for a, cids in acts.groupby("activity")["case_id"].apply(set).items():
            add("activity", "activity", "activity", str(a), pd.Series(df.index.isin(list(cids)), index=df.index), {"has": str(a)})
    X = pd.DataFrame(cols, index=df.index) if cols else pd.DataFrame(index=df.index)
    return X, facs


def _is_code(v: str) -> bool:
    return v.replace("-", "").replace("/", "").replace(" ", "").isdigit()


def _n(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 100 or float(x).is_integer() else f"{x:,.2f}"


# --------------------------------------------------------------------------- analysis

def analyse(ds: dict[str, Any], f: dict[str, Any], issue_cond: Any, activities: bool = False, min_n: int = MIN_N) -> dict[str, Any]:
    X, facs = _features(ds, f, activities)
    N = len(X)
    y = pd.Series(X.index.isin(list(_cases_for(ds, issue_cond))), index=X.index)
    K = int(y.sum())
    base = K / N if N else 0.0
    res = {"cases": N, "issue_cases": K, "base_rate": base, "factors": [], "attributes": [], "tree": None, "min_n": min_n}
    if N == 0 or K == 0 or K == N:
        return res
    rows = []
    for fc in facs:
        m = X[fc["key"]]
        n = int(m.sum())
        if n < min_n or n == N:
            continue
        k = int((m & y).sum())
        share = k / n
        rest_n = N - n
        rest_share = (K - k) / rest_n if rest_n else None
        p = float(fisher_exact([[k, n - k], [K - k, rest_n - (K - k)]])[1])
        rows.append({**fc, "n": n, "issue": k, "share": share, "rest_share": rest_share, "lift": share / base,
                     "diff": share - base, "excess": n * (share - base), "coverage": k / K, "p": p})
    rows.sort(key=lambda r: (-r["excess"], r["p"]))
    res["factors"] = rows
    # attribute importance: Cramér's V of attribute vs. issue (categorical attributes and months)
    by_attr: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["group"] != "activity":
            by_attr[r["attr"]].append(r)
    for attr, rs in by_attr.items():
        tab = np.array([[r["issue"], r["n"] - r["issue"]] for r in rs])
        other = np.array([[K - tab[:, 0].sum(), (N - K) - tab[:, 1].sum()]])
        if other.sum() > 0 and other.min() >= 0:
            tab = np.vstack([tab, other])
        tab = tab[tab.sum(axis=1) > 0]
        if len(tab) < 2:
            continue
        chi2, p, _, _ = chi2_contingency(tab, correction=False)
        v = math.sqrt(chi2 / (tab.sum() * (min(tab.shape) - 1))) if tab.sum() else 0.0
        top = max(rs, key=lambda r: r["excess"])
        res["attributes"].append({"attr": attr, "attr_label": rs[0]["attr_label"], "group": rs[0]["group"], "v": v, "p": float(p),
                                  "values": len(rs), "top_value": top["value"], "top_share": top["share"]})
    res["attributes"].sort(key=lambda a: -a["v"])
    # the tree uses attributes only: activities present usually restate the issue ("incomplete" = no payment)
    keep = [r["key"] for r in rows if r["group"] != "activity"]
    res["tree"] = _tree(X[keep] if keep else X.iloc[:, :0], y, {r["key"]: r for r in rows}, base, min_leaf=max(min_n, 5, math.ceil(0.05 * N)))
    return res


def _gini(k: int, n: int) -> float:
    if n == 0:
        return 0.0
    p = k / n
    return 2 * p * (1 - p)


def _tree(X: pd.DataFrame, y: pd.Series, facs: dict[str, dict[str, Any]], base: float, min_leaf: int, depth: int = 0, max_depth: int = 3) -> dict[str, Any]:
    n, k = len(y), int(y.sum())
    node: dict[str, Any] = {"n": n, "issue": k, "share": k / n if n else 0.0}
    if depth >= max_depth or k in (0, n) or n < 2 * min_leaf or X.shape[1] == 0:
        return node
    parent = _gini(k, n)
    yv = y.to_numpy()
    best = None
    for col in X.columns:
        m = X[col].to_numpy()
        n1 = int(m.sum())
        if n1 < min_leaf or n - n1 < min_leaf:
            continue
        k1 = int(yv[m].sum())
        gain = parent - (n1 / n) * _gini(k1, n1) - ((n - n1) / n) * _gini(k - k1, n - n1)
        if best is None or gain > best[0]:
            best = (gain, col)
    if best is None or best[0] < 0.01:
        return node
    col = best[1]
    m = X[col]
    fc = facs[col]
    node["split"] = {"key": col, "attr": fc["attr"], "attr_label": fc["attr_label"], "value": fc["value"], "cond": fc["cond"], "gain": best[0]}
    rest = X.drop(columns=[col])
    yes = _tree(rest[m], y[m], facs, base, min_leaf, depth + 1, max_depth)
    no = _tree(rest[~m], y[~m], facs, base, min_leaf, depth + 1, max_depth)
    if abs(yes["share"] - no["share"]) < 0.1 and "split" not in yes and "split" not in no:
        return node  # the split hardly changes anything
    node["yes"], node["no"] = yes, no
    return node


def resolve_issue(ds: dict[str, Any], f: dict[str, Any], key: str | None, cond: Any) -> Any:
    if cond is not None:
        compile_cond(ds, cond)  # validate
        return cond
    for i in issues(ds, {}):
        if i["key"] == key:
            return i["cond"]
    raise ConditionError(f"Unknown issue {key}")

