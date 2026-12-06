"""Tutor feedback on diagnoses: "this issue is wrong".

A dismissed issue stays visible (greyed, with who/why), but no longer counts towards the student's status, the
cohort counts or the PDF. Per rule, the share of dismissed issues shows which rules need tuning.
An issue is identified by case, rule, step and SAP document, so it survives rebuilding the dataset.
"""

from __future__ import annotations

import uuid
from typing import Any

from .db import cursor


def init_schema(con) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS feedback (
            id VARCHAR PRIMARY KEY,
            dataset_id VARCHAR NOT NULL,
            case_id VARCHAR NOT NULL,
            rule VARCHAR NOT NULL,
            step VARCHAR,
            document VARCHAR,
            student VARCHAR,
            message VARCHAR,
            comment VARCHAR,
            created_at TIMESTAMP DEFAULT current_timestamp
        )
        """
    )


def key(case_id: str, issue: dict[str, Any]) -> tuple[str, str, str, str]:
    return (str(case_id), str(issue.get("rule") or ""), str(issue.get("step") or ""), str(issue.get("document_number") or ""))


def _rows(ds_id: str) -> list[dict[str, Any]]:
    with cursor() as cur:
        res = cur.execute(
            "SELECT id, case_id, rule, step, document, student, message, comment, created_at FROM feedback "
            "WHERE dataset_id = ? ORDER BY created_at DESC", [ds_id]).fetchall()
    cols = ["id", "case_id", "rule", "step", "document", "student", "message", "comment", "created_at"]
    out = [dict(zip(cols, r)) for r in res]
    for r in out:
        r["created_at"] = r["created_at"].isoformat() if r["created_at"] else None
    return out


def dismissed(ds_id: str) -> dict[tuple[str, str, str, str], dict[str, Any]]:
    return {(r["case_id"], r["rule"], r["step"] or "", r["document"] or ""): r for r in _rows(ds_id)}


def split(ds_id: str, issues: dict[str, list[dict[str, Any]]]) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    """(active issues, dismissed issues with their feedback) per case."""
    fb = dismissed(ds_id)
    if not fb:
        return issues, {}
    active: dict[str, list[dict[str, Any]]] = {}
    gone: dict[str, list[dict[str, Any]]] = {}
    for cid, lst in issues.items():
        a = []
        for i in lst:
            f = fb.get(key(cid, i))
            if f:
                gone.setdefault(cid, []).append({**i, "feedback": {"id": f["id"], "comment": f["comment"], "created_at": f["created_at"]}})
            else:
                a.append(i)
        active[cid] = a
    return active, gone


def add(ds_id: str, case_id: str, issue: dict[str, Any], student: str | None, comment: str | None) -> dict[str, Any]:
    k = key(case_id, issue)
    msg = issue.get("message")
    msg = msg.get("en") if isinstance(msg, dict) else msg
    with cursor() as cur:
        cur.execute("DELETE FROM feedback WHERE dataset_id = ? AND case_id = ? AND rule = ? AND coalesce(step, '') = ? AND coalesce(document, '') = ?",
                    [ds_id, *k])
        fid = uuid.uuid4().hex[:10]
        cur.execute("INSERT INTO feedback (id, dataset_id, case_id, rule, step, document, student, message, comment) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [fid, ds_id, k[0], k[1], k[2] or None, k[3] or None, student, msg, (comment or "").strip() or None])
    return {"id": fid}


def remove(ds_id: str, fid: str) -> None:
    with cursor() as cur:
        cur.execute("DELETE FROM feedback WHERE dataset_id = ? AND id = ?", [ds_id, fid])


def delete_dataset(ds_id: str) -> None:
    with cursor() as cur:
        cur.execute("DELETE FROM feedback WHERE dataset_id = ?", [ds_id])


def listing(ds_id: str) -> list[dict[str, Any]]:
    return _rows(ds_id)


def per_rule(ds_id: str, fired: dict[str, int]) -> dict[str, dict[str, Any]]:
    """rule -> {fired, dismissed, share} (fired counts the issues before dismissal)."""
    n: dict[str, int] = {}
    for r in _rows(ds_id):
        n[r["rule"]] = n.get(r["rule"], 0) + 1
    return {rule: {"fired": f, "dismissed": n.get(rule, 0), "share": (n.get(rule, 0) / f) if f else None}
            for rule, f in fired.items()} | {rule: {"fired": 0, "dismissed": d, "share": None} for rule, d in n.items() if rule not in fired}
