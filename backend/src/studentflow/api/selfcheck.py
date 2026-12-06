"""Student self-check (/api/check, used by the /check page) and the tutor's knowledge-base endpoints (/api/kb)."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from .. import kb, selfcheck

router = APIRouter(tags=["selfcheck"])
COOKIE = "sf_check"
MESSAGES = {
    "not_active": "Self-check is not active.",
    "unknown_exercise": "Unknown exercise.",
    "bad_id": "That does not look like a student ID.",
    "not_found": "No data found for this ID.",
    "no_data": "There is no data for this exercise yet.",
}


def _active() -> dict[str, Any]:
    s = selfcheck.settings()
    if not s["SELF_CHECK_ENABLED"]:
        raise HTTPException(403, MESSAGES["not_active"])
    return s


@router.get("/api/check/config")
def check_config() -> dict[str, Any]:
    s = selfcheck.settings()
    if not s["SELF_CHECK_ENABLED"]:
        return {"enabled": False}
    return {"enabled": True, "mode": s["SELF_CHECK_DATA_MODE"], "exercises": kb.exercises(), "contact": s["TUTOR_CONTACT"]}


class Lookup(BaseModel):
    exercise: str
    student_id: str


@router.post("/api/check/lookup")
def check_lookup(body: Lookup, request: Request, response: Response) -> dict[str, Any]:
    s = _active()
    sid = request.cookies.get(COOKIE)
    ip = f"ip:{request.client.host if request.client else '?'}"
    if not sid:
        response.set_cookie(COOKIE, secrets.token_urlsafe(12), httponly=True, samesite="strict")
    # per browser session (per address until the cookie exists); the address cap stops cookie-dropping
    n = s["LOOKUPS_PER_MINUTE"]
    if not (selfcheck.limiter.allow(sid or ip, n) and (not sid or selfcheck.limiter.allow(ip, 3 * n))):
        raise HTTPException(429, "Too many lookups. Please wait a minute and try again.")
    res = selfcheck.lookup(body.exercise, body.student_id[:40])
    if not res["ok"]:
        code = {"not_active": 403, "bad_id": 422}.get(res["error"], 404)
        raise HTTPException(code, {"error": res["error"], "message": MESSAGES[res["error"]]})
    return res


class Ask(BaseModel):
    token: str
    question: str
    lang: str = "en"
    issue: str | None = None


@router.post("/api/check/ask")
def check_ask(body: Ask) -> dict[str, Any]:
    _active()
    res = selfcheck.ask(body.token, body.question, body.lang, body.issue)
    if res["kind"] == "expired":
        raise HTTPException(410, "Please look up your ID again.")
    return res


# --------------------------------------------------------------------------- tutor side


@router.get("/api/kb")
def kb_all() -> dict[str, Any]:
    s = selfcheck.settings()
    try:
        data = kb.load()
    except kb.KbError as e:
        raise HTTPException(422, str(e)) from None
    return {
        "enabled": s["SELF_CHECK_ENABLED"], "mode": s["SELF_CHECK_DATA_MODE"],
        "warning": selfcheck.REAL_DATA_WARNING if s["SELF_CHECK_ENABLED"] and s["SELF_CHECK_DATA_MODE"] == "real" else None,
        "exercises": [{"id": k, "file": v["file"], **v["exercise"], "entries": v["entries"], "errors": v["errors"]} for k, v in data.items()],
    }


def _save(ex_id: str, entry: dict[str, Any], replace_id: str | None) -> dict[str, Any]:
    try:
        return kb.save_entry(ex_id, entry, replace_id)
    except KeyError:
        raise HTTPException(404, "Not found") from None
    except kb.KbError as e:
        raise HTTPException(422, str(e)) from None


@router.post("/api/kb/{ex_id}/entries")
def kb_add(ex_id: str, entry: dict[str, Any]) -> dict[str, Any]:
    return _save(ex_id, entry, None)


@router.put("/api/kb/{ex_id}/entries/{entry_id}")
def kb_update(ex_id: str, entry_id: str, entry: dict[str, Any]) -> dict[str, Any]:
    return _save(ex_id, entry, entry_id)


@router.get("/api/kb/unanswered")
def kb_unanswered() -> list[dict[str, Any]]:
    return selfcheck.unanswered()


@router.delete("/api/kb/unanswered/{qid}")
def kb_unanswered_done(qid: str) -> dict[str, bool]:
    selfcheck.resolve_unanswered(qid)
    return {"ok": True}


@router.get("/api/kb/stats")
def kb_stats() -> dict[str, Any]:
    return selfcheck.stats()
