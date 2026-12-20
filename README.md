# StudentFlow

Process mining for SAP student exercises: open one student's work and see what went wrong, where, and how to fix it.
Runs entirely on your machine; no data leaves it.

| Student view | Root cause analysis |
|---|---|
| ![Student view: diagnosis with SAP documents and fixes](docs/screenshots/student.png) | ![Root cause: which attributes go together with incomplete cases](docs/screenshots/root-cause.png) |
| **Cohort** | **Process map** |
| ![Cohort heatmap of students × expected steps](docs/screenshots/cohort.png) | ![Process map with happy path](docs/screenshots/process-map.png) |

All screenshots show the synthetic samples. `cd frontend && npm run screenshots` recreates them in `docs/screenshots/`
from a throwaway server that only ever holds sample data.

Version **1.0.0** – see the [changelog](#changelog).

## Packaged app (Windows and macOS, no installation)

`StudentFlow-<version>-Windows.zip` and `StudentFlow-<version>-macOS-arm64.zip` hold a double-click app with Python and
the frontend inside; `START_HERE.pdf` explains starting it, the first run and what to do when something fails.
It serves on 127.0.0.1 only (port 8000, else the next free one), keeps its data in the user's app-data folder and
stores SAP passwords in the OS keychain. **Quit** and **Copy diagnostics** sit at the top right.

Build on the target OS (PyInstaller cannot cross-compile):

```bash
cd frontend && npm run build && cd ..
cd backend && uv run --with pyinstaller pyinstaller --noconfirm --distpath ../dist ../packaging/studentflow.spec && cd ..
uv run --project backend python packaging/check_bundle.py dist/StudentFlow     # fails on secrets or local data
uv run --project backend python packaging/start_here.py dist/START_HERE.pdf
```

`.github/workflows/release.yml` builds and smoke-tests both zips, but only in a private copy of this repository
(Actions → release → Run workflow; the zips are the run's artifacts).

## Start

```bash
make start      # one command: installs, builds the frontend, serves everything on http://127.0.0.1:8000
make share      # the same, but reachable from other devices on the same network (prints the link; no login)
```

Or with Docker (port bound to localhost only; data in `./data`; the Docker setup has not been tested yet):

```bash
docker compose up --build
```

For development:

```bash
make dev        # API on http://127.0.0.1:8000, app on http://127.0.0.1:5173 (hot reload)
make test       # backend unit tests
cd frontend && npx playwright test   # end-to-end tests (own API + data dir, never touches your data)
```

Without a terminal: double-click `StudentFlow.command` (macOS) or `StudentFlow.bat` (Windows); it starts the server
and opens the browser. `make backup` zips `data/` and `config/` into `backups/` (that holds student data: keep it on
this machine).

Requirements without Docker: `uv` (installs Python 3.12 itself) and Node 22. Data is stored in `data/` (DuckDB),
which git ignores. The server listens on 127.0.0.1 only; set `SF_HOST`/`SF_PORT` to change that.

## Event log format (CSV or Excel)

| Role | Required | Typical column |
|---|---|---|
| Case ID | yes | `case_id` |
| Activity | yes | `activity` |
| Timestamp | yes | `timestamp` (`YYYY-MM-DD HH:MM:SS` or `DD.MM.YYYY HH:MM:SS`) |
| Resource / SAP user | no | `user` |
| Document number / type | no | `document_number`, `document_type` |
| anything else | no | becomes a case- or event-level attribute (detected automatically, editable in the wizard) |

## Dataset settings

On **Data → Settings** you decide, per dataset, what "complete" means (end activities, required activities),
which column identifies the student, where the semester comes from, and which users are instructors.
**Roster** (optional) lists the class, e.g. `LEARN-701..750, LEARN-760`; students on it without any activity show as
*not started* on the cohort page.

## Samples

`samples/` holds synthetic P2P and MTO logs for ~50 students each (client 204 and BPRO client 101 style), plus
Order-to-Cash and Make-to-Stock logs for 40 students each,
with deliberate problems listed in `samples/expected_issues.json`. `sample_*_sap_tables.zip` hold the same
data as synthetic SE16N-style SAP tables, to try the SAP pipelines.
Regenerate everything with `make samples`.

## Status

- [x] Milestone 1: upload wizard, data-quality report, case and event tables, global filters, EN/DE, light/dark
- [x] Milestone 2: process map (frequency/performance, activity and path coverage, happy path, click-through to cases, table view), variant explorer
- [x] Milestone 3: overview dashboard (tiles, cases per month/semester, top issues), KPI library from `config/kpis.yaml`, KPI builder without code, breakdowns and trends, click-through to cases
- [x] Milestone 4: target model (BPMN 2.0 upload or step editor, BPMN download), conformance per case with pm4py alignments, deviation classes, allowed repetitions per step, conformance filter and overview tile
- [x] Milestone 5: student view (search, traffic light, checklist, actual-vs-target swimlane, diagnosis with SAP documents and transaction codes, cohort comparison, CSV and print/PDF), YAML diagnosis rules, cohort table with heatmap
- [x] Milestone 6: raw SAP tables → event log (zip/Excel/CSV import, table preview and renaming, YAML process templates for P2P, O2C, MTO and MTS, template detection, preview with step-by-step counts, checks and data quality, build and rebuild in place, own templates upload)
- [x] Milestone 7: root cause analysis (factors ranked by excess cases, lift and significance, attribute strength, small decision tree, drill-down and apply-as-filter), PDF reports for a student and the cohort, Docker, 404 page, screenshots

## Process map notes

- **Happy path** = the most common sequence among complete, non-instructor cases, with repeats collapsed and each activity listed once.
  Loops such as goods receipt → invoice → goods receipt (partial deliveries) still appear on the map.
- **Activities slider** hides the least frequent activities; edges are recomputed around them (A → hidden B → C becomes A → C).
- **Paths slider** keeps the most frequent paths up to the chosen share of transitions. Each activity keeps at least its strongest
  incoming and outgoing path, and the happy path is always shown, so the map never falls apart.
- Line thickness = frequency, colour = median time between the steps (green fast → red slow, log scale). Exact numbers are in the
  labels, tooltips and the table view.

## KPIs

The predefined KPIs live in `config/kpis.yaml`. Each one names its activities by regular expression
(for example `^create purchase order`), so the same file works for any client's naming; KPIs whose
activities are missing from a dataset are hidden. Mark a KPI `issue: true` to list it under "Top issues"
on the overview. KPIs built in the app are stored per dataset in the local database.

## Target model and conformance

On the **Conformance** page, either upload a BPMN 2.0 file (from Signavio, bpmn.io, Camunda Modeler, …) or click
**Build from happy path** and edit the steps. Task names must match the activity names in the event log
(case and spacing are ignored); the page lists model steps it cannot find and log activities the model does not contain.
Untick a log activity to leave it out of the check (e.g. `Change Purchase Order`). Both samples come with a target model.

Every distinct variant is aligned once with pm4py (A* alignments on the model's Petri net), and the result applies to all
cases of that variant. Deviations are classified as:

| Class | Meaning |
|---|---|
| Missing step | A model step the case never did. "Case stopped before this step" when it comes after the last event. |
| Wrong order | The step was done, but not where the model expects it (e.g. invoice before goods receipt). |
| Extra / repeated step | Done more often than its *allowed times*, or not part of the model at all. |
| Reversal / cancellation | Activity matching the dataset's reversal pattern (default `revers\|cancel\|storno\|stornier`). Redoing the step right after a reversal is the fix and is not counted again. |

**Allowed times** (Expected steps table): how often a step may occur before it counts as repeated. It defaults to 1, or
unlimited for steps on a loop of the BPMN. In the P2P case study, for example, 3 RFQs, 3 quotations and 2 rejections are
normal; **Use typical counts from the data** fills in the median of complete cases. Fitness is 1 − (deviations ÷ (trace
length + shortest model path)), so 1.0 means exactly as modelled.

## Student view and cohort

**Students** finds a student by full ID (`LEARN-703`), by number alone (`703`, `09`), or by an SAP document number (a PO,
requisition, delivery …). It shows:

- a **traffic light**: complete · complete with issues (a high or medium issue) · incomplete · not started;
- the **diagnosis** in plain language, naming the SAP document and the transaction code that fixes it;
- the **expected steps** (from the target model, or the happy path when there is none), each ✓ done, ✗ missing,
  ⚠ wrong order, ↻ repeated or ⟲ reversed, with time, SAP user and document numbers;
- **actual vs. target**: the alignment as two lanes, scrolled to the first deviation;
- a **comparison with the cohort** (throughput time and number of steps against the 10th–90th percentile and median);
- **PDF** (a generated report for tutoring: status, diagnosis with fixes and transaction codes, checklist, cohort
  comparison and all events, in the current language), **CSV** (semicolon-separated in German, for Excel) and
  **Print** (navigation and filters are left out).

When a student has several attempts, the latest complete one is shown; pick another under *Attempt*.

**Cohort** lists every student with status, share of expected steps done, issues by severity, throughput time and last
activity, plus a heatmap of students × expected steps. The status tiles filter the table; click a student to open their view.
**Stuck** students (not finished and no activity for more than 7 days, counted to the latest event of their semester)
get a clock marker and can be filtered; change the number of days under *Data → Settings*.
**PDF** downloads the cohort overview (landscape, students × steps with letters OK / X / – / ! so it also reads in
black and white) for the current filters.

**Wrong diagnosis?** Each issue has a *Wrong* button (with an optional comment). The issue is then left out of the
status, the cohort and the PDF, and is listed under "marked as wrong" with *Undo*. The **Rules** page shows, per rule,
how often it fires, how often it was marked wrong, and the comments, so bad rules stand out.

### Diagnosis rules (`config/diagnosis.yaml`)

The rules are plain YAML; edit the file and reload the page. Each rule has an `id`, a `type`, a `severity`
(high/medium/low), a `message` in English and German, and optionally a `fix` and a `tcode`. Activity names are regular
expressions, and a rule whose activities are not in a dataset is skipped, so one file serves P2P, MTO and other processes.

| `type` | Fires when | Example |
|---|---|---|
| `missing` | `activity` never happens, although `when` did | PO without purchase requisition |
| `order` | `then` happens before `first` | invoice before goods receipt |
| `max_repetitions` | `activity` happens more than `max` times | more than 3 RFQs |
| `max_duration` | time from `from` to `to` exceeds `max` (`24h`, `90min`, `3d`) | long gap between PO and goods receipt |
| `zscore` | throughput, number of events or a gap is more than `z` robust standard deviations above the cohort | unusually slow case |
| `deviation` | a conformance deviation matches `match: {class, detail, activity}` | operation not confirmed |

Messages can use placeholders: `{document_number}`, `{anchor_document}`, `{user}`, `{date}`, `{duration}`,
`{cohort_median}`, `{count}`, `{limit}`, `{after}`, `{expected_after}`, `{tcode}`, and named groups from the activity
pattern (`(?P<op>\d+)` → `{op}`). A rule can `suppress` the generic deviation sentences it explains better, so each
problem is reported once. Example:

```yaml
- id: po_without_pr
  type: missing
  activity: "^create purchase requisition"
  when: "^create purchase order"
  severity: high
  message:
    en: "PO {anchor_document} was created without a purchase requisition."
    de: "Bestellung {anchor_document} wurde ohne Bestellanforderung angelegt."
  fix:
    en: "Create the requisition and then the PO with reference to it."
    de: "Erst die Bestellanforderung anlegen, dann die Bestellung mit Bezug darauf."
  tcode: ME51N
```

The `tcodes` list at the top of the file maps activities to transaction codes for rules that do not name one.
A broken rule file is reported on the page with the rule and the problem, instead of failing silently.

The **Rules** page also edits this file: *Try on this dataset* runs the edited rules without saving and shows the new
counts next to the current ones; *Save* writes the file after checking it and keeps the previous version in
`data/backups/`.

## Root cause analysis

**Root Cause** answers "what do the cases with this problem have in common?". Pick an issue: a KPI (e.g. *Incomplete
cases*), a diagnosis rule (split by step when the rule covers several, e.g. *stopped after the PO*), or any activity
that is present or missing. StudentFlow then compares the cases with and without it across every case attribute
(semester, vendor, customer, material …), the month, SAP users other than the student, and optional activities.

- **Factors** are ranked by *excess cases*: how many more issue cases a group has than the overall rate predicts.
  Each row shows the group's share (bar, with the overall rate marked), the share in all other cases, **lift**
  (share ÷ share elsewhere), the difference in percentage points, and whether it could be chance (Fisher's exact
  test, shown as text and icon). Groups below a minimum size (shown above the table) are left out. Numbers are split into quartiles;
  ID-like columns are skipped; a code and its name that select the same cases are shown as one factor.
- **Which attributes matter** ranks whole attributes by Cramér's V.
- **Decision tree**: up to three levels of attribute splits, each leaf at least 5 % of the cases, splits that barely
  change the share are pruned. It is a summary, not a model to predict with.
- Every factor and tree node opens its cases; **Apply as filter** carries the issue or the factor to the other pages.

On the O2C sample, the planted pattern (customer *Rocky Mountain Bike Shop* rarely pays in the summer semester) comes
out on top: 8 of 10 orders incomplete vs. 3 % elsewhere, lift 3.6, and it is the tree's first split.

The issue list comes from `config/kpis.yaml` and `config/diagnosis.yaml`; a rule's `name: {en, de}` is its label.

## Student self-check (`/check`)

Students open `http://<this machine>:5173/check` (a separate page with no tutor navigation), pick the exercise and type
their ID (`04`, `4`, `BPRO-04`, `703`, `LEARN-703` are all read the same way). They see:

- their status and a checklist of steps with date, time and SAP document;
- one card per issue: what is wrong, the **transaction code** (click to copy) and its name, the steps to fix it with
  their own documents filled in ("Enter your delivery 80000104"), how to check it worked, and what to do first;
- a **help bot**. It is rule-based, with no AI and no tokens: it matches the question against the knowledge base by
  keyword, transaction code and typo-tolerant word matching (EN and DE). Answers always have the same shape:
  *Transaction / Enter / Then / Check / Common mistake*. Pasted SAP error messages are recognised. When nothing
  matches, it says "I can't answer that one. Please ask your tutor in the next session." and saves the question,
  without the student ID, for the tutor.

**Knowledge base:** `config/kb/*.yaml`, one file per exercise, linked to diagnosis rules (`rules:`) or checklist steps
(`activity:` regex). The seeded entries come from the case-study PDFs only. Where a PDF does not say, an entry is marked
`needs_review: true` and students see "Ask your tutor if unsure". The GBI case studies give menu paths, not
transaction codes, so those files use the SAP standard code for each path (noted at the top of each file). SAP
field labels stay English in the German texts, as in the SAP GUI used in class.

**Tutor page (Self-check in the navigation):** edit entries with EN and DE side by side (saved back to the YAML file,
with a backup in `data/backups/`; comments in the file are not kept). The page also lists the questions the bot could
not answer, each with *Create entry from this*, and shows counts: lookups per day, top issues, and most-asked
transactions. No student IDs are stored for any of these.

**Settings** (`config/selfcheck.yaml`, or `SF_<NAME>` environment variables):

| Setting | Default | |
|---|---|---|
| `SELF_CHECK_ENABLED` | `false` | When off, `/check` only says the self-check is not active |
| `SELF_CHECK_DATA_MODE` | `demo` | `demo` reads only the sample datasets; `real` reads imported data |
| `LOOKUPS_PER_MINUTE` | `10` | Per browser session |
| `TUTOR_CONTACT` | empty | Shown after "ask your tutor" (e.g. an office hour) |
| `HELP_BOT_LLM_ENABLED` | `false` | Not implemented; the bot never calls an external service |

The page never lists or suggests IDs; an unknown ID only gets "No data found for this ID".

### Before using it with real student data

There is no login yet. In `real` mode, **anyone who knows a student ID can see that student's diagnosis**. The tutor UI
shows a warning banner, and the server logs one at startup. Use real mode only on a local machine during tutoring.
The next step, before wider use, is:

1. **Login.** Each student sees only their own result. The code has one place for this:
   `StudentIdentityProvider.current_student()` in `backend/src/studentflow/selfcheck.py`. It currently trusts the
   typed ID; a login would return the signed-in student instead.
2. **Pseudonymisation.** Store a keyed hash instead of the student ID, so an export or a backup does not name anyone.
3. **Deletion per semester.** Remove a semester's events and logs once grades are final.

These come first because student IDs, along with what each student got wrong, are personal data. Without a login the
ID is the only "password", and IDs follow a pattern anyone can guess.

## Event log from raw SAP tables

**Data → From SAP tables** builds the event log directly from SE16N exports. Upload `.xlsx`/`.csv` files or a `.zip` of
them. The table name comes from the file name (`SE16N_204_EKPO.xlsx` → `EKPO`). StudentFlow then:

1. lists the tables with row counts; you can look at the rows, rename a table or remove it;
2. picks the process template that fits the tables, and says which tables are missing. The shipped templates cover
   Procure-to-Pay, Order-to-Cash, Make-to-Order and Make-to-Stock; you can add your own;
3. shows a preview: cases and events, how many rows each activity came from, warnings, consistency checks
   (e.g. student number in the material matches the creator), the data-quality report and an example case;
4. builds the dataset. It carries the template's settings and target model, so the analysis pages work at once.
   After adding or renaming tables, **Rebuild** on the Data page updates it in place; your settings are kept.

The templates are YAML (`config/pipelines/p2p.yaml`, `o2c.yaml`, `mto.yaml`, `mts.yaml`). To add another SAP process, copy one, change it
and upload it on the page. No code change is needed. The format is described in
[`config/pipelines/README.md`](config/pipelines/README.md). Some rules the shipped templates follow:

- Creation times in EKPO and EBAN are UTC. CDHDR, EKBE, MATDOC and JCDS are SAP system time (Europe/Berlin).
- BSAK only has a clearing date. Payments are set to 23:59:59 and flagged `date_only`.
- RFQ collective numbers (SUBMI) are reused, so only RFQs before the PO count.
- MTO documents link to the sales order through their account assignment (EBKN/EKKN-VBELN, AFPO-KDAUF). When that
  is empty, a document goes to the same student's latest sales order created before it. The preview reports how
  many rows were assigned this way.

**Exports from SE16 "list display".** Excel files saved from SAP's list view have a title row and field labels
(`Order`, `Entered By`) instead of technical names. StudentFlow finds the header row and maps the labels to field
names per table (`config/sap_labels.yaml`; matching is case-sensitive because RESB has both `Mvt` and `MvT`). Add a
line there when a label is not recognised. The table list shows how many columns were mapped.

The MTS template also reads exports without MATDOC (goods movements from MSEG, dated through BKPF), without the
confirmation entry time (AFRU-ERZET) and with an incomplete status history (release date from AFKO, delivery from
JEST + AFPO). Events dated this way get a fixed end-of-day time and `date_only = yes`. For exact times, export MATDOC
(or MKPF), AFRU with ERZET, the full JCDS and MAKT. The target model is only attached when every one of its steps
occurs in the data; otherwise the preview says which are missing.

Each dataset built from tables records the template version (a hash, shown next to the template on the Data page),
so a dataset can be traced to the template that built it.

On the course's client-204 export (EKPO, EKKO, EBAN, CDHDR, EKBE, BSAK, LFA1), the P2P template gives the same
156 cases and 1,995 events as the course's combined log. Case, activity, timestamp, user and document all match.
`tests/test_pipeline.py` checks this when the file is on the machine. It also checks that every template rebuilds
its sample log from the sample tables.

## Live SAP connection (Data → SAP connections)

StudentFlow can read the tables directly from SAP over RFC on a schedule, instead of SE16N exports, or from a folder
that receives SE16N exports. Delta runs read only new and changed rows; a run that fails keeps the previous event log.
Each dataset loaded this way shows "Data as of 14:05 (client 204)" in the header and in the self-check.

- **Read-only.** The tool may call only `RFC_PING`, `RFC_SYSTEM_INFO`, `DDIF_FIELDINFO_GET` and `RFC_READ_TABLE`.
  The allow list is enforced in code and covered by a test.
- **Filtered.** Every table is filtered to the exercise documents through the template's `source:` block, and only the
  listed fields are read.
- **Passwords** go to the system keyring or `.env`. They are never shown, logged or stored in DuckDB.
- **Self-check.** Connecting live does not change self-check: it stays in demo mode unless a tutor switches it to real
  data.
- **More docs.** Setup, the SAP NW RFC SDK and PyRFC install, and troubleshooting are in
  [docs/sap_connection.md](docs/sap_connection.md). A one-page authorization request to forward to the SAP admin is in
  [docs/sap_admin_request.md](docs/sap_admin_request.md).

## Speed

Measured on a synthetic log of 100,000 events (7,700 cases): import 0.8 s; filter changes on overview, map, variants,
KPIs, cohort, cases and root cause each answer in under 0.3 s. The full diagnosis is computed once per dataset in the
background after import and cached.

## Changelog

### 1.0.0 – 2026-12-20
- Packaged app for Windows and macOS (Apple silicon): double-click, browser opens, Quit button, data in the
  app-data folder, Copy diagnostics, START_HERE.pdf.
- Student page: the process map of each sales order next to the material list; click an activity for its SAP
  documents (quantities, vendor, net value, goods receipt and order status, transaction to open them).
- The synthetic course sample builds its event log too; new SAP connections default to HTTPS when the RFC SDK
  is missing; clearer message when the SAP port is blocked.

### 0.1.0
- Course view, live SAP loading (RFC, SOAP-RFC over HTTPS, HANA), event logs from raw SAP tables, process map,
  variants, conformance, KPIs, student and cohort views, root cause analysis, student self-check.
