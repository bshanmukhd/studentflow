# Live SAP connection

StudentFlow can read the exercise tables straight from SAP S/4HANA over RFC. It does not need manual SE16N exports.
It reads on a schedule, loads only new and changed rows, and rebuilds the event log, KPIs and diagnoses after each run.
The data stay on this computer.

**Read-only.** The code may call only four function modules, and the allow list is enforced in
`backend/src/studentflow/connectors.py`:

| Function module | Function group | Used for |
|---|---|---|
| `RFC_PING` | SYST | connection test |
| `RFC_SYSTEM_INFO` | SRFC | system ID, release and time zone |
| `DDIF_FIELDINFO_GET` | SDIFRUNTIME | field lengths and types, and a check that the fields exist |
| `RFC_READ_TABLE` | SDTX | reading table rows |

Any other function module raises an error before anything is sent to SAP. A test checks this:
`backend/tests/test_sap.py::test_only_allow_listed_function_modules_can_be_called`. The code contains no BAPI, no
batch input and no RFC call that writes.

### Three routes

Pick the route per connection under **Data → SAP connections → Source**. Loads, delta, schedule, table check and the
event log are the same for all three; a folder of SE16N exports stays available as a fallback.

| Route | Needs | Read-only because |
|---|---|---|
| **SAP over RFC** | the SAP NW RFC SDK and PyRFC (section 1); application server, system number | only the four function modules above |
| **SAP over HTTPS (SOAP-RFC)** | no SDK; the HTTPS port, and the ICF service `/sap/bc/soap/rfc` active (SICF) | the same four function modules, sent as SOAP over HTTPS with basic auth |
| **SAP HANA database (SQL)** | a HANA *database* user with SELECT on the SAP schema; HANA host, SQL port, schema (e.g. `SAPHANADB`) | only `SELECT`, every query bound to the client (`MANDT = ?`), every filter value a bind parameter, only the template tables |

HANA notes: field types come from the ABAP dictionary (`DD03L`). S/4 compatibility views such as `BSAK` and `BSAD` are
read from their replacement object (`DD02L-VIEWREF`), because the database table behind the old name is empty in
S/4HANA. SAP application users (like a course's `CAE-…` user) usually have no database login; then HANA logon fails
and RFC or HTTPS is the route to use.

The password for any route is entered once in the form (stored in the system keyring) or set in `.env` as
`SF_SAP_<ID>_PASSWD` or, shared by all connections, `SAP_PASSWORD`. See `.env.example`.

## 1. Install the SAP NW RFC SDK and PyRFC

The app installs and runs without the SDK. Without it, only **folder connections** work: a folder that receives
SE16N exports. The SAP connections page then shows a notice.

1. **Download the SDK.** You need an SAP S-user.
   - Go to SAP Support Portal → Software Downloads and search for *SAP NW RFC SDK 7.50*. See SAP Note 2573790.
   - Pick the latest patch for your OS: Windows x64, Linux x86_64, or macOS (arm64 for Apple silicon, x86_64 for Intel).
2. **Unzip it** to a fixed place, e.g. `C:\nwrfcsdk`, `/usr/local/sap/nwrfcsdk` or `~/sap/nwrfcsdk`.
3. **Set the environment variables:**

   | OS | Variables |
   |---|---|
   | Windows | `SAPNWRFC_HOME=C:\nwrfcsdk`, and add `C:\nwrfcsdk\lib` to `PATH` |
   | Linux | `SAPNWRFC_HOME=/usr/local/sap/nwrfcsdk`. Also create `/etc/ld.so.conf.d/nwrfcsdk.conf` containing `/usr/local/sap/nwrfcsdk/lib`, then run `sudo ldconfig` |
   | macOS | none; after step 4, link PyRFC to the SDK folder (below) |

4. **Install PyRFC** into the backend environment:

   ```bash
   cd backend && uv pip install pyrfc==3.3.1
   ```

   On macOS, then tell PyRFC where the SDK is (`DYLD_LIBRARY_PATH` does not reach programs started by `make`):

   ```bash
   SO=$(ls .venv/lib/python3.12/site-packages/pyrfc/_cyrfc*.so)
   install_name_tool -add_rpath ~/sap/nwrfcsdk/lib "$SO" && codesign -f -s - "$SO"
   ```

   SAP no longer maintains PyRFC actively. If there is no wheel for your Python version, pip builds it from source
   using the SDK headers, which needs a C compiler and Cython. PyRFC is not in `uv.lock` because it cannot be
   installed without the SDK. `make` keeps it; a plain `uv sync` removes it (use `uv sync --inexact`).
5. **Check it.** Run `uv run python -c "import pyrfc"`. Then restart StudentFlow. The notice on Data → SAP connections
   disappears.

## 2. Set up a connection

Go to **Data → SAP connections → Add connection**, with one connection per client.

| Client | Content | Templates |
|---|---|---|
| 204 | Global Bike: MM, SD, PP (make-to-stock) | Procure-to-Pay, Order-to-Cash, Make-to-Stock |
| 101 | BPRO make-to-order | Make-to-Order |

- Fields: application server (`ashost`), system number (`sysnr`), client, user, language, and optionally a SAProuter
  string.
- **Password:**
  - Entered in the form, it goes to the operating system's keyring (macOS Keychain, Windows Credential Manager,
    Secret Service on Linux) under the service `studentflow-sap`.
  - Alternatively, put it in `.env` at the repository root as `SF_SAP_<ID>_PASSWD=...`. The ID is shown on the
    connection card. `.env` is in `.gitignore`.
  - The password is never shown again, never logged, and never written to DuckDB or to exports.
- **Test connection** logs on and shows the system ID, release, client and time zone. It also reads one row of the
  first table.
- **Check authorizations** tries a one-row read of the key fields of every table in the selected templates. It lists
  which reads work, and for those that fail, which authorization is missing.
- **Schedule:**
  - Defaults: every 15 minutes, Mon–Fri 07:00–20:00.
  - Optionally, a weekly full reload (Sunday 03:00).
  - The overlap window defaults to 1 day.

Each connection and template gets one dataset in the dataset picker. The header shows *Data as of 14:05 (client 204)*.
The student self-check shows the same line.

## 3. What is read

The tables, fields and filters live in each template's `source:` block, in `config/pipelines/<template>.yaml`:

```yaml
source:
  tables:
    EKPO:
      key: [EBELN, EBELP]
      fields: [MATNR, MENGE, LOEKZ, CREATIONDATE, CREATIONTIME, ...]
      where: ["MATNR LIKE 'CHLK1%'"]               # an anchor: filtered on its own
      delta: {fields: [CREATIONDATE, CREATIONTIME], tz: UTC}
    EKBE:
      key: [EBELN, EBELP, ZEKKN, VGABE, GJAHR, BELNR, BUZEI]
      fields: [BWART, MENGE, CPUDT, CPUTM, ...]
      where_from: {EBELN: EKPO.EBELN}              # only rows for POs read from EKPO
      delta: {fields: [CPUDT, CPUTM], tz: system}
```

Rules:

- Every table needs `key` and `fields`. Only these fields are read; there is never a `SELECT *`.
- Every table needs a `where` filter, a `where_from` filter, or both. A table without one is refused with an error.
- `reread: true` reads a table without delta fields again on every run (JEST and AFRU: an order's
  status changes and confirmations are cancelled without a new date).
- `optional: true` lets the run go on when the table cannot be read, e.g. without access to AFVC. The course pages then
  name the missing table; once access is there, the next run reads it in full.
- When a template asks for more fields than a table was loaded with, the next run reads that table in full again.
- Tables are read in dependency order: anchors first (EKPO, VBAK, AUFK, VBAP), then the tables filtered by their
  keys. Loops are refused.
- Business partner tables (LFA1, KNA1) are read only for partners that appear on the exercise documents, and only
  their number and `NAME1`. These are Global Bike demo partners. No address or contact fields are read.

`RFC_READ_TABLE` limits are handled in the connector:

- **512-character rows.** Fields are split into batches under 512 characters, each batch carries the key, and the
  batches are joined on the key.
- **WHERE lines of at most 72 characters.** Conditions are wrapped without breaking a literal.
- **Long IN lists** are split into calls of 100 values.
- **Reading.** Rows are read in chunks of 10,000 with `ROWSKIPS`/`ROWCOUNT`. Values are cut by the offsets SAP
  returns, so a `|` inside a value does no harm.
- **Type conversion:**
  - dates `YYYYMMDD` → `YYYY-MM-DD`, with `00000000` → empty;
  - times `HHMMSS` → `HH:MM:SS`;
  - trailing minus → leading minus;
  - document numbers stay text with their leading zeros.

## 4. Delta loads

- **High-water mark.** A mark is kept per connection, template and table (`sap_hwm` in DuckDB): the newest date and
  time of the table's `delta` fields. A delta run reads rows with a date ≥ mark − overlap (default 1 day) and upserts
  them by key, so the overlap never creates duplicates.
- **Time zones.** EKPO/EBAN `CREATIONDATE/CREATIONTIME` are UTC. The other date fields are in SAP system time; the
  connection test shows the system time zone. Each mark is stored and compared in its field's own zone (`tz: UTC` or
  `tz: system`).
- **New anchors bring their dependants.** For example, a new PO gets its EKKO, EKBE, CDHDR, BSAK and LFA1 rows in the
  same run.
- **Changed old documents.** A new EKBE, CDHDR, MATDOC or JCDS row for an older document makes the run re-read
  that document's anchor and parent rows. Examples: a reversed goods receipt, or a deletion flag set on an old PO.
- **Full reload.** Use the button or the weekly schedule. It reads everything again and shows row counts before and
  after, per table.

## 5. Runs

- **Order of a run:** extract → build the event log in memory → write the raw tables and high-water marks in one
  transaction → rebuild the dataset (KPIs, conformance and diagnoses follow from it).
- **Failures.** If any step fails, the run is marked failed and the previous event log stays as it was.
- **One run at a time.** Each connection runs at most once at a time; a run that comes due while one is going is
  skipped and logged.
- **Logs** contain row counts and timings only: no passwords, no table contents, no student IDs.
- **Data status.** The SAP connections page shows, per connection:
  - the last successful run, the next run and the duration;
  - rows per table, high-water marks and the last error;
  - the last 50 runs.

## 6. Add a client or a template

- **New client:** add a connection and tick the templates that client holds.
- **New template:** copy a template in `config/pipelines/` and add a `source:` block. Filter the anchor table on what
  identifies the exercise data, usually a material prefix (`MATNR LIKE 'XYZ%'`) or the creating user.
  - Put every other table on `where_from` from a table read before it.
  - Add `delta` to tables that get new rows over time.
  - The test `test_all_templates_have_valid_filtered_source_blocks` checks the block.
- **Request authorizations:** add the new tables to `S_TABU_NAM` (see `docs/sap_admin_request.md`).

## 7. Troubleshooting

| Message | Cause | What to do |
|---|---|---|
| *SAP NW RFC SDK / PyRFC is not installed* | `import pyrfc` fails | Follow section 1. On macOS, check the link to the SDK folder (step 4). |
| *Logon failed: check user and password* | wrong password, locked user, or wrong client | Test the same user in SAP GUI. Re-enter the password and save. |
| *No authorization for table X (S_TABU_NAM)* | `RFC_READ_TABLE` refused the table | Ask the admin to add table X to `S_TABU_NAM` (activity 03). |
| *No authorization for function module F (S_RFC, function group G)* | the RFC user lacks `S_RFC` | Ask the admin to add function group G. |
| *SAP not reachable* | VPN is off, or wrong host or system number | Connect the VPN and check `ashost`, `sysnr` and the SAProuter string. Network errors are retried 3 times with backoff. |
| *DATA_BUFFER_EXCEEDED* | a row is still over 512 characters | Rare (e.g. long text fields). Remove the field from the template. |
| *no field X* | the field does not exist in this release | Fix the field name in the template. |

### Tests

- `uv run pytest tests/test_sap.py` runs everything against a mock SAP and needs no network.
- The SE16N consistency test compares a filtered load with the exports in `data/se16n_reference/`
  (156 cases, 1,995 events, identical activity counts) and is skipped when that folder is missing.
- The two live tests run only when `SF_SAP_TEST_ASHOST`, `SF_SAP_TEST_SYSNR`, `SF_SAP_TEST_CLIENT`,
  `SF_SAP_TEST_USER` and `SF_SAP_TEST_PASSWD` are set and PyRFC is installed.
