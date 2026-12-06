"""Case conditions and measures -> SQL. Shared by KPIs, filters and (later) diagnosis rules.

A condition is JSON/YAML (see config/kpis.yaml for the block list). Everything compiles to a
SQL boolean over the case table aliased `c`, using correlated subqueries on the event table.
Values are inlined as quoted literals, so compiled pieces can be nested freely.
"""

from __future__ import annotations

import re
from typing import Any

from .db import quote
from .store import ev


class ConditionError(ValueError):
    pass


def lit(v: Any) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(float(v)) if isinstance(v, float) else str(int(v))
    return "'" + str(v).replace("'", "''") + "'"


def _occ(E: str, activity: str, occ: str = "first") -> str:
    fn = "max" if occ == "last" else "min"
    return f"(SELECT {fn}(e.ts) FROM {E} e WHERE e.case_id = c.case_id AND e.activity = {lit(activity)})"


def compile_cond(ds: dict[str, Any], cond: Any) -> str:
    """Condition -> SQL boolean (never NULL)."""
    from .filters import complete_sql  # local import: filters imports this module

    E = ev(ds["id"])
    if cond in ("complete", "incomplete"):
        expr = complete_sql(ds["id"], ds["settings"], "c")
        return expr if cond == "complete" else f"(NOT {expr})"
    if not isinstance(cond, dict) or len(cond) != 1:
        raise ConditionError(f"A condition must be one block, got: {cond!r}")
    (kind, arg), = cond.items()

    if kind == "and":
        return "(" + " AND ".join(compile_cond(ds, c) for c in arg) + ")" if arg else "true"
    if kind == "or":
        return "(" + " OR ".join(compile_cond(ds, c) for c in arg) + ")" if arg else "false"
    if kind == "not":
        return f"(NOT {compile_cond(ds, arg)})"
    if kind == "has":
        return f"EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = c.case_id AND e.activity = {lit(arg)})"
    if kind == "not_has":
        return f"NOT EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = c.case_id AND e.activity = {lit(arg)})"
    if kind == "any_of":
        lst = ", ".join(lit(a) for a in arg) or "NULL"
        return f"EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = c.case_id AND e.activity IN ({lst}))"
    if kind == "any_match":
        try:
            re.compile(arg)
        except re.error as e:
            raise ConditionError(f"Invalid pattern {arg!r}: {e}") from e
        return f"EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = c.case_id AND regexp_matches(e.activity, {lit(arg)}, 'i'))"
    if kind == "count_ge":
        n = int(arg.get("n", 2))
        act = arg.get("activity")
        if act:
            return f"((SELECT count(*) FROM {E} e WHERE e.case_id = c.case_id AND e.activity = {lit(act)}) >= {n})"
        return f"EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = c.case_id GROUP BY e.activity HAVING count(*) >= {n})"
    if kind == "before":
        return f"coalesce({_occ(E, arg['a'])} < {_occ(E, arg['b'])}, false)"
    if kind == "not_preceded":
        a, b = arg["a"], arg["b"]
        return (
            f"(EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = c.case_id AND e.activity = {lit(a)}) AND NOT EXISTS ("
            f"SELECT 1 FROM {E} e WHERE e.case_id = c.case_id AND e.activity = {lit(b)} AND e.ts <= {_occ(E, a)}))"
        )
    if kind == "last_is":
        return f"(c.last_activity = {lit(arg)})"
    if kind == "between_gt":
        sec = float(arg["seconds"])
        return f"coalesce(epoch({_occ(E, arg['to'])}) - epoch({_occ(E, arg['from'])}) > {sec}, false)"
    if kind == "attr_in":
        vals = ", ".join(lit(str(v)) for v in arg.get("values", [])) or "NULL"
        return f"coalesce(CAST(c.{quote(arg['attr'])} AS VARCHAR) IN ({vals}), false)"
    if kind == "deviation":
        from .conformance import dv, has_results

        if not has_results(ds["id"]):
            raise ConditionError("Deviation conditions need a target model (Conformance page).")
        arg = arg if isinstance(arg, dict) else {"class": arg}
        parts = [f"d.case_id = c.case_id"]
        for key in ("class", "activity", "detail"):
            if arg.get(key):
                parts.append(f"d.{key} = {lit(arg[key])}")
        return f"EXISTS (SELECT 1 FROM {dv(ds['id'])} d WHERE {' AND '.join(parts)})"
    if kind == "issue":
        # cases with a diagnosis issue (rule id, optionally for one step); used by root cause and drill-down
        from .diagnosis import evaluate

        rule, step = (arg.get("rule"), arg.get("step")) if isinstance(arg, dict) else (arg, None)
        ids = [cid for cid, iss in evaluate(ds).items() if any(i["rule"] == rule and (step is None or i.get("step") == step) for i in iss)]
        return f"(c.case_id IN ({', '.join(lit(i) for i in ids)}))" if ids else "false"
    if kind == "month":
        return f"(strftime(c.start_ts, '%Y-%m') = {lit(str(arg))})"
    if kind == "range":
        col = f"TRY_CAST(c.{quote(arg['attr'])} AS DOUBLE)"
        parts = [f"{col} IS NOT NULL"]
        for key, op in (("min", ">="), ("gt", ">"), ("max", "<="), ("le", "<="), ("lt", "<")):
            if arg.get(key) is not None:
                parts.append(f"{col} {op} {float(arg[key])}")
        return "(" + " AND ".join(parts) + ")"
    if kind == "user":
        return f"EXISTS (SELECT 1 FROM {E} e WHERE e.case_id = c.case_id AND e.resource = {lit(arg)})"
    raise ConditionError(f"Unknown condition block '{kind}'")


def compile_measure(ds: dict[str, Any], m: Any) -> str:
    """Measure -> SQL numeric expression per case (seconds for durations)."""
    E = ev(ds["id"])
    if m == "throughput":
        return "c.duration_s"
    if m == "events":
        return "c.n_events"
    if isinstance(m, dict) and len(m) == 1:
        (kind, arg), = m.items()
        if kind == "between":
            a = _occ(E, arg["from"], arg.get("from_occ", "first"))
            b = _occ(E, arg["to"], arg.get("to_occ", "first"))
            return f"(epoch({b}) - epoch({a}))"
        if kind == "activity_count":
            return f"(SELECT count(*) FROM {E} e WHERE e.case_id = c.case_id AND e.activity = {lit(arg)})"
    raise ConditionError(f"Unknown measure {m!r}")


def describe(cond: Any) -> str:
    """Short human-readable text for chips and tooltips (English; the UI translates block names)."""
    if cond in ("complete", "incomplete"):
        return cond
    if not isinstance(cond, dict):
        return str(cond)
    (k, a), = cond.items()
    if k in ("and", "or"):
        return f" {k.upper()} ".join(describe(x) for x in a)
    if k == "not":
        return f"NOT ({describe(a)})"
    if k == "count_ge":
        return f"{a.get('activity') or 'any activity'} ≥ {a.get('n', 2)}×"
    if k == "before":
        return f"{a['a']} before {a['b']}"
    if k == "not_preceded":
        return f"{a['a']} without {a['b']} before"
    if k == "between_gt":
        return f"{a['from']} → {a['to']} > {a['seconds']} s"
    return f"{k.replace('_', ' ')}: {a}"
