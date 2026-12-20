"""Course view: groups, runs, attempts, BOM roles, statuses, discovery (synthetic three-group client)."""

import copy

import pandas as pd
import pytest

from studentflow import course
from studentflow.samples import course as synth

NOW = pd.Timestamp("2026-12-10 12:00")


def _cfg(**confirmed):
    cfg = course.normalize({"stuck_days": 7, "groups": [
        {"id": "bpro", "name": "BPRO", "user_pattern": "^BPRO-(?P<sid>[A-Z0-9]{2})$",
         "runs": {"tutorial": {"material_pattern": "^BP-[A-Z0-9]+-(?P<sid>[A-Z0-9]{2})$"},
                  "project": {"material_pattern": "^BPA-[A-Z0-9]+-(?P<sid>[A-Z0-9]{2})$"}},
         "roster": [", ".join(synth.roster()["bpro"])]},
        {"id": "gpro", "name": "GPRO", "user_pattern": "^GPRO-(?P<sid>[A-Z0-9]{2})$", "runs": {}},
        {"id": "cae", "name": "CAE", "user_pattern": "^CAE-(?P<sid>[A-Z0-9]{2})$", "runs": {}},
    ]})
    for gid, runs in confirmed.items():
        for run, prefix in runs.items():
            next(g for g in cfg["groups"] if g["id"] == gid)["runs"][run]["material_pattern"] = course.suggested_pattern(prefix)
    return cfg


@pytest.fixture(scope="module")
def tables():
    return synth.tables(NOW)


@pytest.fixture(scope="module")
def result(tables):
    return course.analyse(tables, _cfg(), now=NOW)


def _status(res, user, run):
    return res["students"][user]["runs"][run]["status"]


def test_patterns_capture_the_student_number():
    assert course.sid_of("^BPRO-(?P<sid>[A-Z0-9]{2})$", "BPRO-07") == "07"
    assert course.sid_of("^BPRO-(?P<sid>[A-Z0-9]{2})$", "GPRO-07") is None
    assert course.sid_of("^BP-[A-Z0-9]+-(?P<sid>[A-Z0-9]{2})$", "BPA-MBIKE-07") is None  # project, not tutorial
    assert course.sid_of(course.suggested_pattern("BP-"), "BP-ENGINE-07") == "07"
    assert course.prefix_of("GPA-EBIKE-03") == "GPA-"


def test_config_rejects_patterns_without_a_student_number():
    with pytest.raises(ValueError, match="sid"):
        course.normalize({"groups": [{"id": "x", "user_pattern": "^X-[0-9]{2}$"}]})
    with pytest.raises(ValueError, match="regular expression"):
        course.normalize({"groups": [{"id": "x", "user_pattern": "^X-(?P<sid>[0-9]{2}$"}]})


def test_roster_lines_with_labels_and_ranges():
    r = course.parse_roster(["user,label\nBPRO-01,Anna\nBPRO-03..04", "CAE-01"])
    assert r == {"BPRO-01": "Anna", "BPRO-03": None, "BPRO-04": None, "CAE-01": None}


def test_material_roles_come_from_the_bom_not_the_names():
    boms = {"X-TOP-01": ["X-A-01", "X-B-01"], "X-A-01": ["X-C-01"], "X-C-01": ["X-D-01"]}
    roles = {n["material"]: (n["role"], n["level"]) for n in course.explode("X-TOP-01", boms, {"X-B-01": "F"})}
    assert roles == {"X-TOP-01": ("finished", 0), "X-A-01": ("assembly", 1), "X-C-01": ("assembly", 2),
                     "X-D-01": ("purchased", 3), "X-B-01": ("purchased", 1)}
    # MARC.BESKZ = E makes a part without its own BOM in-house
    assert course.explode("T", {"T": ["P"]}, {"P": "E"})[1]["role"] == "assembly"


def test_every_bpro_student_has_the_expected_status(result):
    for user, scen in synth.PLAN["BPRO"]["students"].items():
        for run, sc in zip(("tutorial", "project"), scen, strict=True):
            assert _status(result, user, run) == synth.expected_status(sc), (user, run, sc)
    for user in synth.PLAN["BPRO"]["roster_only"]:
        assert _status(result, user, "tutorial") == _status(result, user, "project") == "not_started"


def test_progress_and_next_step(result):
    p = result["students"]["BPRO-02"]["runs"]["project"]
    assert (p["status"], p["done"], p["total"], p["next"]) == ("in_progress", 7, len(course.STEPS), "gi_prod")
    stuck = result["students"]["BPRO-06"]["runs"]["tutorial"]
    assert stuck["status"] == "stuck" and stuck["done"] == 4


def test_stuck_depends_on_the_configured_days(tables):
    cfg = _cfg()
    cfg["stuck_days"] = 30
    res = course.analyse(tables, cfg, now=NOW)
    assert _status(res, "BPRO-06", "tutorial") == "in_progress"


def test_repeated_attempts_keep_the_latest_as_current(result):
    att = result["attempts"][("BPRO-02", "tutorial")]
    assert len(att) == 2 and [a["current"] for a in att] == [False, True]
    assert att[0]["done"] == 3 and att[1]["status"] == "complete"
    assert result["students"]["BPRO-02"]["runs"]["tutorial"]["attempts"] == 2


def test_extra_bom_level_needs_all_production_orders(result):
    a = result["attempts"][("BPRO-07", "project")][-1]
    assert [n["role"] for n in a["tree"]].count("assembly") == 2  # gear set and shaft
    prod = next(s for s in a["steps"] if s["id"] == "prod")
    assert prod["state"] == "done" and prod["n"] == 3


def test_issue_kinds(result):
    kinds = lambda u, r: {i["kind"] for i in result["attempts"][(u, r)][-1]["issues"]}
    assert kinds("BPRO-03", "project") == {"reversed"}
    assert kinds("BPRO-07", "tutorial") == {"cancelled"}
    assert kinds("BPRO-08", "tutorial") == {"mismatch"}


def test_creator_suffix_mismatch_is_flagged_not_reassigned(result):
    m = result["discovery"]["mismatches"]
    assert [(x["user"], x["material"]) for x in m] == [("BPRO-08", "BP-MBIKE-99")]
    assert "BPRO-99" not in result["students"]


def test_unconfirmed_groups_are_not_analysed_and_discovery_suggests_prefixes(result):
    g = next(g for g in result["groups"] if g["id"] == "gpro")
    assert g["runs"]["tutorial"] == {"confirmed": False}
    assert {s["runs"]["tutorial"]["status"] for s in g["students"]} == {"unconfirmed"}
    d = next(g for g in result["discovery"]["groups"] if g["id"] == "gpro")
    sugg = {r["prefix"]: r["suggested"] for r in d["prefixes"]}
    assert sugg == {"GP-": "tutorial", "GPA-": "project"}
    assert [u["prefix"] for u in result["discovery"]["unknown_users"]] == ["TMP-"]


def test_confirming_prefixes_makes_the_group_appear(tables):
    res = course.analyse(tables, _cfg(gpro={"tutorial": "GP-", "project": "GPA-"}), now=NOW)
    for user, scen in synth.PLAN["GPRO"]["students"].items():
        for run, sc in zip(("tutorial", "project"), scen, strict=True):
            assert _status(res, user, run) == synth.expected_status(sc), (user, run, sc)


def test_overview_counts_match_the_plan(tables):
    cfg = _cfg(gpro={"tutorial": "GP-", "project": "GPA-"}, cae={"tutorial": "CA-", "project": "CAA-"})
    for g in cfg["groups"]:
        g["roster"] = [", ".join(synth.roster()[g["id"]])]
    res = course.analyse(tables, cfg, now=NOW)
    for g in res["groups"]:
        plan = synth.PLAN[g["name"]]
        for i, run in enumerate(("tutorial", "project")):
            want = {s: 0 for s in course.STATUSES}
            for scen in plan["students"].values():
                want[synth.expected_status(scen[i])] += 1
            want["not_started"] += len(plan["roster_only"])
            assert g["runs"][run]["counts"] == want, (g["id"], run)


def test_confirm_saves_the_pattern(monkeypatch, tmp_path):
    from studentflow import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    cfg = course.confirm(copy.deepcopy(_cfg()), "cae", "tutorial", "CA-")
    assert course.load_config()["groups"][2]["runs"]["tutorial"]["material_pattern"] == course.suggested_pattern("CA-")
    assert cfg["groups"][2]["runs"]["project"]["material_pattern"] is None


def test_analysis_is_fast(tables):
    import time

    t = time.time()
    course.analyse(tables, _cfg(), now=NOW)
    assert time.time() - t < 3


def test_api_end_to_end(client, monkeypatch, tmp_path):
    """Sample source -> overview (all groups confirmed by the default config) -> confirming again keeps it -> student page."""
    from studentflow import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    assert client.post("/api/course/sample").status_code == 200
    assert [s["id"] for s in client.get("/api/course/sources").json()] == ["course_sample"]
    ov = client.get("/api/course", params={"source": "course_sample"}).json()
    bpro = next(g for g in ov["groups"] if g["id"] == "bpro")
    assert len(bpro["students"]) == 14  # 12 with data + 2 roster students
    assert bpro["runs"]["project"]["counts"]["not_started"] == 5
    gpro = next(g for g in ov["groups"] if g["id"] == "gpro")
    assert gpro["runs"]["tutorial"]["confirmed"] is True
    for run, prefix in (("tutorial", "GP-"), ("project", "GPA-")):
        assert client.post("/api/course/confirm", json={"group": "gpro", "run": run, "prefix": prefix}).status_code == 200
    ov = client.get("/api/course", params={"source": "course_sample"}).json()
    gpro = next(g for g in ov["groups"] if g["id"] == "gpro")
    assert gpro["runs"]["tutorial"]["counts"]["complete"] == 2
    st = client.get("/api/course/student/BPRO-02", params={"source": "course_sample"}).json()
    assert [a["current"] for a in st["runs"]["tutorial"]["attempts"]] == [True, False]
    assert st["runs"]["project"]["summary"]["status"] == "in_progress"
    assert client.get("/api/course/student/NOPE", params={"source": "course_sample"}).status_code == 404
    bad = {"groups": [{"id": "x", "user_pattern": "^X-[0-9]+$"}]}
    assert client.put("/api/course/config", json=bad).status_code == 422
