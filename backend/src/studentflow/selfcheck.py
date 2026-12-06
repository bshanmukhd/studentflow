"""Student self-check: a student types their ID and sees only their own diagnosis, with fix guides from the
knowledge base. There is no login yet, so:

- it is off unless SELF_CHECK_ENABLED, and in `demo` mode it only reads sample datasets;
- the student is identified only through `StudentIdentityProvider` (today: the ID typed into the form; later a login);
- lookups are rate-limited per browser session, and nothing lists or suggests student IDs;
- usage statistics and unanswered bot questions are stored without the student ID.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import time
import uuid
from collections import deque
from typing import Any, Protocol

import yaml

from . import config, diagnosis, helpbot, kb, store, students
from .db import cursor
from .store import cs

log = logging.getLogger("studentflow.selfcheck")

DEFAULTS: dict[str, Any] = {
    "SELF_CHECK_ENABLED": False,
    "SELF_CHECK_DATA_MODE": "demo",       # demo | real
    "HELP_BOT_LLM_ENABLED": False,        # not implemented: the bot is rule-based only
    "LOOKUPS_PER_MINUTE": 10,
    "TUTOR_CONTACT": {"en": "", "de": ""},  # shown after "ask your tutor", e.g. an office hour or forum
}
REAL_DATA_WARNING = {
    "en": "Self-check uses real student data without login. Anyone who knows a student ID can see that student's "
          "diagnosis. Use only on a local machine during tutoring.",
    "de": "Der Selbstcheck nutzt echte Studierendendaten ohne Anmeldung. Wer eine Matrikel-/Benutzer-ID kennt, sieht "
          "die Diagnose dieser Person. Nur lokal während der Übung verwenden.",
}


def settings() -> dict[str, Any]:
    """config/selfcheck.yaml, overridden by SF_<KEY> environment variables (e.g. SF_SELF_CHECK_ENABLED=1)."""
    s = dict(DEFAULTS)
    p = config.CONFIG_DIR / "selfcheck.yaml"
    if p.exists():
        s.update(yaml.safe_load(p.read_text(encoding="utf-8")) or {})
    for k in DEFAULTS:
        v = os.environ.get(f"SF_{k}")
        if v is not None:
            s[k] = v.lower() in ("1", "true", "yes", "on") if isinstance(DEFAULTS[k], bool) else v
    s["SELF_CHECK_DATA_MODE"] = "real" if str(s["SELF_CHECK_DATA_MODE"]).lower() == "real" else "demo"
    s["LOOKUPS_PER_MINUTE"] = int(s["LOOKUPS_PER_MINUTE"])
    return s


def startup_warnings() -> list[str]:
    s = settings()
    out = []
    if s["SELF_CHECK_ENABLED"] and s["SELF_CHECK_DATA_MODE"] == "real":
        out.append(REAL_DATA_WARNING["en"])
    if s["HELP_BOT_LLM_ENABLED"]:
        out.append("HELP_BOT_LLM_ENABLED is set, but this version has no LLM fallback; the help bot stays rule-based.")
    for w in out:
        log.warning(w)
    return out


# --------------------------------------------------------------------------- who is the student


class StudentIdentityProvider(Protocol):
    def current_student(self, typed_id: str | None, exercise: dict[str, Any]) -> str | None: ...


class FormIdentityProvider:
    """No login yet: the student is whoever's ID was typed into the form. A login-based provider replaces this."""

    def current_student(self, typed_id: str | None, exercise: dict[str, Any]) -> str | None:
        return normalize_id(typed_id or "", exercise)


identity: StudentIdentityProvider = FormIdentityProvider()


def normalize_id(raw: str, exercise: dict[str, Any]) -> str | None:
    """'4', '04', 'bpro 4', 'BPRO-04' -> 'BPRO-04'; '703', 'learn703' -> 'LEARN-703'. None if it does not look like an ID."""
    prefix = str(exercise.get("id_prefix") or "LEARN-").upper()
    digits = int(exercise.get("id_digits") or 3)
    stem = prefix.rstrip("-")
    s = re.sub(r"\s+", "", raw.strip().upper())
    m = re.fullmatch(rf"(?:{re.escape(stem)})?[-_]?([A-Z0-9]{{1,{digits}}})", s)
    if not m:
        return None
    tail = m.group(1)
    if not s.startswith(stem) and not tail.isdigit():
        return None  # a bare 'X5' is too ambiguous; 'BPRO-X5' is fine
    return f"{stem}-{tail.zfill(digits) if tail.isdigit() else tail}"


# --------------------------------------------------------------------------- rate limiting


class RateLimiter:
    def __init__(self) -> None:
        self.hits: dict[str, deque[float]] = {}

    def allow(self, key: str, per_minute: int) -> bool:
        now = time.monotonic()
        q = self.hits.setdefault(key, deque())
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= per_minute:
            return False
        q.append(now)
        return True


limiter = RateLimiter()


# --------------------------------------------------------------------------- sessions (bot context after a lookup)

_sessions: dict[str, tuple[float, str, str, str]] = {}  # token -> (time, exercise, dataset, student)
SESSION_S = 2 * 3600


def _new_session(ex_id: str, ds_id: str, student: str) -> str:
    now = time.monotonic()
    for k in [k for k, v in _sessions.items() if now - v[0] > SESSION_S]:
        del _sessions[k]
    tok = secrets.token_urlsafe(18)
    _sessions[tok] = (now, ex_id, ds_id, student)
    return tok


def session(token: str) -> tuple[str, str, str] | None:
    v = _sessions.get(token or "")
    if not v or time.monotonic() - v[0] > SESSION_S:
        return None
    return v[1], v[2], v[3]


# --------------------------------------------------------------------------- data


def dataset_for(ex: dict[str, Any], mode: str) -> dict[str, Any] | None:
    """Newest dataset of the exercise's process: a sample in demo mode, an imported dataset in real mode."""
    proc = str(ex["exercise"]["process"]).lower()
    for d in store.list_datasets():  # newest first
        if (d.get("process") or "").lower() != proc:
            continue
        if (d.get("source") == "sample") == (mode == "demo"):
            return d
    return None


def _exists(ds: dict[str, Any], student: str) -> bool:
    with cursor() as cur:
        return bool(cur.execute(f"SELECT 1 FROM {cs(ds['id'])} WHERE sf_student = ? LIMIT 1", [student]).fetchone())


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def values(ds: dict[str, Any], rep: dict[str, Any], issue: dict[str, Any] | None = None) -> dict[str, str]:
    """Placeholders for the fix guides: the main case's attributes, the latest document of each type
    (preferring the issue's part, e.g. '(Engine)'), and the issue's own document / operation."""
    out: dict[str, str] = {}
    if rep.get("student"):
        out["user_no"] = str(rep["student"]).rsplit("-", 1)[-1]  # BP-FRAME-## / CHLK1### in the case studies
    main = rep.get("main_case")
    if main:
        with cursor() as cur:
            row = cur.execute(f"SELECT * FROM {cs(ds['id'])} WHERE case_id = ?", [main]).fetchdf()
        if len(row):
            for k, v in row.iloc[0].items():
                if not str(k).startswith(("sf_", "__")) and k not in ("student", "semester", "instructor_case") and v is not None and str(v) not in ("", "nan", "NaT", "<NA>"):
                    out[str(k)] = str(v)
    step = str((issue or {}).get("step") or "")
    part = re.search(r"\(([^)]+)\)\s*$", step)
    evs = sorted(rep.get("events") or [], key=lambda e: e.get("ts") or "")
    for prefer in (False, True):  # second pass overwrites with the issue's part
        for e in evs:
            if e.get("document_type") and e.get("document_number") and (not prefer or (part and part.group(0) in e["activity"])):
                out[_slug(e["document_type"])] = str(e["document_number"])
    if issue:
        if issue.get("document_number"):
            out["document"] = str(issue["document_number"])
            if issue.get("document_type"):
                out[_slug(issue["document_type"])] = str(issue["document_number"])
        if m := re.search(r"\b(\d{4})\b", step):
            out["operation"] = m.group(1)
        if part:
            out["part"] = part.group(1)
    return out


def _issue_order(rep: dict[str, Any]):
    missing = {s["label"] for s in rep.get("checklist") or [] if s["state"] in ("missing", "not_reached")}
    rank = {"high": 0, "medium": 1, "low": 2}
    return lambda i: (0 if i.get("step") in missing else 1, rank.get(i.get("severity"), 3))


def lookup(ex_id: str, typed_id: str, lang: str = "en") -> dict[str, Any]:
    """{'ok': True, ...result} or {'ok': False, 'error': 'not_active' | 'unknown_exercise' | 'bad_id' | 'not_found' | 'no_data'}."""
    s = settings()
    if not s["SELF_CHECK_ENABLED"]:
        return {"ok": False, "error": "not_active"}
    ex = kb.exercise(ex_id)
    if not ex:
        return {"ok": False, "error": "unknown_exercise"}
    student = identity.current_student(typed_id, ex["exercise"])
    if not student:
        return {"ok": False, "error": "bad_id"}
    ds = dataset_for(ex, s["SELF_CHECK_DATA_MODE"])
    if not ds:
        return {"ok": False, "error": "no_data"}
    ds = store.get_dataset(ds["id"])
    # exact match only: never fall back to the tutor search (numbers, documents), which would let people guess
    rep = students.report(ds, student) if _exists(ds, student) else None
    _log("lookup", ex_id, found=rep is not None)
    if rep is None:
        return {"ok": False, "error": "not_found"}
    issues = sorted(rep.get("issues") or [], key=_issue_order(rep))
    cards = []
    for i in issues:
        e = kb.entry_for(ex, i)
        v = values(ds, rep, i)
        cards.append({
            "key": f"{i['rule']}|{i.get('step') or ''}|{i.get('document_number') or ''}",
            "rule": i["rule"], "severity": i["severity"], "step": i.get("step"),
            "message": i["message"], "fallback_fix": i.get("fix"),
            "tcode": (e or {}).get("tcode") or i.get("tcode"),
            "guide": {lang_: kb.render(e, v, lang_) for lang_ in kb.LANGS} if e else None,
        })
        _log("issue", ex_id, rule=i["rule"], tcode=cards[-1]["tcode"])
    steps = [{"label": c["label"], "state": c["state"], "optional": c.get("optional", False),
              "events": [{"ts": e["ts"], "document_number": e.get("document_number"), "document_type": e.get("document_type")} for e in c["events"]]}
             for c in rep.get("checklist") or []]
    last = max((e["ts"] for e in rep.get("events") or [] if e.get("ts")), default=None)
    return {
        "ok": True, "student": student, "exercise": {"id": ex_id, "name": ex["exercise"]["name"]},
        "status": rep["status"], "last_activity": last, "steps": steps, "issues": cards,
        "missing": sum(1 for x in steps if x["state"] in ("missing", "not_reached") and not x["optional"]),
        "data_updated": ((ds.get("meta") or {}).get("live") or {}).get("as_of") or ds.get("created_at"),
        "data_client": ((ds.get("meta") or {}).get("live") or {}).get("client"),
        "token": _new_session(ex_id, ds["id"], student),
    }


def ask(token: str, question: str, lang: str, issue_key: str | None = None) -> dict[str, Any]:
    """Answer a follow-up question for the student of this session. Never calls out to the network."""
    sess = session(token)
    if not sess:
        return {"kind": "expired"}
    ex_id, ds_id, student = sess
    ex = kb.exercise(ex_id)
    ds = store.get_dataset(ds_id)
    if not ex or not ds:
        return {"kind": "expired"}
    rep = students.report(ds, student) or {}
    issues = rep.get("issues") or []
    picked = next((i for i in issues if f"{i['rule']}|{i.get('step') or ''}|{i.get('document_number') or ''}" == issue_key), None)
    context = [e["id"] for i in ([picked] if picked else issues) if (e := kb.entry_for(ex, i))]
    v = values(ds, rep, picked or (issues[0] if issues else None))
    lang = lang if lang in kb.LANGS else "en"
    e = kb.entry_for(ex, picked) if picked and not question.strip() else None
    # a quick-reply button (issue, no text) gets that issue's entry; typed questions go through the matcher
    res = helpbot.entry_answer(e, v, lang) if e else helpbot.answer(ex, question[:500], lang, v, context)
    if res["kind"] == "none":
        res["contact"] = settings()["TUTOR_CONTACT"]
        _unanswered(ex_id, question[:500], picked["rule"] if picked else None)
    _log("ask", ex_id, rule=picked["rule"] if picked else None, tcode=res.get("tcode"), found=res["kind"] != "none")
    return res


# --------------------------------------------------------------------------- usage log (no student IDs)


def init_schema(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS selfcheck_log (
        ts TIMESTAMP DEFAULT current_timestamp, kind VARCHAR, exercise VARCHAR, rule VARCHAR, tcode VARCHAR, found BOOLEAN)""")
    con.execute("""CREATE TABLE IF NOT EXISTS bot_unanswered (
        id VARCHAR PRIMARY KEY, ts TIMESTAMP DEFAULT current_timestamp, exercise VARCHAR, question VARCHAR, rule VARCHAR)""")


def _log(kind: str, ex_id: str, rule: str | None = None, tcode: str | None = None, found: bool | None = None) -> None:
    with cursor() as cur:
        cur.execute("INSERT INTO selfcheck_log (kind, exercise, rule, tcode, found) VALUES (?, ?, ?, ?, ?)", [kind, ex_id, rule, tcode, found])


def _unanswered(ex_id: str, question: str, rule: str | None) -> None:
    with cursor() as cur:
        cur.execute("INSERT INTO bot_unanswered (id, exercise, question, rule) VALUES (?, ?, ?, ?)", [uuid.uuid4().hex[:12], ex_id, question, rule])


def unanswered() -> list[dict[str, Any]]:
    with cursor() as cur:
        rows = cur.execute("SELECT id, ts, exercise, question, rule FROM bot_unanswered ORDER BY ts DESC LIMIT 500").fetchall()
    return [{"id": r[0], "ts": r[1].isoformat() if r[1] else None, "exercise": r[2], "question": r[3], "rule": r[4]} for r in rows]


def resolve_unanswered(qid: str) -> None:
    with cursor() as cur:
        cur.execute("DELETE FROM bot_unanswered WHERE id = ?", [qid])


def stats() -> dict[str, Any]:
    with cursor() as cur:
        per_day = cur.execute("SELECT strftime(ts, '%Y-%m-%d'), count(*) FROM selfcheck_log WHERE kind = 'lookup' GROUP BY 1 ORDER BY 1 DESC LIMIT 30").fetchall()
        issues = cur.execute("SELECT exercise, rule, count(*) FROM selfcheck_log WHERE kind = 'issue' GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 10").fetchall()
        asked = cur.execute("SELECT tcode, count(*) FROM selfcheck_log WHERE kind = 'ask' AND tcode IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 10").fetchall()
        unans = cur.execute("SELECT count(*) FROM selfcheck_log WHERE kind = 'ask' AND NOT found").fetchone()[0]
    names = diagnosis_names()
    return {
        "lookups_per_day": [{"day": d, "n": n} for d, n in per_day],
        "top_issues": [{"exercise": e, "rule": r, "name": names.get(r, {"en": r, "de": r}), "n": n} for e, r, n in issues],
        "top_tcodes": [{"tcode": t, "n": n} for t, n in asked],
        "unanswered": int(unans),
    }


def diagnosis_names() -> dict[str, dict[str, str]]:
    try:
        return {r["id"]: r.get("name") or {"en": r["id"], "de": r["id"]} for r in diagnosis.load_rules()["rules"]}
    except diagnosis.RuleError:
        return {}

