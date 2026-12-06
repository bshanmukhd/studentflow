"""PDF reports (reportlab, generated locally): the student report for tutoring and the cohort overview.

Built-in PDF fonts only cover Latin-1, so a few symbols (arrows, ≥) are written as ASCII.
"""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

from .diagnosis import fmt_duration
from .students import SEV_TEXT, STATE_TEXT, STATUS_TEXT

INK = colors.HexColor("#1f2a37")
MUTED = colors.HexColor("#5d6b7c")
LINE = colors.HexColor("#d9dee5")
SOFT = colors.HexColor("#f3f5f8")
ACCENT = colors.HexColor("#1f6f66")
TONE = {  # status colours, always with a text label next to them
    "ok": (colors.HexColor("#e6f4ea"), colors.HexColor("#1e7b3c")),
    "warn": (colors.HexColor("#fdf3dc"), colors.HexColor("#8a5a00")),
    "bad": (colors.HexColor("#fbe7e6"), colors.HexColor("#b3261e")),
    "none": (colors.HexColor("#eef1f5"), colors.HexColor("#4b5563")),
}
STATUS_TONE = {"complete": "ok", "complete_issues": "warn", "incomplete": "bad", "not_started": "none"}
STATE_TONE = {"done": "ok", "missing": "bad", "not_reached": "none", "wrong_order": "warn", "repeated": "warn", "reversed": "warn", "not_started": "none"}
SEV_TONE = {"high": "bad", "medium": "warn", "low": "none"}
STATE_MARK = {"done": "OK", "missing": "X", "not_reached": "-", "wrong_order": "!", "repeated": "!", "reversed": "!", "not_started": " "}

T = {
    "en": {
        "student_title": "Student report", "dataset": "Dataset", "case": "Case", "status": "Status", "generated": "Created",
        "diagnosis": "Diagnosis", "no_issues": "No problems found.", "fix": "Fix", "tcode": "Transaction",
        "checklist": "Steps", "step": "Step", "state": "State", "when": "Time", "user": "SAP user", "document": "Document",
        "compare": "Compared with the cohort", "measure": "Measure", "student": "Student", "median": "Cohort median",
        "range": "Middle half (P25-P75)", "throughput": "Throughput time", "events": "Number of events",
        "position": "Position", "faster": "faster than {p} of the cohort", "fewer": "fewer than {p} of the cohort",
        "events_title": "All events", "nr": "#", "activity": "Activity", "deviation": "Deviation", "attempts": "Attempts",
        "cohort_title": "Cohort overview", "students": "Students", "done": "Steps done", "issues": "Issues H/M/L",
        "top": "Main issue", "last": "Last activity", "page": "Page", "source_model": "Expected steps come from the target model.",
        "source_freq": "Expected steps are the most frequent steps (no target model).", "local": "Generated locally by StudentFlow.",
        "legend": "OK done   X missing   - not reached   ! wrong order / repeated / reversed",
    },
    "de": {
        "student_title": "Bericht für Studierende", "dataset": "Datensatz", "case": "Fall", "status": "Status", "generated": "Erstellt",
        "diagnosis": "Diagnose", "no_issues": "Keine Probleme gefunden.", "fix": "Lösung", "tcode": "Transaktion",
        "checklist": "Schritte", "step": "Schritt", "state": "Status", "when": "Zeit", "user": "SAP-Benutzer", "document": "Beleg",
        "compare": "Vergleich mit der Kohorte", "measure": "Kennzahl", "student": "Studierende/r", "median": "Median der Kohorte",
        "range": "Mittlere Hälfte (P25-P75)", "throughput": "Durchlaufzeit", "events": "Anzahl Ereignisse",
        "position": "Einordnung", "faster": "schneller als {p} der Kohorte", "fewer": "weniger als {p} der Kohorte",
        "events_title": "Alle Ereignisse", "nr": "Nr.", "activity": "Aktivität", "deviation": "Abweichung", "attempts": "Versuche",
        "cohort_title": "Kohortenübersicht", "students": "Studierende", "done": "Schritte erledigt", "issues": "Probleme H/M/N",
        "top": "Hauptproblem", "last": "Letzte Aktivität", "page": "Seite", "source_model": "Die erwarteten Schritte stammen aus dem Soll-Modell.",
        "source_freq": "Erwartete Schritte = häufigste Schritte (kein Soll-Modell).", "local": "Lokal erstellt mit StudentFlow.",
        "legend": "OK erledigt   X fehlt   - nicht erreicht   ! falsche Reihenfolge / wiederholt / storniert",
    },
}
DEV_TEXT = {
    "en": {"missing": "missing", "wrong_order": "wrong order", "extra": "extra step", "reversal": "reversal"},
    "de": {"missing": "fehlt", "wrong_order": "falsche Reihenfolge", "extra": "zusätzlich", "reversal": "Storno"},
}

_ASCII = str.maketrans({"→": "->", "←": "<-", "≥": ">=", "≤": "<=", "≠": "!=", "✓": "OK", "✗": "X", "–": "-", "—": "-", "…": "...", "−": "-"})


def _s(v: Any) -> str:
    return escape("" if v is None else str(v).translate(_ASCII))


def _styles():
    ss = getSampleStyleSheet()
    base = ParagraphStyle("b", parent=ss["Normal"], fontName="Helvetica", fontSize=9, leading=12, textColor=INK, alignment=TA_LEFT)
    return {
        "h1": ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=17, leading=21, spaceAfter=2),
        "h2": ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=11.5, leading=15, spaceBefore=10, spaceAfter=5),
        "b": base,
        "sm": ParagraphStyle("sm", parent=base, fontSize=8, leading=10, textColor=MUTED),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8.2, leading=10.4),
        "bold": ParagraphStyle("bold", parent=base, fontName="Helvetica-Bold"),
    }


def _ts(iso: str | None, lang: str) -> str:
    if not iso:
        return ""
    t = pd.Timestamp(iso)
    return t.strftime("%d.%m.%Y %H:%M") if lang == "de" else t.strftime("%d %b %Y %H:%M")


def _pct(x: float | None, lang: str) -> str:
    if x is None:
        return ""
    s = f"{x * 100:.0f} %"
    return s


def _pill(text: str, tone: str, st) -> Table:
    bg, fg = TONE[tone]
    p = Paragraph(f'<font color="{fg.hexval()}"><b>{_s(text)}</b></font>', st["cell"])
    t = Table([[p]], style=[("BACKGROUND", (0, 0), (-1, -1), bg), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                            ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)])
    return t


def _table(rows: list[list[Any]], widths: list[float], header: bool = True, zebra: bool = True) -> Table:
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), SOFT), ("TEXTCOLOR", (0, 0), (-1, 0), MUTED)]
    if zebra:
        style += [("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fafbfc")])]
    t.setStyle(TableStyle(style))
    return t


def _footer(title: str, lang: str):
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(doc.leftMargin, 10 * mm, f"StudentFlow · {title.translate(_ASCII)} · {T[lang]['local']}")
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 10 * mm, f"{T[lang]['page']} {doc.page}")
        canvas.restoreState()
    return draw


# --------------------------------------------------------------------------- student report

def student_report(r: dict[str, Any], ds: dict[str, Any], lang: str = "en") -> bytes:
    lang = "de" if lang == "de" else "en"
    L = T[lang]
    st = _styles()
    buf = io.BytesIO()
    title = f"{L['student_title']}: {r['student']}"
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=15 * mm, bottomMargin=17 * mm, title=title, author="StudentFlow")
    W = doc.width
    out: list[Any] = [Paragraph(_s(title), st["h1"])]
    meta = f"{L['dataset']}: {_s(ds['name'])} · {L['case']}: {_s(r.get('main_case') or '-')} · {L['generated']}: {_s(_ts(datetime.now().isoformat(), lang))}"
    out.append(Paragraph(meta, st["sm"]))
    out.append(Spacer(1, 5))
    status = r["status"]
    head = [[Paragraph(f"<b>{L['status']}</b>", st["b"]), _pill(STATUS_TEXT[lang][status], STATUS_TONE[status], st)]]
    if len(r.get("cases") or []) > 1:
        head.append([Paragraph(f"<b>{L['attempts']}</b>", st["b"]),
                     Paragraph(", ".join(f"{_s(c['case_id'])} ({_s(STATUS_TEXT[lang][c['status']])})" for c in r["cases"]), st["cell"])])
    out.append(Table(head, colWidths=[30 * mm, W - 30 * mm], hAlign="LEFT",
                     style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 2)]))
    if status == "not_started":
        doc.build(out, onFirstPage=_footer(title, lang), onLaterPages=_footer(title, lang))
        return buf.getvalue()

    # diagnosis
    out.append(Paragraph(L["diagnosis"], st["h2"]))
    if not r["issues"]:
        out.append(Paragraph(_s(L["no_issues"]), st["b"]))
    else:
        rows = []
        for i in r["issues"]:
            fix = (i.get("fix") or {}).get(lang) if i.get("fix") else None
            txt = f"<b>{_s(i['message'][lang])}</b>"
            if fix:
                txt += f"<br/><font color='{MUTED.hexval()}'>{L['fix']}: {_s(fix)}</font>"
            rows.append([_pill(SEV_TEXT[lang][i["severity"]], SEV_TONE[i["severity"]], st), Paragraph(txt, st["cell"]),
                         Paragraph(f"<b>{_s(i['tcode'])}</b>" if i.get("tcode") else "", st["cell"])])
        t = _table([[Paragraph("", st["sm"]), Paragraph(L["diagnosis"], st["sm"]), Paragraph(L["tcode"], st["sm"])], *rows], [20 * mm, W - 44 * mm, 24 * mm])
        out.append(t)

    # checklist
    out.append(Paragraph(L["checklist"], st["h2"]))
    rows = [[Paragraph(x, st["sm"]) for x in (L["step"], L["state"], L["when"], L["user"], L["document"])]]
    for s in r["checklist"]:
        e = s["events"][0] if s["events"] else {}
        cnt = f" ({s['count']}x)" if s["count"] > 1 else ""
        rows.append([Paragraph(_s(s["label"]) + cnt, st["cell"]), _pill(STATE_TEXT[lang][s["state"]], STATE_TONE.get(s["state"], "none"), st),
                     Paragraph(_s(_ts(e.get("ts"), lang)), st["cell"]), Paragraph(_s(e.get("resource")), st["cell"]),
                     Paragraph(_s(e.get("document_number")), st["cell"])])
    out.append(_table(rows, [W * 0.36, W * 0.17, W * 0.17, W * 0.13, W * 0.17]))
    out.append(Paragraph(_s(L["source_model"] if r.get("source") == "model" else L["source_freq"]), st["sm"]))

    # comparison
    cmp = r.get("compare") or {}
    rows = [[Paragraph(x, st["sm"]) for x in (L["measure"], L["student"], L["median"], L["range"], L["position"])]]
    for key, fmt, word in (("throughput", lambda v: fmt_duration(v), "faster"), ("events", lambda v: f"{v:.0f}", "fewer")):
        c = cmp.get(key) or {}
        if not c.get("n") or c.get("value") is None:
            continue
        pos = L[word].format(p=_pct(c.get("above"), lang))
        rows.append([Paragraph(L[key], st["cell"]), Paragraph(f"<b>{_s(fmt(c['value']))}</b>", st["cell"]), Paragraph(_s(fmt(c["median"])), st["cell"]),
                     Paragraph(_s(f"{fmt(c['p25'])} - {fmt(c['p75'])}"), st["cell"]), Paragraph(_s(pos), st["cell"])])
    if len(rows) > 1:
        out.append(KeepTogether([Paragraph(L["compare"], st["h2"]), _table(rows, [W * 0.2, W * 0.15, W * 0.17, W * 0.22, W * 0.26])]))

    # events
    out.append(Paragraph(L["events_title"], st["h2"]))
    rows = [[Paragraph(x, st["sm"]) for x in (L["nr"], L["activity"], L["when"], L["user"], L["document"], L["deviation"])]]
    for e in r["events"]:
        dev = DEV_TEXT[lang].get(e.get("dev") or "", e.get("dev") or "")
        rows.append([Paragraph(str(e["event_idx"] + 1), st["cell"]), Paragraph(_s(e["activity"]), st["cell"]), Paragraph(_s(_ts(e["ts"], lang)), st["cell"]),
                     Paragraph(_s(e.get("resource")), st["cell"]), Paragraph(_s(e.get("document_number")), st["cell"]),
                     _pill(dev, "warn" if e.get("dev") != "missing" else "bad", st) if dev else Paragraph("", st["cell"])])
    out.append(_table(rows, [W * 0.06, W * 0.34, W * 0.17, W * 0.12, W * 0.16, W * 0.15]))
    doc.build(out, onFirstPage=_footer(title, lang), onLaterPages=_footer(title, lang))
    return buf.getvalue()


# --------------------------------------------------------------------------- cohort overview

def cohort_report(co: dict[str, Any], ds: dict[str, Any], lang: str = "en") -> bytes:
    lang = "de" if lang == "de" else "en"
    L = T[lang]
    st = _styles()
    buf = io.BytesIO()
    title = f"{L['cohort_title']}: {ds['name']}"
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=13 * mm, bottomMargin=16 * mm, title=title, author="StudentFlow")
    W = doc.width
    out: list[Any] = [Paragraph(_s(title), st["h1"]), Paragraph(f"{L['generated']}: {_s(_ts(datetime.now().isoformat(), lang))}", st["sm"]), Spacer(1, 6)]
    counts = co.get("status_counts", {})
    summary = [[_pill(f"{STATUS_TEXT[lang][k]}: {counts.get(k, 0)}", STATUS_TONE[k], st) for k in ("complete", "complete_issues", "incomplete", "not_started") if counts.get(k)]]
    if summary[0]:
        out.append(Table(summary, hAlign="LEFT", style=[("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 6)]))
        out.append(Spacer(1, 6))

    steps = co["steps"]
    # students x steps matrix with letters (no colour-only information)
    n_steps = len(steps)
    fixed = [W * 0.11, W * 0.11, W * 0.06, W * 0.07]
    step_w = max(7 * mm, min(14 * mm, (W * 0.37) / max(n_steps, 1)))
    top_w = W - sum(fixed) - step_w * n_steps
    hdr = [Paragraph(x, st["sm"]) for x in (L["student"], L["status"], L["done"], L["issues"])]
    hdr += [Paragraph(f"{i + 1}", st["sm"]) for i in range(n_steps)]
    hdr.append(Paragraph(L["top"], st["sm"]))
    rows = [hdr]
    cell_styles = []
    for ri, s in enumerate(sorted(co["students"], key=lambda x: x["student"]), start=1):
        iss = s["issues"]
        row = [Paragraph(f"<b>{_s(s['student'])}</b>", st["cell"]), _pill(STATUS_TEXT[lang][s["status"]], STATUS_TONE[s["status"]], st),
               Paragraph(_pct(s.get("pct_done"), lang), st["cell"]), Paragraph(f"{iss.get('high', 0)}/{iss.get('medium', 0)}/{iss.get('low', 0)}", st["cell"])]
        for ci, state in enumerate(s["cells"]):
            bg, fg = TONE[STATE_TONE.get(state, "none")]
            row.append(Paragraph(f'<font color="{fg.hexval()}"><b>{STATE_MARK.get(state, "?")}</b></font>', st["cell"]))
            cell_styles.append(("BACKGROUND", (4 + ci, ri), (4 + ci, ri), bg))
        top = (s.get("top_issue") or {}).get(lang) if isinstance(s.get("top_issue"), dict) else s.get("top_issue")
        row.append(Paragraph(_s(top), st["cell"]))
        rows.append(row)
    t = _table(rows, [*fixed, *([step_w] * n_steps), top_w], zebra=False)
    t.setStyle(TableStyle(cell_styles + [("ALIGN", (4, 0), (3 + n_steps, -1), "CENTER")]))
    out.append(t)
    out.append(Spacer(1, 4))
    out.append(Paragraph(_s(L["legend"]), st["sm"]))
    keyrows = [[Paragraph(f"<b>{i + 1}</b>", st["cell"]), Paragraph(_s(s["label"]), st["cell"])] for i, s in enumerate(steps)]
    half = (len(keyrows) + 1) // 2
    left, right = keyrows[:half], keyrows[half:]
    right += [[Paragraph("", st["cell"]), Paragraph("", st["cell"])]] * (len(left) - len(right))
    out.append(KeepTogether([Paragraph(L["step"], st["h2"]),
                             Table([a + b for a, b in zip(left, right)], colWidths=[8 * mm, W / 2 - 8 * mm, 8 * mm, W / 2 - 8 * mm], hAlign="LEFT",
                                   style=[("LEFTPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)])]))
    doc.build(out, onFirstPage=_footer(title, lang), onLaterPages=_footer(title, lang))
    return buf.getvalue()
