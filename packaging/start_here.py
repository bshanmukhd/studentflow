"""Write START_HERE.pdf (two A4 pages) for the release.  uv run --project backend python packaging/start_here.py dist/START_HERE.pdf

Screenshots in packaging/screens show the synthetic sample only, never real students.
"""

from __future__ import annotations

import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

sys.path.insert(0, str(Path(__file__).parents[1] / "backend" / "src"))
from studentflow import __version__  # noqa: E402

SCREENS = Path(__file__).parent / "screens"
ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=18, spaceAfter=2, alignment=0)
H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12.5, spaceBefore=7, spaceAfter=3)
P = ParagraphStyle("p", parent=ss["BodyText"], fontSize=9.5, leading=12.5, spaceAfter=3)
LI = ParagraphStyle("li", parent=P, leftIndent=10, bulletIndent=0, spaceAfter=1.5)
SMALL = ParagraphStyle("small", parent=P, fontSize=8.5, textColor=colors.HexColor("#555555"))


def shot(name: str, width_mm: float) -> Image:
    img = Image(str(SCREENS / name))
    img.drawWidth, img.drawHeight = width_mm * mm, width_mm * mm * img.imageHeight / img.imageWidth
    return img


def li(text: str) -> Paragraph:
    return Paragraph(text, LI, bulletText="•")


def build(out: Path) -> None:
    story = [
        Paragraph(f"StudentFlow {__version__} – start here", H1),
        Paragraph("StudentFlow shows how your students worked through the SAP make-to-order exercise: who is done, who is "
                  "stuck and where, with the SAP documents behind every step. It runs on your computer only, reads from SAP "
                  "and never writes to it.", P),
        Paragraph("1  Start it", H2),
        Paragraph("<b>Windows:</b> unzip <i>StudentFlow-%s-Windows.zip</i>, open the folder <i>StudentFlow</i> and double-click "
                  "<b>StudentFlow.exe</b>. The first time, Windows may say “Windows protected your PC”: click <b>More info</b> → "
                  "<b>Run anyway</b>." % __version__, P),
        Paragraph("<b>Mac (Apple silicon):</b> unzip <i>StudentFlow-%s-macOS-arm64.zip</i>, move <b>StudentFlow.app</b> to "
                  "Applications and double-click it. The first time, macOS says it cannot verify the app: click <b>Done</b>, open "
                  "<b>System Settings → Privacy &amp; Security</b>, scroll down to “StudentFlow was blocked” and click <b>Open Anyway</b>. "
                  "(On older macOS: right-click the app → <b>Open</b> → <b>Open</b>.)" % __version__, P),
        Paragraph("Your browser opens at <b>http://127.0.0.1:8000/course</b>. There is no window of its own: double-clicking again "
                  "just reopens the browser. To stop it, click <b>Quit</b> at the top right. The app is unsigned because it is a "
                  "university prototype; the steps above are the normal way to open such apps.", P),
        Paragraph("2  First run", H2),
        li("<b>Explore offline:</b> on the Course page click <b>Load synthetic sample</b> – three groups of made-up students, "
           "no SAP connection or internet needed."),
        li("<b>Connect to SAP:</b> Data → <b>SAP connections</b> → <b>Add connection</b>. Source “SAP over HTTPS”, the application "
           "server and HTTPS port, client <b>101</b>, your SAP user and password, template <b>Make-to-Order</b>. Save, then "
           "<b>Test connection</b> and <b>Refresh now</b>. The first load takes about a minute."),
        li("The password goes into the Windows Credential Manager or the macOS Keychain, never into a file. Everything StudentFlow "
           "loads stays on this computer."),
        Spacer(1, 4),
        shot("connection.jpg", 150),
        Paragraph("The connection form (Data → SAP connections → Add connection).", SMALL),
        PageBreak(),
        Paragraph("3  A five-minute tour", H2),
        li("<b>Course</b>: each group with its tutorial and project – not started, stuck, complete, complete with issues – and the "
           "most common issue. Click a group for its students, then a student."),
        li("<b>Student</b>: the steps done, the issues found and how to fix them, and the <b>process map</b> of the sales order next "
           "to the material list. Click an activity in the map to see its SAP documents (numbers with the transaction to open "
           "them, e.g. ME23N); click a material to highlight its steps."),
        li("<b>KPIs, Process Map, Variants, Conformance</b> (left menu): the same data across all students."),
        Spacer(1, 3),
        Table([[shot("course.jpg", 112), Paragraph("The course overview: one card per group.", SMALL)],
               [shot("student.jpg", 112), Paragraph("A student's process map; below it the documents of the clicked "
                                                     "activity, right the material list.", SMALL)]],
              colWidths=[116 * mm, 60 * mm], style=TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0)])),
        Paragraph("4  If something doesn't work", H2),
        li("<b>“Cannot reach the SAP system … Port …”</b>: some networks (hotel, guest Wi-Fi) block the SAP port. Try another "
           "network or the university VPN."),
        li("<b>“SAP logon failed”</b>: check user, password and client; edit the connection to enter the password again."),
        li("<b>“No authorization for table …”</b>: the SAP user may not read that table. The rest still works; the page names "
           "what is missing."),
        li("<b>The browser does not open</b>: open <b>http://127.0.0.1:8000/course</b> yourself (if port 8000 was busy: 8001, 8002 …)."),
        li("<b>Anything else</b>: click <b>Copy diagnostics</b> at the top right and paste it into an email to Shanmukh. It contains "
           "versions, connection states and the end of the log – no passwords."),
        Paragraph("Your data and settings are in <i>%LOCALAPPDATA%\\StudentFlow</i> (Windows) or <i>~/Library/Application "
                  "Support/StudentFlow</i> (Mac). A new version keeps them; deleting that folder starts from scratch "
                  "(the saved password stays in the keychain until you delete the connection).", P),
    ]
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm, topMargin=14 * mm, bottomMargin=12 * mm,
                      title=f"StudentFlow {__version__} – start here").build(story)


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "dist/START_HERE.pdf"))
