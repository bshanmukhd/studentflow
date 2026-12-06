"""Knowledge base for the student self-check and the help bot: one YAML file per exercise in config/kb/.

Each entry explains one SAP step: transaction, step-by-step fix, what to enter, how to check it worked, common
mistakes. Entries link to diagnosis issues by rule id (`rules`) or by the step's activity (`activity`, a regex).
Texts may hold placeholders such as {delivery} or {sales_order}; the student's own values fill them in.
"""

from __future__ import annotations

import re
from typing import Any

import pandas as pd
import yaml

from . import config

LANGS = ("en", "de")
_TEXT = ("tcode_name", "prerequisites", "order_hint", "then", "check")
_cache: tuple[Any, dict[str, dict[str, Any]]] | None = None


class KbError(ValueError):
    pass


def kb_dir():
    return config.CONFIG_DIR / "kb"


def _files():
    d = kb_dir()
    return sorted(d.glob("*.yaml")) if d.exists() else []


def load() -> dict[str, dict[str, Any]]:
    """All exercises by id; re-read when a file changes."""
    global _cache
    files = _files()
    stamp = tuple((f.name, f.stat().st_mtime_ns) for f in files)
    if _cache and _cache[0] == stamp:
        return _cache[1]
    out: dict[str, dict[str, Any]] = {}
    for f in files:
        data = parse(f.read_text(encoding="utf-8"), f.name)
        data["file"] = f.name
        out[data["exercise"]["id"]] = data
    _cache = (stamp, out)
    return out


def _bi(v: Any, where: str, required: bool = False) -> None:
    if v is None and not required:
        return
    if not isinstance(v, dict) or not all(isinstance(v.get(lang), str) and v[lang].strip() for lang in LANGS):
        raise KbError(f"{where}: needs both en and de text")


def parse(text: str, name: str = "kb") -> dict[str, Any]:
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise KbError(f"{name}: not valid YAML ({e})") from None
    ex = data.get("exercise")
    if not isinstance(ex, dict) or not ex.get("id") or not ex.get("process"):
        raise KbError(f"{name}: needs exercise.id and exercise.process")
    _bi(ex.get("name"), f"{name}: exercise.name", required=True)
    data.setdefault("entries", [])
    data.setdefault("errors", [])
    seen = set()
    for e in data["entries"]:
        validate_entry(e, f"{name}: entry {e.get('id') if isinstance(e, dict) else e!r}")
        if e["id"] in seen:
            raise KbError(f"{name}: entry id {e['id']} is used twice")
        seen.add(e["id"])
    for e in data["errors"]:
        if not isinstance(e, dict) or not e.get("id") or not e.get("match"):
            raise KbError(f"{name}: every error needs id and match")
        _bi(e.get("cause"), f"{name}: error {e['id']}.cause", required=True)
        _bi(e.get("fix"), f"{name}: error {e['id']}.fix", required=True)
    return data


def validate_entry(e: Any, where: str = "entry") -> None:
    if not isinstance(e, dict) or not re.fullmatch(r"[a-z0-9_]+", str(e.get("id") or "")):
        raise KbError(f"{where}: id must be lower-case letters, digits and _")
    if not e.get("tcode"):
        raise KbError(f"{where}: tcode is required")
    if not e.get("activity") and not e.get("rules"):
        raise KbError(f"{where}: needs activity (regex) or rules to link it to issues")
    if e.get("activity"):
        try:
            re.compile(e["activity"])
        except re.error as err:
            raise KbError(f"{where}: activity is not a valid regex ({err})") from None
    for k in _TEXT:
        _bi(e.get(k), f"{where}.{k}", required=k in ("tcode_name", "check"))
    steps = e.get("steps")
    if not isinstance(steps, dict) or not all(isinstance(steps.get(lang), list) and steps[lang] for lang in LANGS):
        raise KbError(f"{where}.steps: needs a list of steps in en and de")
    for m in e.get("common_mistakes") or []:
        _bi(m, f"{where}.common_mistakes")
    for x in e.get("enter") or []:
        if not isinstance(x, dict) or "value" not in x:
            raise KbError(f"{where}.enter: every line needs field and value")
        _bi(x.get("field"), f"{where}.enter.field", required=True)


# --------------------------------------------------------------------------- lookups


def exercises() -> list[dict[str, Any]]:
    return [{"id": k, "name": v["exercise"]["name"], "process": v["exercise"]["process"]} for k, v in load().items()]


def exercise(ex_id: str) -> dict[str, Any] | None:
    return load().get(ex_id)


def entry_for(ex: dict[str, Any], issue: dict[str, Any]) -> dict[str, Any] | None:
    """The entry for a diagnosis issue: by rule id first, then by the step's activity."""
    for e in ex["entries"]:
        if issue.get("rule") in (e.get("rules") or []):
            return e
    for n in (str(issue.get(k) or "") for k in ("step", "activity")):  # the step the issue is about wins
        for e in ex["entries"]:
            if n and e.get("activity") and re.search(e["activity"], n, re.I):
                return e
    return None


def entry_by_id(ex: dict[str, Any], entry_id: str) -> dict[str, Any] | None:
    return next((e for e in ex["entries"] if e["id"] == entry_id), None)


# --------------------------------------------------------------------------- filling in the student's values

_PH = re.compile(r"\{([a-z_]+)\}")


def fill(text: str, values: dict[str, str]) -> str:
    """{delivery} -> the student's delivery number; unknown placeholders stay visible as ‹delivery›."""
    return _PH.sub(lambda m: values.get(m.group(1)) or f"‹{m.group(1).replace('_', ' ')}›", text)


def render(e: dict[str, Any], values: dict[str, str], lang: str) -> dict[str, Any]:
    """The entry in one language with the student's values filled in."""
    t = lambda v: fill(v[lang], values) if v else None  # noqa: E731
    return {
        "id": e["id"], "tcode": e["tcode"], "tcode_name": t(e.get("tcode_name")),
        "prerequisites": t(e.get("prerequisites")), "order_hint": t(e.get("order_hint")),
        "steps": [fill(s, values) for s in e["steps"][lang]],
        "enter": [{"field": x["field"][lang], "value": fill(str(x["value"]), values)} for x in e.get("enter") or []],
        "then": t(e.get("then")), "check": t(e.get("check")),
        "common_mistakes": [fill(m[lang], values) for m in e.get("common_mistakes") or []],
        "needs_review": bool(e.get("needs_review")),
    }


# --------------------------------------------------------------------------- editing (tutor page)


def _write(ex: dict[str, Any]) -> None:
    p = kb_dir() / ex["file"]
    bk = config.DATA_DIR / "backups"
    bk.mkdir(parents=True, exist_ok=True)
    (bk / f"kb-{p.stem}-{pd.Timestamp.now():%Y%m%d-%H%M%S-%f}.yaml").write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    data = {k: ex[k] for k in ("exercise", "entries", "errors") if k in ex}
    text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=110)
    parse(text, p.name)
    p.write_text(text, encoding="utf-8")


def save_entry(ex_id: str, entry: dict[str, Any], replace_id: str | None = None) -> dict[str, Any]:
    """Add an entry, or replace the one with id `replace_id`. Keeps the old file in data/backups/."""
    ex = exercise(ex_id)
    if not ex:
        raise KeyError(ex_id)
    entry = {k: v for k, v in entry.items() if v not in (None, "", [], {})}
    validate_entry(entry, f"entry {entry.get('id')}")
    entries = list(ex["entries"])
    if replace_id is None:
        if entry_by_id(ex, entry["id"]):
            raise KbError(f"entry id {entry['id']} already exists")
        entries.append(entry)
    else:
        idx = next((i for i, e in enumerate(entries) if e["id"] == replace_id), None)
        if idx is None:
            raise KeyError(replace_id)
        if entry["id"] != replace_id and entry_by_id(ex, entry["id"]):
            raise KbError(f"entry id {entry['id']} already exists")
        entries[idx] = entry
    _write({**ex, "entries": entries})
    return entry
