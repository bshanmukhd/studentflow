"""Course view of the make-to-order client: groups, runs (tutorial / project), attempts and a status per student.

Works on the raw SAP tables (a live connection's or a sample's), not on an event log:
- group = the user ID pattern (BPRO-##, GPRO-##, CAA-##); the student is the creator of the documents
- run = the material number pattern of the sold material; unconfirmed runs are not analysed
- attempt = one sales order; the latest is the current one
- material roles come from the BOM (MAST/STPO) and MARC.BESKZ, never from material names
- documents without a reference to the sales order are assigned by student, material and time window (from this
  sales order until the student's next one in the same run)
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

import pandas as pd
import yaml

from . import config, ordermap, panels, products
from .pipeline import parse_dates, parse_times
from .students import roster as expand_roster

SYS_TZ = "Europe/Berlin"
RUNS = ("tutorial", "project")
STATUSES = ("not_started", "master_data", "in_progress", "stuck", "complete", "complete_issues")
# observable steps of the U03 make-to-order flow (release, planned order conversion and source assignment are not in
# the loaded tables), with the transaction a student uses for each
STEPS = [
    ("so", "Create sales order", "Kundenauftrag anlegen", "VA01"),
    ("mrp", "Run MRP", "Bedarfsplanung durchführen", "MD01N / MD02"),
    ("pr", "Purchase requisitions for all purchased parts", "Bestellanforderungen für alle Kaufteile", "ME51N / MD04"),
    ("po", "Purchase orders for all purchased parts", "Bestellungen für alle Kaufteile", "ME21N / ME59N"),
    ("gr_po", "Goods receipt for the purchase orders", "Wareneingang zu den Bestellungen", "MIGO"),
    ("prod", "Production orders for all in-house assemblies", "Fertigungsaufträge für alle Eigenfertigungsteile", "CO40 / CO01"),
    ("confirm", "Final confirmation of all production orders", "Endrückmeldung aller Fertigungsaufträge", "CO11N"),
    ("gi_prod", "Goods issue for production", "Warenausgang für die Fertigung", "MIGO / CO27"),
    ("gr_prod", "Goods receipt from production", "Wareneingang aus der Fertigung", "MIGO"),
    ("delivery", "Create delivery", "Lieferung anlegen", "VL01N"),
    ("pgi", "Post goods issue for the delivery", "Warenausgang zur Lieferung buchen", "VL02N"),
    ("billing", "Create billing document", "Faktura anlegen", "VF01"),
]
STEP_IDS = [s[0] for s in STEPS]
TCODE = {s[0]: s[3] for s in STEPS}
SHORT = {k: {"en": en, "de": de} for k, en, de in (
    ("so", "Sales order", "Kundenauftrag"), ("mrp", "MRP", "Disposition"), ("pr", "Requisitions", "Banfen"),
    ("po", "Purchase orders", "Bestellungen"), ("gr_po", "GR purchase", "WE Bestellung"), ("prod", "Prod. orders", "FAufträge"),
    ("confirm", "Confirmations", "Rückmeldungen"), ("gi_prod", "GI production", "WA Fertigung"), ("gr_prod", "GR production", "WE Fertigung"),
    ("delivery", "Delivery", "Lieferung"), ("pgi", "GI delivery", "WA Lieferung"), ("billing", "Billing", "Faktura"))}
# a step must not start before these steps (one minute tolerance: MRP creates requisitions in the same second)
AFTER = {"po": ["pr"], "gr_po": ["po"], "confirm": ["prod"], "gi_prod": ["prod", "gr_po"], "gr_prod": ["prod"],
         "delivery": ["gr_prod"], "pgi": ["delivery"], "billing": ["pgi"]}
ISSUE_TEXT = {
    "wrong_order": ("{step} was started before {before}", "{step} wurde vor {before} begonnen"),
    "repeated": ("{step}: more documents than needed ({n})", "{step}: mehr Belege als nötig ({n})"),
    "reversed": ("{step}: a posting was reversed or cancelled", "{step}: eine Buchung wurde storniert"),
    "cancelled": ("{step}: a confirmation was cancelled", "{step}: eine Rückmeldung wurde storniert"),
    "mismatch": ("Material {material} carries student number {msid}, but {user} created the sales order",
                 "Material {material} trägt die Studierendennummer {msid}, den Kundenauftrag hat aber {user} angelegt"),
}
ISSUE_TCODE = {"cancelled": "CO13 / CO11N", "mismatch": "VA02"}


# --------------------------------------------------------------------------- configuration


def _cfg_paths() -> tuple[Any, Any]:
    return config.DATA_DIR / "groups.yaml", config.CONFIG_DIR / "groups.yaml"


def load_config() -> dict[str, Any]:
    user, default = _cfg_paths()
    p = user if user.exists() else default
    cfg = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    return normalize(cfg or {})


def normalize(cfg: dict[str, Any]) -> dict[str, Any]:
    """Defaults and validation; raises ValueError with a message a tutor can act on."""
    groups = []
    seen = set()
    for g in cfg.get("groups") or []:
        gid = str(g.get("id") or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9_]+", gid) or gid in seen:
            raise ValueError(f"Group id {gid!r} must be unique and use only a-z, 0-9 and _")
        seen.add(gid)
        up = str(g.get("user_pattern") or "")
        _check_pattern(up, f"{gid}: user pattern")
        runs = {}
        for r in RUNS:
            mp = ((g.get("runs") or {}).get(r) or {}).get("material_pattern") or None
            if mp:
                _check_pattern(mp, f"{gid}: {r} material pattern")
            runs[r] = {"material_pattern": mp}
        ros = g.get("roster") or []
        groups.append({"id": gid, "name": str(g.get("name") or gid.upper()), "user_pattern": up, "runs": runs,
                       "roster": [ros] if isinstance(ros, str) else list(ros)})
    return {"stuck_days": float(cfg.get("stuck_days") or 7), "groups": groups}


def _check_pattern(p: str, label: str) -> None:
    try:
        rx = re.compile(p)
    except re.error as e:
        raise ValueError(f"{label} is not a valid regular expression: {e}") from None
    if "sid" not in rx.groupindex:
        raise ValueError(f"{label} needs a group (?P<sid>...) for the student number")


def save_config(cfg: dict[str, Any]) -> dict[str, Any]:
    cfg = normalize(cfg)
    user, _ = _cfg_paths()
    user.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return cfg


def suggested_pattern(prefix: str) -> str:
    return f"^{re.escape(prefix)}[A-Z0-9-]+-(?P<sid>[A-Z0-9]{{2}})$"


def confirm(cfg: dict[str, Any], gid: str, run: str, prefix: str) -> dict[str, Any]:
    if run not in RUNS:
        raise ValueError(f"run must be one of {', '.join(RUNS)}")
    for g in cfg["groups"]:
        if g["id"] == gid:
            g["runs"][run]["material_pattern"] = suggested_pattern(prefix)
            return save_config(cfg)
    raise ValueError(f"No group {gid}")


_ID = re.compile(r"[A-Za-z0-9]+-[A-Za-z0-9]+(\s*\.\.\s*[A-Za-z0-9-]+)?")


def parse_roster(entries: list[str]) -> dict[str, str | None]:
    """Roster lines `USER` or `USER,label` (CSV); ranges like BPRO-01..40 work. Returns {user: label}."""
    out: dict[str, str | None] = {}
    for entry in entries:
        for line in re.split(r"[\n;]+", str(entry)):
            if not line.strip() or line.strip().lower().startswith(("user", "id,")):  # header row of a CSV
                continue
            cells = [x.strip().strip('"') for x in re.split(r"[,\t]", line)]
            if len(cells) == 2 and not _ID.fullmatch(cells[1]):  # USER,label
                ids, label = expand_roster({"roster": [cells[0]]}), cells[1] or None
            else:  # a list of IDs
                ids, label = expand_roster({"roster": cells}), None
            for u in ids:
                out[u.upper()] = label if len(ids) == 1 else None
    return out


def sid_of(pattern: str | None, value: Any) -> str | None:
    if not pattern or value is None or pd.isna(value):
        return None
    m = re.match(pattern, str(value).strip())
    return m.group("sid") if m else None


def prefix_of(material: str) -> str:
    """BPW-MBIKE-07 -> 'BPW-' (the part that tells runs apart)."""
    m = str(material)
    return m.split("-", 1)[0] + "-" if "-" in m else m


# --------------------------------------------------------------------------- tables


_COLS = {
    "VBAK": ["VBELN", "ERNAM", "ERDAT", "ERZET"], "VBAP": ["VBELN", "POSNR", "MATNR"],
    "MARA": ["MATNR", "ERNAM", "ERSDA"], "MARC": ["MATNR", "BESKZ"], "MAKT": ["MATNR", "MAKTX"],
    "MAST": ["MATNR", "STLNR", "ANNAM"], "STKO": ["STLNR", "ANNAM"], "STPO": ["STLNR", "IDNRK", "MENGE", "ANNAM"],
    "EBAN": ["BANFN", "BNFPO", "MATNR", "MENGE", "MEINS", "BADAT", "EBELN", "EBELP", "ERNAM", "ESTKZ", "LOEKZ", "CREATIONDATE", "CREATIONTIME", "ERDAT"],
    "EBKN": ["BANFN", "BNFPO", "VBELN"], "EKKO": ["EBELN", "ERNAM", "BSTYP", "LIFNR"],
    "EKPO": ["EBELN", "EBELP", "MATNR", "MENGE", "MEINS", "NETWR", "BSTYP", "LOEKZ", "CREATIONDATE", "CREATIONTIME"], "EKKN": ["EBELN", "EBELP", "VBELN"],
    "AUFK": ["AUFNR", "ERNAM", "ERDAT", "ERFZEIT", "OBJNR"], "AFPO": ["AUFNR", "MATNR", "KDAUF", "PSMNG", "WEMNG", "MEINS"],
    "AFKO": ["AUFNR", "AUFPL"], "AFVC": ["AUFPL", "APLZL", "VORNR", "LTXA1", "ARBID", "RUECK", "STEUS", "LOEKZ"],
    "CRHD": ["OBJID", "ARBPL"], "JEST": ["OBJNR", "STAT", "INACT"],
    "AFRU": ["RUECK", "RMZHL", "AUFNR", "VORNR", "ERSDA", "ERZET", "ERNAM", "STOKZ", "STZHL", "AUERU", "LMNGA", "XMNGA", "MEINH"],
    "MATDOC": ["MBLNR", "MJAHR", "ZEILE", "MATNR", "BWART", "AUFNR", "EBELN", "KDAUF", "VBELN_IM", "CPUDT", "CPUTM", "USNAM",
               "EBELP", "KDPOS", "WERKS", "LGORT", "MENGE", "MEINS", "SHKZG", "BUDAT", "SMBLN", "SJAHR", "SMBLP", "REVERSAL_MOVEMENT"],
    "LIPS": ["VBELN", "VGBEL"], "LIKP": ["VBELN", "ERDAT", "ERZET", "ERNAM"],
    "VBRP": ["VBELN", "AUBEL"], "VBRK": ["VBELN", "FKART", "ERDAT", "ERZET", "ERNAM"],
}


def _tables(frames: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    out = {}
    for name, cols in _COLS.items():
        df = frames.get(name)
        df = pd.DataFrame(columns=cols) if df is None else df.copy()
        for c in cols:
            if c not in df.columns:
                df[c] = None
        df = df.astype("string")
        for c in df.columns:
            df[c] = df[c].str.strip().replace("", pd.NA)
        out[name] = df
    return out


def _ts(df: pd.DataFrame, d: str, t: str | None, utc: bool = False) -> pd.Series:
    ts = parse_dates(df[d]) if len(df) else pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns]")
    if t and len(df):
        ts = ts + parse_times(df[t]).fillna(pd.Timedelta(0))
    if utc and len(df):
        ts = ts.dt.tz_localize("UTC").dt.tz_convert(SYS_TZ).dt.tz_localize(None)
    return ts


def _flag(s: pd.Series) -> pd.Series:
    return s.fillna("").str.upper().isin(["X", "L"])


# --------------------------------------------------------------------------- analysis


def analyse(frames: dict[str, pd.DataFrame], cfg: dict[str, Any] | None = None, now: pd.Timestamp | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    now = now if now is not None else pd.Timestamp.now(tz=SYS_TZ).tz_localize(None)
    T = _tables(frames)
    groups = cfg["groups"]

    def group_of(user: Any) -> tuple[str, str] | None:
        for g in groups:
            sid = sid_of(g["user_pattern"], user)
            if sid:
                return g["id"], sid
        return None

    # a ROSTER table in the source (USER, LABEL) adds to the configured rosters
    extra_roster: dict[str, dict[str, str | None]] = defaultdict(dict)
    if frames.get("ROSTER") is not None:
        for r in frames["ROSTER"].astype("string").itertuples(index=False):
            gi = group_of(str(r.USER).strip().upper())
            if gi:
                label = getattr(r, "LABEL", None)
                extra_roster[gi[0]][str(r.USER).strip().upper()] = str(label) if pd.notna(label) and str(label).strip() else None

    # every user seen anywhere, with the number of records
    user_counts: Counter = Counter()
    for tb, col in (("MARA", "ERNAM"), ("VBAK", "ERNAM"), ("EBAN", "ERNAM"), ("EKKO", "ERNAM"), ("AUFK", "ERNAM"),
                    ("MATDOC", "USNAM"), ("LIKP", "ERNAM"), ("VBRK", "ERNAM"), ("MAST", "ANNAM"), ("STKO", "ANNAM")):
        user_counts.update(T[tb][col].dropna().tolist())
    ginfo = {u: group_of(u) for u in user_counts}

    # time stamps (system time)
    vbak = T["VBAK"].assign(ts=_ts(T["VBAK"], "ERDAT", "ERZET"))
    eban = T["EBAN"].assign(ts=_ts(T["EBAN"], "CREATIONDATE", "CREATIONTIME", utc=True))
    eban.loc[eban.ts.isna(), "ts"] = _ts(eban[eban.ts.isna()], "ERDAT", None)
    ekpo = T["EKPO"].merge(T["EKKO"][["EBELN", "ERNAM", "LIFNR"]], on="EBELN", how="left")
    ekpo = ekpo.assign(ts=_ts(ekpo, "CREATIONDATE", "CREATIONTIME", utc=True))
    orders = T["AFPO"].merge(T["AUFK"], on="AUFNR", how="inner")
    orders = orders.assign(ts=_ts(orders, "ERDAT", "ERFZEIT"))
    afru = T["AFRU"].assign(ts=_ts(T["AFRU"], "ERSDA", "ERZET"))
    md = T["MATDOC"].assign(ts=_ts(T["MATDOC"], "CPUDT", "CPUTM"), posted=_ts(T["MATDOC"], "BUDAT", None))
    likp = T["LIKP"].assign(ts=_ts(T["LIKP"], "ERDAT", "ERZET"))
    deliveries = T["LIPS"][["VBELN", "VGBEL"]].drop_duplicates().merge(likp, on="VBELN", how="left")
    vbrk = T["VBRK"].assign(ts=_ts(T["VBRK"], "ERDAT", "ERZET"))
    billing = T["VBRP"][["VBELN", "AUBEL"]].drop_duplicates().merge(vbrk, on="VBELN", how="left")
    texts = T["MAKT"].drop_duplicates("MATNR").set_index("MATNR")["MAKTX"].to_dict()
    boms, beskz = _boms(T)
    links = {"EBAN": set(T["EBKN"].dropna(subset=["VBELN"]).apply(lambda r: (r.BANFN, r.BNFPO, r.VBELN), axis=1)) if len(T["EBKN"]) else set(),
             "EKPO": set(T["EKKN"].dropna(subset=["VBELN"]).apply(lambda r: (r.EBELN, r.EBELP, r.VBELN), axis=1)) if len(T["EKKN"]) else set()}

    gcfg = {g["id"]: g for g in groups}

    def run_of(gid: str, material: Any) -> tuple[str, str] | None:
        for r in RUNS:
            sid = sid_of(gcfg[gid]["runs"][r]["material_pattern"], material)
            if sid:
                return r, sid
        return None

    # ---- attempts: one per sales order of a group user whose material belongs to a confirmed run
    items = T["VBAP"].dropna(subset=["MATNR"]).sort_values(["VBELN", "POSNR"])
    so_mats = items.groupby("VBELN")["MATNR"].apply(list).to_dict()
    attempts: list[dict[str, Any]] = []
    unassigned_sos: list[dict[str, Any]] = []
    for so in vbak.itertuples(index=False):
        gi = ginfo.get(so.ERNAM) if pd.notna(so.ERNAM) else None
        if not gi:
            continue
        gid, usid = gi
        mats = so_mats.get(so.VBELN, [])
        hit = next(((m, run_of(gid, m)) for m in mats if run_of(gid, m)), None)
        if not hit:
            if all(gcfg[gid]["runs"][r]["material_pattern"] for r in RUNS):  # else discovery lists it as unconfirmed
                unassigned_sos.append({"group": gid, "user": so.ERNAM, "sales_order": so.VBELN, "material": mats[0] if mats else None})
            continue
        mat, (run, msid) = hit
        attempts.append({"group": gid, "user": so.ERNAM, "sid": usid, "run": run, "sales_order": so.VBELN, "material": mat,
                         "material_sid": msid, "mismatch": msid != usid, "created": so.ts})
    by_user_run: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for a in sorted(attempts, key=lambda a: (a["created"] if pd.notna(a["created"]) else pd.Timestamp.min, a["sales_order"])):
        by_user_run[(a["user"], a["run"])].append(a)
    for lst in by_user_run.values():
        for i, a in enumerate(lst):
            a["until"] = lst[i + 1]["created"] if i + 1 < len(lst) else None
            a["current"] = i == len(lst) - 1
            a["number"] = i + 1
            _evaluate(a, boms, beskz, texts, eban, ekpo, orders, afru, md, deliveries, billing, links, now, cfg["stuck_days"])
    panels.add(by_user_run, T, md, set(frames))
    for lst in by_user_run.values():
        for a in lst:
            a["map"] = ordermap.build(a)

    # ---- master data per user and run (materials created, BOMs)
    mara = T["MARA"].dropna(subset=["ERNAM"])
    master: dict[tuple[str, str], dict[str, Any]] = {}
    for m in mara.itertuples(index=False):
        gi = ginfo.get(m.ERNAM)
        if not gi:
            continue
        r = run_of(gi[0], m.MATNR)
        if r:
            d = master.setdefault((m.ERNAM, r[0]), {"materials": [], "boms": 0})
            d["materials"].append(m.MATNR)
            d["boms"] += int(m.MATNR in boms)

    # ---- students per group
    out_groups = []
    students: dict[str, dict[str, Any]] = {}
    for g in groups:
        seen = sorted(u for u, gi in ginfo.items() if gi and gi[0] == g["id"])
        ros = {**extra_roster.get(g["id"], {}), **parse_roster(g["roster"])}
        members = list(dict.fromkeys([*ros, *seen]))
        rows = []
        for u in members:
            sid = sid_of(g["user_pattern"], u)
            row = {"student": u, "sid": sid, "label": ros.get(u), "group": g["id"], "on_roster": (u in ros) if ros else None, "runs": {}}
            for r in RUNS:
                row["runs"][r] = _run_status(g, r, by_user_run.get((u, r), []), master.get((u, r)))
            students[u] = row
            rows.append(row)
        out_groups.append({"id": g["id"], "name": g["name"], "students": rows, "runs": {r: _run_summary(g, r, rows) for r in RUNS}})

    disc = _discovery(groups, ginfo, user_counts, mara, items, vbak, attempts, unassigned_sos, boms)
    return {"groups": out_groups, "students": students, "attempts": by_user_run, "discovery": disc,
            "steps": [{"id": s[0], "label": {"en": s[1], "de": s[2]}, "short": SHORT[s[0]], "tcode": s[3]} for s in STEPS],
            "stuck_days": cfg["stuck_days"], "as_of": now.isoformat(timespec="seconds"),
            "boms": boms, "texts": texts, "beskz": beskz}


def _boms(T: dict[str, pd.DataFrame]) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Components per material, and the procurement type (BESKZ) per material."""
    beskz = T["MARC"].dropna(subset=["BESKZ"]).drop_duplicates("MATNR").set_index("MATNR")["BESKZ"].to_dict()
    boms: dict[str, list[str]] = defaultdict(list)
    comp = T["STPO"].groupby("STLNR")["IDNRK"].apply(lambda s: [x for x in s.dropna()]).to_dict()
    for m, stlnr in T["MAST"][["MATNR", "STLNR"]].dropna().itertuples(index=False):
        for c in comp.get(stlnr, []):
            if c not in boms[m]:
                boms[m].append(c)
    return boms, beskz


def product_parts(frames: dict[str, pd.DataFrame]) -> dict[str, list[dict[str, Any]]]:
    """product (sold material without the student number) -> its in-house parts, components first (see products.py)."""
    T = _tables(frames)
    boms, beskz = _boms(T)
    variants: dict[str, list[list[dict[str, Any]]]] = defaultdict(list)
    for root in sorted(set(T["VBAP"]["MATNR"].dropna()) & set(boms)):
        own = {n["material"] for n in explode(root, boms, beskz) if n["role"] != "purchased"}
        seen: set[str] = set()
        parts: list[dict[str, Any]] = []

        def visit(m: str) -> None:
            seen.add(m)
            needs = [c for c in boms.get(m, []) if c in own]
            for c in needs:
                if c not in seen:
                    visit(c)
            parts.append({"part": products.part_label(m), "needs": [products.part_label(c) for c in needs]})

        visit(root)
        variants[re.sub(r"-[A-Z0-9][A-Z0-9]$", "", root)].append(parts)
    return {p: products.most_common(v) for p, v in variants.items()}


def explode(root: str, boms: dict[str, list[str]], beskz: dict[str, str]) -> list[dict[str, Any]]:
    """The BOM tree under `root` with a role per material: finished, assembly (has a BOM or is produced in-house:
    BESKZ E) or purchased (BESKZ F, or no BOM of its own)."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def walk(m: str, level: int, parent: str | None) -> None:
        if m in seen:
            return
        seen.add(m)
        kind = beskz.get(m)
        if level == 0:
            role = "finished"
        elif m in boms or kind == "E":
            role = "assembly"
        else:
            role = "purchased"
        if kind == "F" and level:
            role = "purchased"
        out.append({"material": m, "role": role, "level": level, "parent": parent, "components": list(boms.get(m, []))})
        for c in boms.get(m, []):
            walk(c, level + 1, m)

    walk(root, 0, None)
    return out


def _window(df: pd.DataFrame, a: dict[str, Any]) -> pd.Series:
    ok = df.ts >= a["created"] - pd.Timedelta(minutes=1) if pd.notna(a["created"]) else pd.Series(True, index=df.index)
    if a["until"] is not None and pd.notna(a["until"]):
        ok &= df.ts < a["until"]
    return ok


def _evaluate(a: dict[str, Any], boms, beskz, texts, eban, ekpo, orders, afru, md, deliveries, billing, links, now, stuck_days) -> None:
    so, user = a["sales_order"], a["user"]
    tree = explode(a["material"], boms, beskz)
    inhouse = {n["material"] for n in tree if n["role"] in ("finished", "assembly")}
    bought = {n["material"] for n in tree if n["role"] == "purchased"}
    known_bom = a["material"] in boms

    def mine(df: pd.DataFrame, user_col: str, mats: set[str], link: set | None = None, key: tuple[str, ...] = (),
             any_creator: bool = False) -> pd.DataFrame:
        if df.empty:
            return df
        linked = pd.Series([(*k, so) in link for k in zip(*(df[c] for c in key), strict=True)] if link and key else False, index=df.index)
        own = _window(df, a)
        if known_bom:
            own &= df.MATNR.isin(mats)  # the student's own materials identify the documents
        if not (known_bom and any_creator):
            own &= df[user_col] == user
        return df[linked | own]

    # MRP-created requisitions carry the MRP run as creator, not the student
    pr = mine(eban[~_flag(eban.LOEKZ)], "ERNAM", bought, links["EBAN"], ("BANFN", "BNFPO"), any_creator=True)
    po = mine(ekpo[(ekpo.BSTYP.fillna("F") == "F") & ~_flag(ekpo.LOEKZ)], "ERNAM", bought, links["EKPO"], ("EBELN", "EBELP"))
    prod = orders[(orders.KDAUF == so) | ((orders.ERNAM == user) & _window(orders, a) & (orders.MATNR.isin(inhouse) if known_bom else True))]
    aufnr = set(prod.AUFNR)
    conf = afru[afru.AUFNR.isin(aufnr)]
    m_po = md[md.EBELN.isin(set(po.EBELN))]
    m_prod = md[md.AUFNR.isin(aufnr)]
    dlv = deliveries[deliveries.VGBEL == so]
    m_dlv = md[md.VBELN_IM.isin(set(dlv.VBELN))]
    bill = billing[billing.AUBEL == so]

    def net(df: pd.DataFrame, col: str, plus: str, minus: str) -> set[str]:
        c = Counter()
        for k, b in df[[col, "BWART"]].itertuples(index=False):
            c[k] += (b == plus) - (b == minus)
        return {k for k, n in c.items() if n > 0}

    def rec(docs: pd.DataFrame, done: bool, labels: list[str], extra: dict[str, Any] | None = None) -> dict[str, Any]:
        ts = docs.ts.dropna() if "ts" in docs else pd.Series(dtype="datetime64[ns]")
        return {"done": bool(done), "started": bool(len(docs)), "n": len(docs), "first": ts.min() if len(ts) else None,
                "last": ts.max() if len(ts) else None, "docs": list(dict.fromkeys(labels))[:20], **(extra or {})}

    def covers(df: pd.DataFrame, mats: set[str]) -> bool:
        return bool(len(df)) and (not mats or not known_bom or mats <= set(df.MATNR))

    gr_po_ok = net(m_po, "EBELN", "101", "102")
    gi_ok = net(m_prod, "AUFNR", "261", "262")
    grp_ok = net(m_prod[m_prod.BWART.isin(["101", "102"])], "AUFNR", "101", "102")
    pgi_ok = net(m_dlv, "VBELN_IM", "601", "602")
    good_conf = conf[~_flag(conf.STOKZ) & ~panels.is_cancellation(conf.STZHL)]
    has_final = conf.AUERU.notna().any()
    final = set(good_conf[_flag(good_conf.AUERU)].AUFNR) if has_final else set(good_conf.AUFNR)
    bills_ok = bill[bill.FKART.fillna("F2") != "S1"]
    so_ts = pd.DataFrame({"ts": [a["created"]]})
    by_mrp = pr.ESTKZ.isin(["B", "U"])  # B: created by MRP, U: converted from an MRP planned order
    S = {
        "so": rec(so_ts, True, [so]),
        "mrp": rec(pr[by_mrp], by_mrp.any(), [f"{x}/{y}" for x, y in pr[by_mrp][["BANFN", "BNFPO"]].itertuples(index=False)]),
        "pr": rec(pr, covers(pr, bought), [f"{x}/{y}" for x, y in pr[["BANFN", "BNFPO"]].itertuples(index=False)]),
        "po": rec(po, covers(po, bought), [f"{x}/{y}" for x, y in po[["EBELN", "EBELP"]].itertuples(index=False)]),
        "gr_po": rec(m_po, bool(len(po)) and set(po.EBELN) <= gr_po_ok, [f"{x}/{y}" for x, y in m_po[["MBLNR", "MJAHR"]].itertuples(index=False)]),
        "prod": rec(prod, covers(prod, inhouse), list(prod.AUFNR)),
        "confirm": rec(conf, bool(aufnr) and aufnr <= final, [f"{x}/{y}" for x, y in conf[["AUFNR", "VORNR"]].fillna("").itertuples(index=False)]),
        "gi_prod": rec(m_prod[m_prod.BWART.isin(["261", "262"])], bool(aufnr) and aufnr <= gi_ok,
                       [f"{x}/{y}" for x, y in m_prod[m_prod.BWART.isin(["261", "262"])][["MBLNR", "MJAHR"]].itertuples(index=False)]),
        "gr_prod": rec(m_prod[m_prod.BWART.isin(["101", "102"])], bool(aufnr) and aufnr <= grp_ok,
                       [f"{x}/{y}" for x, y in m_prod[m_prod.BWART.isin(["101", "102"])][["MBLNR", "MJAHR"]].itertuples(index=False)]),
        "delivery": rec(dlv, bool(len(dlv)), list(dlv.VBELN)),
        "pgi": rec(m_dlv, bool(pgi_ok), [f"{x}/{y}" for x, y in m_dlv[["MBLNR", "MJAHR"]].itertuples(index=False)]),
        "billing": rec(bill, bool(len(bills_ok)), list(bill.VBELN)),
    }

    issues: list[dict[str, Any]] = []

    def issue(kind: str, step: str, **kw: Any) -> None:
        issues.append({"kind": kind, "step": step, "tcode": ISSUE_TCODE.get(kind) or TCODE[step], **kw})

    for step, df, col in (("po", po, "MATNR"), ("prod", prod, "MATNR")):
        if len(df):
            n = df.groupby(col).size().max()
            if n > 1:
                issue("repeated", step, n=int(n))
    if len(dlv) > 1:
        issue("repeated", "delivery", n=len(dlv))
    if len(bills_ok) > 1:
        issue("repeated", "billing", n=len(bills_ok))
    for step, df, bw in (("gr_po", m_po, "102"), ("gi_prod", m_prod, "262"), ("gr_prod", m_prod[m_prod.AUFNR.notna()], "102"), ("pgi", m_dlv, "602")):
        if (df.BWART == bw).any():
            issue("reversed", step)
    if (bill.FKART == "S1").any():
        issue("reversed", "billing")
    if _flag(conf.STOKZ).any():
        issue("cancelled", "confirm")
    for step, before in AFTER.items():
        f = S[step]["first"]
        for b in before:
            fb = S[b]["first"]
            if f is not None and fb is not None and f < fb - pd.Timedelta(minutes=1):
                issue("wrong_order", step, before=b)
                break
    if a["mismatch"]:
        issue("mismatch", "so", material=a["material"], msid=a["material_sid"], user=user)

    flagged = {i["step"] for i in issues}
    done = [S[s]["done"] for s in STEP_IDS]
    last_done = max((i for i, d in enumerate(done) if d), default=-1)
    steps = []
    for i, s in enumerate(STEP_IDS):
        st = S[s]
        if st["done"]:
            state = "issue" if s in flagged else "done"
        elif i < last_done:
            state = "missing"
        elif st["started"]:
            state = "partial"
        else:
            state = "not_reached"
        steps.append({"id": s, "state": state, "n": st["n"], "first": _iso(st["first"]), "last": _iso(st["last"]), "docs": st["docs"]})
    times = [t for st in S.values() for t in (st["first"], st["last"]) if t is not None and pd.notna(t)]
    last = max(times) if times else a["created"]
    n_done = sum(done)
    if n_done == len(STEPS):
        status = "complete_issues" if issues else "complete"
    else:
        idle = (now - last).total_seconds() / 86400 if pd.notna(last) else None
        status = "stuck" if idle is not None and idle > stuck_days else "in_progress"
    nxt = next((STEP_IDS[i] for i, d in enumerate(done) if not d), None)
    timeline = []
    for sid_, df, label in (("pr", pr, lambda r: f"{r.BANFN}/{r.BNFPO}"), ("po", po, lambda r: f"{r.EBELN}/{r.EBELP}"),
                            ("prod", prod, lambda r: r.AUFNR), ("confirm", conf, lambda r: f"{r.AUFNR}/{r.VORNR}"),  # goods movements: see panels.add
                            ("delivery", dlv, lambda r: r.VBELN), ("billing", bill, lambda r: r.VBELN)):
        for r in df.itertuples(index=False):
            timeline.append({"ts": _iso(getattr(r, "ts", None)), "kind": sid_, "document": label(r), "material": getattr(r, "MATNR", None)})
    timeline.append({"ts": _iso(a["created"]), "kind": "so", "document": so, "material": a["material"]})
    timeline.sort(key=lambda e: e["ts"] or "")
    a.update({"steps": steps, "issues": issues, "done": n_done, "total": len(STEPS), "status": status, "next": nxt,
              "last_activity": _iso(last), "tree": [{**n, "text": texts.get(n["material"])} for n in tree], "timeline": timeline,
              "bom_known": known_bom, "_docs": {"po": po, "prod": prod, "dlv": dlv, "conf": conf, "pr": pr, "bill": bill, "mrp": set(pr[by_mrp].BANFN),
                        "linked": {"pr": {(x, y) for x, y, s in links["EBAN"] if s == so}, "po": {(x, y) for x, y, s in links["EKPO"] if s == so}}}})


def _iso(ts: Any) -> str | None:
    return None if ts is None or pd.isna(ts) else pd.Timestamp(ts).isoformat(timespec="seconds")


def _run_status(g: dict[str, Any], run: str, attempts: list[dict[str, Any]], master: dict[str, Any] | None) -> dict[str, Any]:
    if not g["runs"][run]["material_pattern"]:
        return {"status": "unconfirmed"}
    if attempts:
        cur = attempts[-1]
        return {"status": cur["status"], "done": cur["done"], "total": cur["total"], "next": cur["next"],
                "issues": len(cur["issues"]), "issue_kinds": [f"{i['kind']}:{i['step']}" for i in cur["issues"]],
                "last_activity": cur["last_activity"], "attempts": len(attempts), "sales_order": cur["sales_order"],
                "cells": [s["state"] for s in cur["steps"]],
                "panels": {k: [(cur[k] or {}).get("done"), (cur[k] or {}).get("total")] for k in ("movements", "operations")}}
    if master:
        return {"status": "master_data", "materials": len(master["materials"]), "boms": master["boms"], "attempts": 0}
    return {"status": "not_started", "attempts": 0}


def _run_summary(g: dict[str, Any], run: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not g["runs"][run]["material_pattern"]:
        return {"confirmed": False}
    sts = [r["runs"][run] for r in rows]
    counts = Counter(s["status"] for s in sts)
    kinds = Counter(k for s in sts for k in s.get("issue_kinds", []))
    last = max((s["last_activity"] for s in sts if s.get("last_activity")), default=None)
    common = None
    if kinds:
        k, n = kinds.most_common(1)[0]
        kind, step = k.split(":")
        common = {"kind": kind, "step": step, "students": n}
    return {"confirmed": True, "pattern": g["runs"][run]["material_pattern"], "counts": {s: counts.get(s, 0) for s in STATUSES},
            "most_common_issue": common, "last_activity": last}


def _discovery(groups, ginfo, user_counts, mara, items, vbak, attempts, unassigned_sos, boms) -> dict[str, Any]:
    so_user = vbak.set_index("VBELN")["ERNAM"].to_dict()
    so_by_mat: dict[str, set[str]] = defaultdict(set)
    for v, m in items[["VBELN", "MATNR"]].itertuples(index=False):
        so_by_mat[m].add(v)
    per_group: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    mats_by_group: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for m in mara.itertuples(index=False):
        gi = ginfo.get(m.ERNAM)
        if gi:
            mats_by_group[gi[0]].append((m.MATNR, m.ERNAM))
    for v, m in items[["VBELN", "MATNR"]].itertuples(index=False):  # sold materials the user did not create
        gi = ginfo.get(so_user.get(v))
        if gi and (m, so_user[v]) not in mats_by_group[gi[0]]:
            mats_by_group[gi[0]].append((m, so_user[v]))
    for gid, pairs in mats_by_group.items():
        for mat, user in pairs:
            p = prefix_of(mat)
            d = per_group[gid].setdefault(p, {"prefix": p, "materials": set(), "users": set(), "sales_orders": set(), "examples": []})
            d["materials"].add(mat)
            d["users"].add(user)
            d["sales_orders"] |= {v for v in so_by_mat.get(mat, set()) if (ginfo.get(so_user.get(v)) or ("",))[0] == gid}
            if len(d["examples"]) < 3 and mat not in d["examples"]:
                d["examples"].append(mat)
    out_groups = []
    for g in groups:
        rows = []
        claimed: dict[str, str] = {}
        for p, d in per_group.get(g["id"], {}).items():
            run = next((r for r in RUNS if g["runs"][r]["material_pattern"] and any(sid_of(g["runs"][r]["material_pattern"], m) for m in d["materials"])), None)
            claimed[p] = run or ""
            rows.append({"prefix": p, "materials": len(d["materials"]), "users": len(d["users"]), "sales_orders": len(d["sales_orders"]),
                         "examples": sorted(d["examples"]), "run": run, "tutorial_like": any("MBIKE" in m for m in d["materials"]),
                         "pattern": suggested_pattern(p)})
        rows.sort(key=lambda r: (-r["users"], r["prefix"]))
        free = [r for r in rows if not r["run"]]
        sugg = {}
        open_runs = [r for r in RUNS if not g["runs"][r]["material_pattern"]]
        if "tutorial" in open_runs:
            t = [r for r in free if r["tutorial_like"]]
            if len(t) == 1:
                sugg["tutorial"] = t[0]["prefix"]
        if "project" in open_runs:
            rest = [r for r in free if r["prefix"] != sugg.get("tutorial") and not r["tutorial_like"]]
            if rest:
                sugg["project"] = rest[0]["prefix"]
        for r in rows:
            r["suggested"] = next((run for run, p in sugg.items() if p == r["prefix"]), None)
        out_groups.append({"id": g["id"], "name": g["name"], "prefixes": rows, "open_runs": open_runs,
                           "unclaimed": [r["prefix"] for r in free if not open_runs]})
    unknown: dict[str, dict[str, Any]] = {}
    for u, n in user_counts.items():
        if "-" in str(u) and not ginfo.get(u):
            p = str(u).split("-", 1)[0] + "-"
            d = unknown.setdefault(p, {"prefix": p, "users": 0, "records": 0, "examples": []})
            d["users"] += 1
            d["records"] += n
            if len(d["examples"]) < 3:
                d["examples"].append(u)
    mism = [{"user": a["user"], "sales_order": a["sales_order"], "material": a["material"], "material_sid": a["material_sid"], "run": a["run"]}
            for a in attempts if a["mismatch"]]
    pending = any(g["open_runs"] and g["prefixes"] for g in out_groups)  # groups without data don't nag
    return {"groups": out_groups, "unknown_users": sorted(unknown.values(), key=lambda d: -d["users"]), "mismatches": mism,
            "unassigned_sales_orders": unassigned_sos,
            "attention": bool(unknown or mism or unassigned_sos or pending or any(g["unclaimed"] for g in out_groups))}
