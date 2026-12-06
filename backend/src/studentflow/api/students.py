"""Student view, cohort overview and diagnosis-rule endpoints."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel

from .. import diagnosis, feedback, filters, students
from .datasets import ds_or_404

router = APIRouter(prefix="/api/datasets/{ds_id}", tags=["students"])


def _rules_ok():
    try:
        diagnosis.load_rules()
    except diagnosis.RuleError as e:
        raise HTTPException(422, str(e)) from None


@router.get("/cohort")
def cohort(ds_id: str, f: str | None = Query(None)) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    _rules_ok()
    return students.cohort(ds, filters.parse(f))


@router.get("/students/search")
def search(ds_id: str, q: str = "") -> list[dict[str, Any]]:
    return students.search(ds_or_404(ds_id), q)


@router.get("/students/{student}")
def report(ds_id: str, student: str, case: str | None = None, f: str | None = Query(None)) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    _rules_ok()
    r = students.report(ds, student, case, filters.parse(f))
    if r is None:
        raise HTTPException(404, f"No student “{student}” in this dataset")
    return r


@router.get("/students/{student}/report.csv")
def report_csv(ds_id: str, student: str, case: str | None = None, lang: str = "en", f: str | None = Query(None)) -> Response:
    ds = ds_or_404(ds_id)
    _rules_ok()
    r = students.report(ds, student, case, filters.parse(f))
    if r is None:
        raise HTTPException(404, f"No student “{student}” in this dataset")
    name = re.sub(r"[^\w.-]+", "_", f"studentflow_{student}.csv")
    return Response(students.report_csv(r, lang), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/students/{student}/report.pdf")
def report_pdf(ds_id: str, student: str, case: str | None = None, lang: str = "en", f: str | None = Query(None)) -> Response:
    from .. import pdf

    ds = ds_or_404(ds_id)
    _rules_ok()
    r = students.report(ds, student, case, filters.parse(f))
    if r is None:
        raise HTTPException(404, f"No student “{student}” in this dataset")
    name = re.sub(r"[^\w.-]+", "_", f"studentflow_{r['student']}.pdf")
    return Response(pdf.student_report(r, ds, lang), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/cohort.pdf")
def cohort_pdf(ds_id: str, lang: str = "en", f: str | None = Query(None)) -> Response:
    from .. import pdf

    ds = ds_or_404(ds_id)
    _rules_ok()
    co = students.cohort(ds, filters.parse(f))
    name = re.sub(r"[^\w.-]+", "_", f"studentflow_cohort_{ds['name']}.pdf")
    return Response(pdf.cohort_report(co, ds, lang), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/diagnosis/rules")
def rules(ds_id: str) -> dict[str, Any]:
    ds = ds_or_404(ds_id)
    _rules_ok()
    r = diagnosis.load_rules()
    issues, _ = diagnosis.evaluate_full(ds)
    return {"path": str(diagnosis.rules_path()), "text": diagnosis.rules_path().read_text(encoding="utf-8"),
            "rules": r["rules"], "tcodes": r["tcodes"],
            "stats": feedback.per_rule(ds_id, diagnosis.fired(issues)), "feedback": feedback.listing(ds_id)}


class RulesText(BaseModel):
    text: str


@router.post("/diagnosis/rules/check")
def check_rules(ds_id: str, body: RulesText) -> dict[str, Any]:
    """Run edited rules on this dataset without saving them."""
    ds = ds_or_404(ds_id)
    try:
        return diagnosis.check_text(ds, body.text)
    except diagnosis.RuleError as e:
        raise HTTPException(422, str(e)) from None


@router.put("/diagnosis/rules")
def save_rules(ds_id: str, body: RulesText) -> dict[str, str]:
    """Save the rules file (the old one is kept in data/backups/). Applies to every dataset."""
    ds_or_404(ds_id)
    try:
        diagnosis.save_text(body.text)
    except diagnosis.RuleError as e:
        raise HTTPException(422, str(e)) from None
    return {"status": "ok"}


class FeedbackIn(BaseModel):
    case_id: str
    rule: str
    step: str | None = None
    document_number: str | None = None
    message: str | None = None
    student: str | None = None
    comment: str | None = None


@router.post("/feedback")
def add_feedback(ds_id: str, body: FeedbackIn) -> dict[str, Any]:
    """Mark one diagnosis as wrong. It stays visible but no longer counts."""
    ds_or_404(ds_id)
    issue = {"rule": body.rule, "step": body.step, "document_number": body.document_number, "message": body.message}
    return feedback.add(ds_id, body.case_id, issue, body.student, body.comment)


@router.delete("/feedback/{fid}")
def remove_feedback(ds_id: str, fid: str) -> dict[str, str]:
    ds_or_404(ds_id)
    feedback.remove(ds_id, fid)
    return {"status": "ok"}


@router.get("/feedback")
def list_feedback(ds_id: str) -> list[dict[str, Any]]:
    ds_or_404(ds_id)
    return feedback.listing(ds_id)
