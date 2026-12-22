---
name: workload-insights
description: Builds Discovery from SQL Server Extended Events `.xel` captures, Teradata DBQL metrics CSV exports, Redshift SYS_QUERY_HISTORY CSV exports, or Vertica `v_monitor.query_requests` CSV exports by running `scai assessment workload-insights --input <file>`. Reads inputs in place.
parent_skill: assessment
license: Proprietary. See License-Skills for complete terms
---

# Discovery

Thin, non-interactive wrapper over `scai assessment workload-insights`. The
parent supplies absolute input paths. The command streams them and writes
timestamped JSON under the project. Never parse or rewrite the input or the
JSON. Never copy input files into the project. Never ask the user questions.

- **Supported dialects:** SQL Server, Teradata, Redshift, and Vertica. Any other dialect
  aborts with `ASM0034`; report `skipped`, not an error.
- **SQL Server input:** one or more binary Extended Events `.xel` files.
  Rollover files from the same capture are separate `--input` arguments. Any
  filename works.
- **Teradata input:** one or more uncompressed `.csv` files of DBQL request
  metrics. Split files are separate `--input` arguments. Any filename works.
  Do not pass statement text.
- **Redshift input:** one or more uncompressed `.csv` files of `SYS_QUERY_HISTORY`
  request metrics. Split files are separate `--input` arguments. Any filename
  works. Do not pass statement text.
- **Vertica input:** one or more uncompressed `.csv` files of
  `v_monitor.query_requests` request metrics, exported with `vsql` as in
  `references/vertica-query-requests.sql`. Split files are separate `--input`
  arguments. Any filename works. Do not pass statement text (`request`).
- The project's dialect selects the reader. A `.xel` on a Teradata, Redshift, or
  Vertica project, a CSV on a SQL Server project, or a metrics CSV missing a required
  column fails with `ASM0032` / `ASM0033`; report the message as `error`.

## Run

SQL Server, one `--input` per rollover file:

```bash
scai assessment workload-insights \
  --input /abs/path/WorkloadReport_XE_0.xel \
  --input /abs/path/WorkloadReport_XE_1.xel
```

Teradata, one `--input` per export file:

```bash
scai assessment workload-insights \
  --input /abs/path/querylogs.csv
```

Redshift, one `--input` per export file:

```bash
scai assessment workload-insights \
  --input /abs/path/querylogs.csv
```

Vertica, one `--input` per export file:

```bash
scai assessment workload-insights \
  --input /abs/path/query_requests.csv
```

Run from `project_dir`. The command writes:

`<project_dir>/artifacts/assessment/workload-insights-YYYYMMDD_HHMMSS.json`

## Sub-agent contract

The parent assessment skill runs this command itself during a full
assessment. When invoked standalone, call `configure()` with `project_dir`
from the parent's context block. Take no user prompts. On completion return JSON only:

```json
{
  "sub_skill": "workload-insights",
  "status": "ok",
  "output_json": "<absolute path to workload-insights-*.json>",
  "summary": "<one line: databases, total events, user executions, errors>",
  "error": null
}
```

- Unsupported dialect (`ASM0034`): `status` `"skipped"`, `output_json` `null`,
  `error` `null`.
- Any other failure: `status` `"error"`, `output_json` `null`,
  `error` `"<message>"`.
- A large-file or long-running parse message on stdout is not an error. Exit
  code 0 plus a written artifact means `"ok"`; fold the message into `summary`.
- Skipped-row warnings from a Teradata export are not an error either. Exit
  code 0 plus a written artifact means `"ok"`; note the skipped rows in
  `summary`.
- Do not include SQL text, parameters, or error messages in the response.

## Reference

These files hold the copy the **parent** pastes when the user chooses to
provide files later. This sub-skill never runs any of them.

- `references/create-extended-events-session.sql` — SQL Server starter session
  SQL. `CREATE` leaves the session stopped; the user reviews all values,
  replaces `YourDatabase`, and explicitly runs the commented `STATE = START`.
- `references/teradata-probe.sql` — four statements that find the DBQL table
  the user can actually read.
- `references/teradata-fallback.sql` — the request-metrics `SELECT` the user
  runs against that table and exports to CSV.
- `references/redshift-sys-query-history.sql` — the request-metrics `UNLOAD` the
  user runs against `SYS_QUERY_HISTORY` and exports to CSV.
- `references/vertica-query-requests.sql` — the request-metrics `SELECT` the user
  runs against `v_monitor.query_requests` with `vsql` and exports to CSV.
