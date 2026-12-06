"""Rule-based help bot: retrieval from the knowledge base plus fixed answer templates. No LLM, no network.

A question is matched against the entries of the student's exercise by keywords (EN + DE), transaction codes and
fuzzy word matching (typos), with a bonus for entries about the student's own open issues. Pasted SAP messages are
matched against the exercise's error list. No match -> "ask your tutor", and the question is logged (without the
student ID) so the tutor can add an entry.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from . import kb

MIN_SCORE = 2.0
_WORD = re.compile(r"[a-z0-9äöüß]+(?:-[a-z0-9]+)?")
# common words that say nothing about the topic
_STOP = set("""a an the i my me to do does did is are was be how what where when why which can could should would
in on of for with it this that there not no yes and or please help ich ein eine der die das den dem des wie was wo
wann warum kann ich mein meine mit und oder nicht bei im in zu ist sind hilfe bitte geht""".split())


def _words(s: str) -> list[str]:
    return _WORD.findall(s.lower())


def _close(a: str, b: str) -> bool:
    """Same word, allowing a typo in longer words (delivary ~ delivery, warenausgnag ~ warenausgang)."""
    if a == b or (len(a) >= 4 and a.rstrip("s") == b.rstrip("s")):
        return True
    if min(len(a), len(b)) < 5 or abs(len(a) - len(b)) > 2:
        return False
    return SequenceMatcher(None, a, b).ratio() >= 0.8


def _phrase_score(phrase: str, q: str, qwords: list[str]) -> float:
    """2 per word of an exact phrase hit; otherwise the share of the phrase's words found (fuzzily) in the question."""
    pw = [w for w in _words(phrase) if w not in _STOP]
    if not pw:
        return 0.0
    if re.search(r"(?<![a-z0-9])" + re.escape(phrase.lower()) + r"(?![a-z0-9])", q):
        return 2.0 * len(pw)
    hits = sum(1 for w in pw if any(_close(w, x) for x in qwords))
    return 1.5 * hits if hits == len(pw) else 0.5 * hits


def _score(e: dict[str, Any], q: str, qwords: list[str]) -> float:
    s = 0.0
    if e["tcode"].lower() in qwords:
        s += 4
    terms = [str(k) for k in e.get("keywords") or []] + [e["tcode_name"][lang] for lang in kb.LANGS]
    return s + sum(_phrase_score(k, q, qwords) for k in terms)


def _error_hit(err: dict[str, Any], q: str) -> bool:
    return any(str(m).lower() in q for m in err["match"])


def answer(ex: dict[str, Any], question: str, lang: str, values: dict[str, str], context: list[str]) -> dict[str, Any]:
    """`context`: entry ids of the student's open issues (preferred on a tie). Returns a templated answer or 'none'."""
    q = " ".join(question.lower().split())
    qwords = [w for w in _words(q) if w not in _STOP]
    for err in ex.get("errors") or []:
        if _error_hit(err, q):
            return {"kind": "error", "id": err["id"], "tcode": err.get("tcode"),
                    "message": err.get("message"),
                    "cause": kb.fill(err["cause"][lang], values), "fix": kb.fill(err["fix"][lang], values),
                    "needs_review": bool(err.get("needs_review"))}
    if not qwords:
        return {"kind": "none"}
    scored = []
    for e in ex["entries"]:
        s = _score(e, q, qwords)
        if s > 0 and e["id"] in context:
            s += 1.0
        scored.append((s, e["id"] in context, e))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    if not scored or scored[0][0] < MIN_SCORE:
        return {"kind": "none"}
    return entry_answer(scored[0][2], values, lang)


def entry_answer(e: dict[str, Any], values: dict[str, str], lang: str) -> dict[str, Any]:
    """The fixed answer shape: transaction, what to enter, then, check, common mistake."""
    r = kb.render(e, values, lang)
    return {"kind": "entry", "id": e["id"], "tcode": r["tcode"], "tcode_name": r["tcode_name"], "enter": r["enter"],
            "then": r["then"], "check": r["check"], "common_mistake": (r["common_mistakes"] or [None])[0],
            "needs_review": r["needs_review"]}
