---
name: etl-validate
description: Run scai test etl-validate to compare live ETL pipeline output (SSIS/Informatica natively, any platform via an external_command opt-in) against the converted Snowflake output. When the validate flow dispatches validateEtl, the CLI stamps codeStatus.validateEtlValidate — confirm that stamp, then transition_status advance so TASK_EVENTS get an advanced row (do not invent green/red from narration). With no dispatched task, run the CLI and report its summary; call no transition_status.
parent_skill: migrate-etl
license: Proprietary. See License-Skills for complete terms
---

# ETL Validate

Runs `scai test etl-validate --platform <platform>` against a single ETL code unit, verifying that the original source package and its Snowflake equivalent produce identical output. Requires the ETL unit to be **deployed** and a **test YAML** to exist for it.

This skill is the interactive executor for `validateEtl` on `etl_flow: validate` (a walker follows `walkers/etl/validate.md`); the stabilize route has no validation task, so on it no task dispatches this skill. The machine chooses the task and its preconditions; confirm only that task's stamp. Do not write the legacy `codeStatus.etlValidate` field.

**Standalone (no dispatched task).** Only off the validate flow does nothing dispatch this skill: on the stabilize route, or for a deployed unit the validate flow never seeded. A unit whose `extensions.tasks.seedEtlTests` reads completed is on the validate flow and its task is `validateEtl`, even when a user asks for the comparison directly: run Step 0a and Step 3 as for a dispatch. Standalone, confirm `cloudStatus.deployment` reads completed and a test YAML exists, run the CLI (Steps 1-2), and report the result from its summary. Skip Step 0a and call no `transition_status` in Step 3 or Step 5: there is no task to advance, and advancing `validateEtl` would route a failure into the fix loop, which the stabilize route does not enter from here. A failed comparison is reported to the user, not repaired.

**Deploy, the test YAML, and connections are all enforced by the state machine, not this skill.** Each dispatched task has deterministic preconditions: `deploy` (the unit is deployed to Snowflake), `artifactExists` on `etl-test/*.y*ml` (a `kind: etl` test YAML — `.yml` or `.yaml`, from `seedEtlTests` or hand-authored — is present under the unit's artifacts dir), and `configureExtractionSource` + `configureSandboxProfile`. The executor only dispatches this skill once all hold, so it is safe to run standalone: the machine will not dispatch it against an undeployed unit, one with no test YAML, or an unconfigured session. `scai test etl-validate` reads the connection details from the project's `settings/test_config.yaml`; named-connection overrides can be passed with `-c` / `-s`.

## Step 0: Resolve Unit

Read the registry entry (the executor passes `object_id`; if entered by name, locate via `migration_status(mode="my_objects_summary")`):

| Field | Used as |
|---|---|
| `id` | `{ETL_ID}` for the `--where` filter |
| `source.platform` | `{PLATFORM_ID}` for `--platform` (`ssis`, `informatica`, …) — pass the registry's value **verbatim**, including its casing (`sqlServer`, not `sqlserver`) |

## Step 0a: Record skill start

```
transition_status(status="started", task="validateEtl", where="id = '{ETL_ID}'")
```

With no task dispatched, skip this step (see Standalone above). Do this once at entry. Finish with `transition_status` in Step 3 after the CLI stamp is confirmed.

## Step 0b: Platforms Without a Built-in Executor

Only `ssis` (SQL Agent / SSISDB) and `informatica` (`pmcmd` / dbt Cloud) have a built-in
executor. Any other `kind: etl` platform — another ETL tool, an in-house shell or binary
orchestrator — is rejected by `--platform` and by the seeder **unless** the project declares an
`external_command:` section in `.scai/settings/test_config.yaml`:

```yaml
external_command:
  side: source                              # source | target — required
  command: ["/opt/etl/run.sh", "--full"]    # required, argv list (no shell)
  working_dir: /opt/etl                     # optional
  env: {ETL_ENV: prod}                      # optional
  wait_seconds: 300                         # seed-time default for the emitted YAML
```

The named side is then driven by **launching that command and waiting** `wait_seconds`. It is a
timer, not a status poll: nothing is polled, the exit code is never read, and this side cannot
fail. When the wait expires the side reports SUCCEEDED and the **table comparison alone decides
pass/fail** — so a script that exits 1 still yields a PASS if the tables match, and a pipeline
still running when the timer expires shows up as a row difference. Set `wait_seconds` longer than
the real pipeline runtime.

Three things to tell the user when you set this up:

- **`command` is an argv list, not a shell string.** No quoting, globbing, or `&&` chaining is
  interpreted — wrap those in a script and point `command` at it.
- **The child gets a minimal environment**: `PATH`, `HOME`, plus whatever `env:` declares, and
  nothing else. The harness environment (which carries Snowflake credentials) is deliberately not
  inherited, so a script that relied on an inherited variable must declare it under `env:`.
- **Seed ordering.** `test_config.yaml` is generated *after* ETL emission, so on a first-ever seed
  the section does not exist yet and the native path is taken. Add the section, then re-run
  `scai test seed --where "id = '{ETL_ID}'" --append` for the section to be honoured.

Without the section every gate stays loud — a mistyped `--platform` is still an error rather than
a zero-unit run that reads as "everything passed".

## Step 0c: Which `pmcmd` Connection the Run Will Use (Informatica only)

Skip this step entirely unless `{PLATFORM_ID}` is `informatica`.

`scai test etl-validate` launches PowerCenter workflows with `pmcmd`, which needs a repository user
and password; a registered `scai` connection can supply them, and which connection the run picks up
is decided by configuration rather than by a flag. Read
[`./references/informatica-pmcmd-reference.md`](./references/informatica-pmcmd-reference.md) and
follow its **Which connection the run will use** section — it resolves the selected name, checks
whether that name is registered, and says what each outcome means for the run. **Register nothing
from this step**: whether the credentials resolve at all is Step 1's `pmcmd_credentials` check to
answer, and registering a connection is that check's fix.

Then continue to Step 1.

## Step 1: Live Environment Pre-flight

The state machine guarantees the connections are *configured*; it cannot know whether the live systems are *reachable*. Run the built-in probe once to catch a down SQL Server, an expired Snowflake token, or a missing SSISDB catalog before starting a long comparison:

```bash
scai test etl-validate --platform {PLATFORM_ID} --check-env
```

The probe must test the **same** connection the real run in Step 2 will use, so if the session uses named-connection overrides append the identical flags here (`--connection {SNOWFLAKE_CONNECTION}` / `--source-connection {SOURCE_CONNECTION}`) — otherwise the probe green-lights the default connection while Step 2 runs against a different one. The Informatica pmcmd connection needs nothing appended: it is not selected by a flag on this command (see Step 0c), so the probe and the real run resolve the same name from the same configuration by construction.

| Check | What it tests |
|---|---|
| `sql_server_connectivity` | Can reach the source SQL Server instance (SSIS) |
| `teradata_connectivity` | Can reach the source Teradata system (Informatica) |
| `teradata_hash_md5` | The Teradata source can call the `HASH_MD5` UDF that row validation (L3) needs; passes without probing when `row_validation: false` and no seeded table entry sets `comparison_level: L3` (Informatica, Teradata source) |
| `snowflake_connectivity` | Can reach the Snowflake account |
| `ssisdb_catalog_access` | Can query `SSISDB.catalog.packages` (SSIS only) |
| `pmcmd_accessibility` | The `informatica:` section exists and its `pmcmd` binary is present and executable (Informatica only) |
| `pmcmd_credentials` | The `pmcmd` repository user and password resolve, and which route supplied each (Informatica only) |
| `informatica_service_domain` | Every seeded Informatica unit resolves a `pmcmd` integration service + domain (Informatica only) |
| `mwaa_accessibility` | The MWAA environment named by the `mwaa:` section is reachable (Informatica, when configured) |

`informatica_service_domain` is one of two **configuration** checks in this set. `scai test seed` no
longer writes a `service`/`domain` per seeded unit — both are project-wide, so they live once in
the `informatica:` section of `.scai/settings/test_config.yaml` — and this check resolves that
section through the same resolver the real run uses, once per seeded unit, so a leftover
`TODO_INFA_*` sentinel or an unset `${VAR}` is caught here instead of reaching `pmcmd` as a
literal. It reports the offending files. Fix it by filling the `informatica:` section,
or, for a project whose workflows span more than one Integration Service, by setting `service:` /
`domain:` under that unit's `pipeline.source`.

`pmcmd_credentials` is the other configuration check, and the one this skill can fix outright. It
resolves the username and password through the same resolver the real run uses — so it passes on an
exported `INFORMATICA_PASSWORD` and fails on an unexported one — and never echoes the password, so
its output is safe to read back to the user. If it fails, follow the **Fixing a failing
`pmcmd_credentials`** section of
[`./references/informatica-pmcmd-reference.md`](./references/informatica-pmcmd-reference.md): it
gives two fixes to offer, and carries a **STOPPING POINT**, because registering a connection means
the user answering the CLI's own prompts.

With `external_command:` + `side: source`, the probe switches to the platform-agnostic strategy
**regardless of platform** (including `ssis`): it reports `snowflake_connectivity`, plus source
connectivity when the run built a source connector, and runs **no** platform-tooling check. There
is no SSISDB catalog to read and no `pmcmd` to locate when the harness just launches a command, and
demanding them would fail a run that would otherwise work. The source connection is still probed
where it exists because the table comparison reads the source tables through it. With
`side: target` the source is still native and keeps its native checks, tooling included.

If any check fails: **STOPPING POINT** — surface the failing check name and the error from the output, and help the user fix the live-system issue (start the server, refresh credentials, grant catalog access). Do not proceed to Step 2 with a failing probe. These are mostly runtime reachability checks, not config gates — a failure usually means the environment is down, not that the plugin is misconfigured. The exceptions are `informatica_service_domain`, `pmcmd_credentials`, and `pmcmd_accessibility` when it reports a missing section: those *are* configuration gaps, so the fix is an edit to `test_config.yaml`, a registered connection, or an exported variable — not a restart. `teradata_hash_md5` is a source-side install: its message names the UDF, where to create it and the grant; relay it to the user (the UDF DDL comes from Snowflake migration support), or set `validation_configuration.row_validation: false` (and drop any table entry's `comparison_level: L3`, which overrides it) to run without L3.

## Step 2: Run Live Comparison

```bash
scai test etl-validate --platform {PLATFORM_ID} \
  --where "id = '{ETL_ID}'"
```

If the session uses named-connection overrides, append:
- `--connection {SNOWFLAKE_CONNECTION}` (Snowflake)
- `--source-connection {SOURCE_CONNECTION}` (source DB)

The command streams per-package results. Watch for the summary line reporting the failed-unit count.

Run it once per dispatch, as written: no `--json`, no `| tail` / `| head`. The streamed output is
the only per-table record of the comparison (`--json` keeps just the summary line), and every run
executes both pipelines again and appends to their sinks. Never re-run to read the result. After
a fix (`fixCode`) the machine arranges the inputs again (`arrangeEtlData`) and dispatches this task
again: that run is the fix's verification and is the one run of the new dispatch. So does a `validateEtlCoverage` pass that regenerated the package's read tables: that run is its revalidation.

**The CLI owns the registry stamp.** On each unit it actually ran, `scai test etl-validate` writes `codeStatus.validateEtlValidate` (the field keeps the name of the task `validateEtl` replaced). AI-First units (`files.source.path` under `source/_etl_aifirst/`) use the same field, regardless of the project's `etl_flow`.

| CLI outcome | Registry stamp |
|---|---|
| Unit passed | `{ status: "completed", updatedAt }` |
| A comparison failed | `{ status: "failed", updatedAt, error: "comparison" }` |
| Nothing was compared (DVF could not build the comparison) | `{ status: "failed", error: "tooling", details.toolingErrors }` |
| Refused before running (token left after binding, absent table) | `{ status: "failed", error: "UNRESOLVED_BINDING_TOKEN" \| "DEPENDENT_TABLE_MISSING" }` |
| The source never ran (bindings the launch method cannot honour, a lease another validation holds, an isolation bracket refused, a launch fault) | `{ status: "failed", error: "SOURCE_UNBINDABLE" \| "SOURCE_BUSY" \| "ISOLATION_REFUSED" \| "SOURCE_LAUNCH_FAILED" }` |
| Skipped (no ETL test YAML) | *no stamp* — field stays pending |

The class is the CLI's verdict on *what* failed, and it decides what happens next: `comparison`
and `sql` enter the fix loop (`applyRules`, then `fixCode`); every other class stops with its
reason, because the converted code was not shown to be wrong.

An SSIS source run whose error message contains `expected_failure.message` on the package source is a designed outcome. The runner marks that source branch successful and continues the comparison. When the comparison passes, the registry stamp is `completed`. Leave that package on the completed path. Do not send it to the fix loop, and do not stop with `needs-user`.

## Step 3: Confirm stamp, then advance

**Do not** invent a green or red outcome from narration. Re-read the unit via `query_registry` / `migration_status` and confirm the dispatched field matches the CLI summary. Then call `transition_status` so `TASK_EVENTS` get an `advanced` row (the CLI stamp alone is Path B — silent for the event log):

- All packages passed → registry should read `completed`. The machine owns any successor (`validateEtlCoverage`, dispatched only when the package's testbed branch report names a branch no row reached). Then:
  `transition_status(status="advance", task="validateEtl", outcome="completed", where="id = '{ETL_ID}'")`
- One or more packages failed → registry should read `failed` with the CLI's `error` class (table above). Surface the failed package names, the class, and the row-level differences or the `details` evidence, then advance **without** an `error` — the stamped class is kept and routes the walk:
  `transition_status(status="advance", task="validateEtl", outcome="failed", where="id = '{ETL_ID}'")`
  Never pass a different `error` (`sql` included); the server refuses to replace the CLI's class. For `comparison`, the machine routes to `applyRules`: follow the advance result's `skillPath`. For any other class, the response names the stop and its next step; relay it and stop. Do not fix code yourself in this skill, and never reset `validateEtl` after a failure: the fix loop's retry arranges and validates again.

If the CLI exited non-zero but the stamp is missing (registry write failed), say so explicitly and do **not** advance green — ask the user to re-run or investigate the registry write error.

If tables matched but the stamp reads `failed` with `error: "production_run"`, the Snowflake re-run after the comparison failed, so the package is **not** validated. Surface `details.productionRun.error` and advance `outcome="failed"` with no `error`, like any other stamped class. The machine refuses `completed` while that failure stands; only a CLI re-run clears it.

## Step 4: Exclusion

To skip live validation, disable the task at the project level in `.scai/config/plugin.yml`:

```yaml
tasks:
  validateEtl:
    enabled: false
```

Do this only when the user asked to skip live validation; never to get past a comparison that failed or cannot run. A disabled task reads as **excluded**, not validated, so the validate flow reaches its terminal state without running the comparison and every unit shows as excluded. This is **project-wide** — it disables `validateEtl` for every ETL unit. Per-unit exclusion is not supported: writing `codeStatus.validateEtlValidate=excluded` on a single entry reads back as *completed*, not excluded. For one unit that cannot be compared, use Step 5: it stays unvalidated unless a person answers.

## Step 5: Nothing can be compared for this unit

When no comparison can ever run for one unit (the seed derived no source-to-target pair, every
sink is outside Snowflake, the package only launches a host process), it is **not validated**, not
passed. Never close `validateEtl` with a note and `done` that says so: the stamp would read completed.
Escalate instead, offering `unvalidated` in the asks:

`transition_status(status="escalate", task="validateEtl", where="id = '{ETL_ID}'", reason="<why nothing can be compared>", asks=[...])`

Only a person answers `unvalidated` (an autonomous parent may relay their words). The answer
records `extensions.testing.unvalidated`, the walk passes `validateEtl` over, and every count shows the
unit as unvalidated, never validated. Guidance that says to record a unit as NOT VALIDATED is
relayed as `resolution="unvalidated"`, not `guidance`.

Standalone, with no dispatched task, there is nothing to escalate: tell the user the unit cannot be compared and why, and leave it unvalidated.
