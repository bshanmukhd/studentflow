# Request for SAP admin: read-only RFC user for StudentFlow

**Purpose.** StudentFlow is a local process-mining tool for the SAP exercises. It reads exercise documents (Global
Bike client 204, BPRO client 101) to show tutors where students got stuck. The data stay on the tutor's computer.

**Access is read-only.** The tool calls only the four function modules below. It does not call BAPIs, batch input or
any function module that writes; this is enforced in code and covered by a test. Every table read is filtered to the
exercise documents, and it reads only the fields it needs.

## User

- **User type:** System (B), so there is no password expiry and no dialog logon. Communication (C) also works.
- **Clients:** 204 and 101, either the same user in both or one user per client.
- **Access:** an RFC connection through the university VPN.

## Authorizations

**S_RFC**

- `RFC_TYPE` = FUGR
- `ACTVT` = 16
- `RFC_NAME` = `SYST`, `SRFC`, `SDIFRUNTIME`, `SDTX`

| Function module | Function group |
|---|---|
| RFC_PING | SYST |
| RFC_SYSTEM_INFO | SRFC |
| DDIF_FIELDINFO_GET | SDIFRUNTIME |
| RFC_READ_TABLE | SDTX |

**S_TABU_NAM**

- `ACTVT` = 03 (display)
- `TABLE` = the tables below

If your system uses table authorization groups instead, grant `S_TABU_DIS` with `ACTVT` = 03 for the groups of these
tables.

| Client | Process | Tables |
|---|---|---|
| 204 | Procure-to-Pay | EKPO, EKKO, EBAN, EKBE, CDHDR, BSAK, LFA1 |
| 204 | Order-to-Cash | VBAK, VBAP, KNA1, CDHDR, LIPS, LIKP, MATDOC, VBRP, VBRK, BSAD |
| 204 | Make-to-Stock | AUFK, AFPO, AFKO, MAKT, JCDS, JEST, AFRU, MATDOC |
| 101 | Make-to-Order | VBAP, VBAK, MARA, MARC, MAKT, MAST, STKO, STPO, EBAN, EBKN, EKPO, EKKO, EKKN, AFPO, AUFK, AFKO, AFVC, CRHD, JEST, JCDS, AFRU, MATDOC, LIPS, LIKP, VBRP, VBRK |

The full list is 32 tables: AFKO, AFPO, AFRU, AFVC, AUFK, BSAD, BSAK, CDHDR, CRHD, EBAN, EBKN, EKBE, EKKN, EKKO, EKPO,
JCDS, JEST, KNA1, LFA1, LIKP, LIPS, MAKT, MARA, MARC, MAST, MATDOC, STKO, STPO, VBAK, VBAP, VBRK, VBRP.

From the business partner tables (LFA1, KNA1), the tool reads only the number and name of the partners on the exercise
documents, which are Global Bike demo partners. It reads no address or contact data.

## Load on the system

- By default, one run every 15 minutes, Mon–Fri 07:00–20:00. The schedule is configurable and can be paused.
- Delta runs read only rows changed since the last run, in chunks of 10,000 rows.
- A full reload runs only on request, or optionally once a week at night.

## Contact

[Name, chair, e-mail]
