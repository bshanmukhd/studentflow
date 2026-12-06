"""Real-world SAP export formats: list-display Excel files with field labels, exports without MATDOC / entry times.

The fixtures are built here; only the last test reads the course's real PP export, and it is skipped when that is
not on this machine.
"""

import glob
import tempfile
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from studentflow import pipeline, rawsets
from studentflow.ingest.readers import read_table

from test_pipeline import _sample_frames

REAL_PP = Path.home() / "Documents" / "CIDP" / "m2s table" / "CIDP-PP"
REAL_PP_REF = Path.home() / "Downloads" / "_CEL_PP_ACTIVITIES.csv"


def _list_display(path: Path, header: list[str], rows: list[list[str]]) -> Path:
    """An Excel file like SE16 → 'Dynamic List Display' → Excel: title row, blank rows, padded cells."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([])
    ws.append(["11/05/2026" + " " * 40 + "Dynamic List Display"])
    ws.append([])
    ws.append([])
    ws.append([""] + [" " + h + " " * 5 for h in header])
    ws.append([])
    for r in rows:
        ws.append([""] + ["   " + v for v in r])
    wb.save(path)
    return path


def test_reader_finds_header_below_title(tmp_path):
    p = _list_display(tmp_path / "AUFK_OrderMasterData.xlsx", ["Order", "Type", "Cat", "Order", "Entered By", "Created On"],
                      [["1000000", "PP01", "10", "", "LEARN-713", "11/29/2023"], ["1000001", "PP01", "10", "", "LEARN-706", "11/30/2023"]])
    df = read_table(p)
    assert list(df.columns) == ["Order", "Type", "Cat", "Order#2", "Entered By", "Created On"]
    assert df.iloc[0]["Entered By"] == "LEARN-713" and len(df) == 2


def test_plain_files_are_unchanged(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("case_id;activity;timestamp\n1;A;2024-01-01 10:00:00\n", encoding="utf-8")
    assert list(read_table(p).columns) == ["case_id", "activity", "timestamp"]


def test_labels_become_technical_names_on_import(tmp_path):
    p = _list_display(tmp_path / "AUFK_OrderMasterData.xlsx", ["Order", "Type", "Cat", "Order", "Entered By", "Created On", "TimCreated"],
                      [["1000000", "PP01", "10", "", "LEARN-713", "11/29/2023", "13:08:55"]])
    r = rawsets.add_files(None, [(p.name, p)], tmp_path)
    t = next(x for x in r["tables"] if x["name"] == "AUFK")
    assert t["columns"] == ["AUFNR", "AUART", "AUTYP", "REFNR", "ERNAM", "ERDAT", "ERFZEIT"]
    assert t["labels_mapped"] == 7


def test_label_matching_is_case_sensitive(tmp_path):
    # RESB has "Mvt" (movement allowed) and "MvT" (movement type)
    p = _list_display(tmp_path / "RESB_Reservations.xlsx", ["Reserv.no.", "Itm", "Mvt", "MvT"], [["21", "1", "X", "261"]])
    r = rawsets.add_files(None, [(p.name, p)], tmp_path)
    cols = next(x for x in r["tables"] if x["name"] == "RESB")["columns"]
    assert cols == ["RSNUM", "RSPOS", "MVT", "BWART"]


def _as_course_export(F: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """The synthetic MTS tables reshaped like the course's PP export: MSEG + BKPF instead of MATDOC,
    AFRU without entry time, JCDS without release changes (release date only in AFKO)."""
    F = {k: v.copy() for k, v in F.items()}
    md = F.pop("MATDOC")
    F["MSEG"] = md.drop(columns=["CPUDT", "CPUTM", "USNAM"])
    F["BKPF"] = pd.DataFrame({"AWKEY": md["MBLNR"] + md["MJAHR"], "BUDAT": md["CPUDT"], "USNAM": md["USNAM"]}).drop_duplicates("AWKEY")
    F["AFRU"] = F["AFRU"].drop(columns=["ERZET"])
    F["JCDS"] = F["JCDS"][F["JCDS"]["STAT"] != "I0002"]
    return F


def test_mts_template_handles_exports_without_matdoc_and_times():
    full = pipeline.run(pipeline.get_template("mts"), _sample_frames("mts"))["log"]
    res = pipeline.run(pipeline.get_template("mts"), _as_course_export(_sample_frames("mts")))
    log = res["log"]
    assert set(log["case_id"]) == set(full["case_id"])
    # same events per activity (goods movements: one per material document)
    def count(df, a):
        return int((df["activity"] == a).sum())
    for a in ("Create Production Order", "Release Production Order", "Goods Receipt Production Order"):
        assert count(log, a) == count(full, a), a
    assert count(log, "Goods Issue for Production") == full.loc[full.activity == "Goods Issue for Production", "document_number"].nunique()
    # the release comes from AFKO, dated but without time, and flagged
    rel = log[log.activity == "Release Production Order"]
    assert (rel["date_only"] == "yes").all() and (rel["timestamp"].dt.strftime("%H:%M:%S") == "23:59:54").all()
    # confirmations keep their dates; the fixed time is flagged
    conf = log[log.activity.str.startswith("Confirm Operation")]
    assert (conf["date_only"] == "yes").all()
    # no warning about MATDOC (MSEG replaces it), one about the missing time column
    w = " ".join(res["report"]["warnings"])
    assert "MATDOC" not in w and "ERZET" in w
    # every case still starts with its creation
    assert (log.sort_values(["case_id", "timestamp"]).groupby("case_id").activity.first() == "Create Production Order").all()


def test_fallback_only_fills_gaps():
    F = _sample_frames("mts")
    F["AFKO"] = F["AFKO"].copy()
    res = pipeline.run(pipeline.get_template("mts"), F)
    steps = [s for s in res["report"]["steps"] if s.get("fallback_for") == "Release Production Order"]
    assert steps and steps[0]["events"] == 0  # JCDS has every release, so AFKO adds nothing


def test_unless_case_has_must_refer_to_an_earlier_activity():
    t = pipeline.get_template("mts")
    t = {**t, "events": [{**t["events"][2]}] + t["events"]}  # the AFKO fallback first
    with pytest.raises(pipeline.TemplateError, match="unless_case_has"):
        pipeline.validate(t)


@pytest.mark.skipif(not (REAL_PP.exists() and REAL_PP_REF.exists()), reason="course PP export not on this machine")
def test_real_course_pp_export():
    files = [(Path(p).name, Path(p)) for p in glob.glob(str(REAL_PP / "*.xlsx"))]
    r = rawsets.add_files(None, files, Path(tempfile.mkdtemp()))
    res = pipeline.run(pipeline.get_template("mts"), rawsets.frames(r["id"]))
    log = res["log"]
    ref = pd.read_csv(REAL_PP_REF, dtype=str)
    ref["AUFNR"] = ref["AUFNR"].str.lstrip("0")
    both = set(log.case_id) & set(ref.AUFNR)
    # structural checks only, so a fresh export of the same course still passes
    assert len(both) >= 0.9 * len(set(log.case_id))
    # orders only here are the instructor's; orders only in the reference are not production orders (PM/SM/PS)
    assert len(set(log[~log.case_id.isin(both)].student)) <= 1  # only the instructor
    # creation times are identical to the reference log
    mine = log[log.activity == "Create Production Order"].set_index("case_id").timestamp.dt.strftime("%Y-%m-%d %H:%M:%S")
    theirs = ref[ref.ACTIVITY_EN == "Create Production Order"].set_index("AUFNR").EVENTTIME
    assert (mine[sorted(both)] == theirs[sorted(both)]).all()
    # confirmations: all of the reference's, except same-day automatic ones that are identical and merge
    conf = log[log.activity.str.startswith("Confirm") & log.case_id.isin(both)]
    n_ref = int((ref.ACTIVITY_EN.str.startswith("Confirm") & ref.AUFNR.isin(both)).sum())
    assert 0.98 * n_ref <= len(conf) <= n_ref
    # unlike the reference (whose goods movements are dated a day early), every case starts with its creation
    first = log.sort_values(["case_id", "timestamp"]).groupby("case_id").activity.first()
    assert (first == "Create Production Order").all()
