# Process templates: raw SAP tables → event log

A template is a YAML file that says how to turn SE16N exports into an event log. StudentFlow ships four:

| file | process | one case = | main tables |
|---|---|---|---|
| `p2p.yaml` | Procure-to-Pay (P2P / PTP) | purchase order item | EKPO, EKKO, EBAN, CDHDR, EKBE, BSAK, LFA1 |
| `o2c.yaml` | Order-to-Cash (O2C / OTC) | sales order | VBAK, VBAP, LIKP, LIPS, MATDOC, VBRK, VBRP, BSAD, KNA1, CDHDR |
| `mto.yaml` | Make-to-Order | student's sales order | VBAK, EBAN/EBKN, EKPO/EKKN, AUFK, AFPO, JCDS, AFRU, MATDOC, LIKP/LIPS, VBRK/VBRP |
| `mts.yaml` | Make-to-Stock (production) | production order for stock | AUFK, AFPO, AFKO, MAKT, JCDS, AFRU, MATDOC |
 To add another process, write a new file:
no code changes. Put it in this folder, or upload it on the **SAP tables** page. Uploaded templates
are saved in `data/pipelines/`.

The file is checked when you load it. Errors name the event and the column, for example
`event “Create RFQ”: column OBJECTID does not exist`.

## Structure

```yaml
id: p2p                      # unique, letters/digits/_ only
name: { en: "...", de: "..." }
description: { en: "...", de: "..." }
process: P2P                 # shown as the dataset's process
system_timezone: Europe/Berlin   # zone of SAP system times (CDHDR, EKBE, MATDOC, JCDS, ...)
output_timezone: Europe/Berlin

tables:                      # every table the template reads
  EKPO: { required: true, label: "Purchasing document items" }
  EBAN: { label: "Purchase requisitions" }     # optional: its events are skipped with a warning
  AFRU: { label: "Confirmations", optional_columns: [STZHL] }   # empty when an export lacks the column

case: ...
checks: [...]
events: [...]
derived: {...}
settings: {...}
target_model: sample_p2p_target.bpmn     # optional, from samples/
target_limits: { Create RFQ: 3 }         # optional
```

Table names come from the file names (`SE16N_204_EKPO.xlsx` → `EKPO`). If a name can't be read from
the file name, it is guessed from the key columns. You can rename tables on the SAP tables page.

## Case

```yaml
case:
  from: EKPO                                # one row per case (after `where`)
  where: "BSTYP = 'F'"                      # SQL condition
  id: "{EBELN}-{EBELP}"                     # case ID; {COLUMN} placeholders
  keys: { po: EBELN, item: EBELP }          # names used by the events' `match`
  time: { date: ERDAT, time: ERZET }        # when the case started; needed for `otherwise`
  join:                                     # add columns from other tables (first matching row)
    - { table: EKKO, match: { EBELN: EBELN }, columns: { ERNAM: po_creator } }
  attributes:                               # case attributes: a column or an SQL expression
    student: po_creator
    quantity: num(MENGE)
  lookups:                                  # values per case found in other tables (may be several)
    rfq_collective: { from: EKKO, match: { EBELN: rfq }, value: SUBMI }
```

In `match`, the left side is a column of the table being read. The right side is a case key, a lookup
name or an earlier join column. Write `match:`, not `on:` (YAML reads a bare `on` as *true*).

## Events

```yaml
events:
  - activity: "Confirm Operation {VORNR} ({part})"   # fixed text or {COLUMN} placeholders
    from: AFRU
    join: [ { table: AFPO, match: { AUFNR: AUFNR }, columns: { MATNR: part_material } } ]
    where: "STOKZ IS NULL AND ltrim(coalesce(STZHL, ''), '0') = ''"
    match: { AUFNR: production_order }               # link rows to cases
    otherwise:                                       # rows left unmatched: same key, latest case started before
      match: { ERNAM: student }
      time: { date: ERSDA, time: ERZET }
    time: { date: ERSDA, time: ERZET, zone: system } # zone: system (default) | UTC | an IANA zone
    user: ERNAM                                      # or null
    document: "{AUFNR}/{VORNR}"
    document_type: Confirmation
    before: Create Purchase Order     # keep only rows before this activity's first time in the case
    pick: { per: [OBJECTID], keep: first }   # first | last | all, optional min_count
    distinct: [clearing_doc]          # one event per case and value
```

- **Time.** Use `date` + `time` columns, or `datetime`. For a fixed time, write it in place of the
  column (`time: "23:59:59"`). Add `date_only: true` when the table only has a date (BSAK clearing
  date). Those events are flagged `date_only = yes`.
- **Zones.** Creation timestamps in EKPO and EBAN (`CREATIONDATE/TIME`) are UTC. Most other SAP
  times are system time.
- **Missing time column.** `time_fallback: "23:59:56"` is used when the time column is not in the
  export or a value is empty. Those events are flagged `date_only = yes`, and the preview warns when
  the whole column is missing (AFRU exported without ERZET).
- **Alternatives for the same activity.** `unless_table: MATDOC` skips an event when that table was
  imported, so one template can read goods movements from MATDOC or, failing that, from MSEG + BKPF.
  `unless_case_has: Release Production Order` adds an event only to cases that do not have that
  activity yet (it must be defined earlier). Use it for a fallback source (AFKO release date when JCDS
  is incomplete). A fallback whose table is missing is skipped without a warning.
- **Joins on expressions.** The right side of a join `match` may be an SQL expression:
  `match: { AWKEY: "MBLNR || MJAHR" }` joins BKPF to MSEG.
- **Labels.** `label: Cancel Confirmation` names an event in warnings when its `activity` is an
  expression.

## Expressions

Conditions and attributes are DuckDB SQL over the table's columns. All columns are text. Some helpers:

| helper | does |
|---|---|
| `norm(x)` | trims and strips leading zeros (used for every key comparison) |
| `sapdate(x)` | parses `20251124`, `24.11.2025`, `2025-11-24 00:00:00` |
| `num(x)` | number from `1.234,50` or `1,234.50` |
| `title(x)` | Title Case |

Statements (`;`) are refused. Templates only read.

## Checks, derived attributes, settings

```yaml
checks:              # reported in the preview; not fatal
  - name: { en: "...", de: "..." }
    where: "po_creator LIKE 'LEARN-%'"
    expect: "right(MATNR, 3) = right(po_creator, 3)"

derived:
  invoice_before_gr: { first: Enter Invoice, before: Post Goods Receipt }   # yes/no
  has_payment: { has: Clear Invoice (Payment) }                             # yes/no
  semester: { semester_of: start, summer_from: "03-15", winter_from: "10-01" }
  instructor_case: { attribute: student, in: [INSTRUCTOR] }

settings:            # copied to the dataset's settings (Data page)
  student_attr: student
  end_activities: [Clear Invoice (Payment)]
  instructor_users: [INSTRUCTOR]
  instructor_attr: instructor_case
```

## Trying it without real data

`samples/sample_{p2p,o2c,mto,mts}_sap_tables.zip` are synthetic SE16N-style exports. They contain the rows behind
the four sample logs. The SAP tables page loads them with one
click, and `tests/test_pipeline.py` checks that each template rebuilds its sample log exactly.

## Notes on the shipped templates

- **O2C.** Documents hang on the sales order through their item references. The quotation is VBAP-VGBEL of the
  order item, the delivery LIPS-VGBEL, the billing VBRP-AUBEL, the goods issue MATDOC-VBELN_IM (the delivery) and the
  payment BSAD-VBELN (the billing document). Cancellations are billing type S1. Payments are date-only (23:59:59).
- **MTS.** Only production orders without a sales order (AFPO-KDAUF empty) count as make-to-stock. In SAP, MRP runs
  and planned orders have no creation time, so the log starts at the production order. `from_planned_order` records
  whether the order was converted from one. Release is status I0002 and technical completion is I0045 in JCDS.
  Cancelled confirmations (AFRU-STOKZ = X) show as *Cancel Confirmation*.
