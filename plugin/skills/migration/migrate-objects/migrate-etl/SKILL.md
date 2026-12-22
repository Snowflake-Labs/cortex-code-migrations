---
name: migrate-etl
description: Stabilize an ETL code unit (SSIS, Informatica, or other platforms) by handing the converted artifacts off to etl-stabilization and recording the result on the registry entry.
parent_skill: migrate-objects
license: Proprietary. See License-Skills for complete terms
---

# Migrate ETL

Wraps [actions/etl-stabilization/SKILL.md](../actions/etl-stabilization/SKILL.md) so it runs as a state-machine task on a single ETL code unit.

The platform of an ETL code unit is recorded on its registry entry as `source.platform` (`ssis`, `informatica`, …). `etl-stabilization` already covers every supported platform via per-platform profiles in `actions/etl-stabilization/platforms/`. This skill does not replicate that work — it only:

1. Resolves the converted-artifacts folder and source-definition paths from the registry entry.
2. Invokes `etl-stabilization` against them.
3. Updates `codeStatus.stabilization` on the registry entry when etl-stabilization finishes (or the unit is excluded).

## Scope

**Stabilization** for this version means: run `etl-stabilization` until its Final Validation phase reports clean. That covers everything `etl-stabilization` does — scan, ROADMAP, phased TDD across orchestration elements and dbt sub-projects, EWI fixes, etc.

**After stabilization:** the unit advances to `deploy`. Deploying the stabilized ETL to Snowflake is handled by `scai code deploy` through the `deploy` tool (see Step 4), not by this skill and not by hand-running `snow`. `deploy` is the last task of this route: once Snowflake holds the unit's dbt project and tasks the unit is done, and nothing compares the live source package against the Snowflake output.

This skill is the **orchestrated (registry-backed) entry point** for ETL stabilization. It claims the unit and records the result on the registry, then delegates the actual fixing to `etl-stabilization`.

## Step 0: Claim Ownership

The ETL unit must be claimed before stabilization begins, so it is registered in `MIGRATION_REGISTRY.claims`, shows the current user as owner, and appears in `my_objects_summary` alongside SQL objects. Resolve `<etl_id>` first: the executor passes `object_id`; if entered by name ("fix ETL package …"), locate the unit via `migration_status(mode="my_objects_summary")` (already-claimed) or `migration_status(mode="next_objects")` (not yet claimed).

**Resumption check first.** If `{UNIT}/stabilization/tracking/STATE.md` already exists, stabilization is already in progress and the unit was claimed on a prior run — **skip claiming** and go to Step 0b.

**Otherwise claim it:**

```
transition_status(status="begin", where="id = '<etl_id>'")
```

`begin` is idempotent (it refreshes the claim if the unit was already claimed via the picker), so it is safe to call whenever no `STATE.md` exists. Surface any error and stop without retry.

## Step 0b: Record skill start

After claim (or on resume), record a `started` TASK_EVENT for this stabilization run:

```
transition_status(status="started", task="etlStabilization", where="id = '<etl_id>'")
```

Do this once per dispatch into this skill. Finish with `transition_status` in Step 3.

## Step 1: Resolve Inputs From the Registry

Read the unit (the executor passes `object_id`, or call `migration_status(mode="my_objects_details", group=<id>)`):

| Field | Used as |
|---|---|
| `files.source.path` | source definition file (e.g. `.dtsx` for SSIS, `.xml` for Informatica, `.dsx` for DataStage) — `{SOURCE_FILE_PATH}` for `etl-stabilization` |
| `source.platform`, else `extensions.sourcePlatform` (Apache Hop may record `apacheHop` only there) | `{PLATFORM_ID}` for `etl-stabilization` (skip its Step 1b auto-detect prompt) |
| `parts[]` → derived converted folder | `{PACKAGE_FOLDER}` for `etl-stabilization` |

**DataStage has no stabilization pack.** For a DataStage unit `{PLATFORM_ID}` is `dataStage`, and `etl-stabilization` has no `platforms/dataStage/` directory, so its Step 1b falls back to `unsupported`: the brief and lane flow runs on the converted output, without source-level navigation of the `.dsx`. DataStage is in Preview. Do not tell the user it gets the source-checked stabilization SSIS and Informatica PowerCenter get.

**Deriving the converted folder.** Where the converted output lives depends on the conversion flavor:

**dbt / SSIS ETL** — recorded per part in `parts[].target`:
- Data-flow parts (e.g. `partType: "Microsoft.Pipeline"` for SSIS) → `target.format: "dbt"`, `target.path` points to a **dbt project folder** (one per data flow).
- Other part types (e.g. `Microsoft.ExecuteSQLTask` for SSIS) → `target.format: "snowflakeSQL"`, `target.path` points to a single **orchestration `.sql` file** shared by every non-dbt part of this code unit.

Resolve `{PACKAGE_FOLDER}` as the parent directory of any part whose `target.format == "snowflakeSQL"`. The dbt sub-project folders should sit alongside that orchestration file under the same parent — verify before handing off. If `parts[]` is empty or no part has a `target` yet, the converted output has not been produced — the `convert` task should have run first. Surface that to the user and stop; do not try to stabilize an unconverted ETL unit.

**SSIS Snowflake Scripting ETL** (SSIS listed under `etl_scripting_platforms` in `.scai/config/project.yml`, or `configure` reports `etl_ssis_target = scripting`) — each package is one `kind=etl` unit. Its data flows convert to stored procedures instead of dbt projects, so no part has `target.format: "dbt"` and there are **no dbt sub-project folders**. Resolve `{PACKAGE_FOLDER}` as the parent directory of a part whose `target.format == "snowflakeSQL"`; when `parts[]` has no target, use the parent directory of `files.converted.path`, as below. The package's orchestration `.sql` (the Task graph) and its data-flow procedures sit under that folder in `snowflake/_etl/` — verify before handing off. The unit is stabilized and deployed exactly as an Informatica Snowflake Scripting one is.

**Informatica Snowflake Scripting ETL** (project `etl_target = snowflake_scripting`) — each converted mapping is its own `kind=etl` unit with an **empty `parts[]`**; the converted stored procedure is on the code-unit root at `files.converted.path` (`target.format: "snowflakeSQL"`), and there are **no dbt sub-project folders**. Resolve `{PACKAGE_FOLDER}` as the parent directory of `files.converted.path`. An empty `parts[]` here is **expected** — not a sign of missing conversion; only treat the unit as unconverted if `files.converted.path` is also absent.

## Step 2: Hand Off to `etl-stabilization`

Load [../actions/etl-stabilization/SKILL.md](../actions/etl-stabilization/SKILL.md) and run its workflow with the inputs from Step 1. You are skipping its Step 1 (Gather Inputs) prompt because the registry already provides every value it would have asked for.

**Stage-0 contract (Wave 2):** for a new unit (no `STATE.md`), `etl-stabilization` must run `stabilize_prepass.py` and produce `stabilization/planning/prepass_receipt.json` before `track_status.py init` / ROADMAP / agent phases. Planning is residual-only (cleared markers seeded `no-fix-needed`). Do not bypass the receipt gate except with `--allow-no-prepass` when resuming a pre-Wave-2 unit. Multi-unit estates should claim packages via `scripts/unit_walker.py` so concurrent workers never share a unit.

Follow `etl-stabilization` end-to-end:
- no `STATE.md` yet → Stage-0 prepass → Planning Workflow (scan → residual-seeded tracking → ROADMAP → user approval at Step 9) → Execution Workflow.
- existing `STATE.md` → straight into Execution Workflow at the next pending phase (do not re-run Stage-0).

Stay there through Final Validation. **Do not exit back to this skill phase-by-phase** — `etl-stabilization` is autonomous between its declared stopping points.

## Step 3: Mark Completion

When `etl-stabilization` finishes its Final Validation cleanly, advance the state machine:

```
transition_status(status="advance", task="etlStabilization", outcome="completed", where="id = '<etl_id>'")
```

`etlStabilization` is not terminal: on `completed` the machine advances the unit to `deploy` (which deploys the converted ETL via `scai code deploy`). Continue to Step 4 to deploy. A successful deploy ends the unit; there is no seed or live source-vs-Snowflake comparison on this route.

## Step 4: Deploy

Once `etlStabilization` is `completed`, the unit sits at the `deploy` task. Deploy it with the `deploy` MCP tool, selecting the ETL by `where = "kind = 'etl'"` (the canonical ETL selector) or by `object_name` / `where = "id = '<etl_id>'"`. The tool runs `scai code deploy`, which understands ETL code units end to end.

**Select the ETL by `kind`, not `objectType`.** ETL units are matched by `kind = 'etl'` (lowercase, case-sensitive). They are NOT matched by `source.objectType` / `target.objectType`, which report `other` for ETL, so `source.objectType = 'etl'` matches nothing. If the `deploy` tool is unavailable (e.g. deferred, reachable only via `tool_search` / `python_repl`) or a `configure` call stalls, do not keep fighting it: run the equivalent command directly. It is self-contained (takes the connection with `-c`, needs no prior `configure`): `scai code deploy -c <connection> -d <database> --where "kind = 'etl'"` (never `source.objectType = 'etl'`, and still no hand-rolling).

**Do NOT hand-roll the deployment, and do NOT run the pipeline by hand.** No manual `snow dbt deploy`; no executing the orchestration SQL or helper DDL by hand; no building or recreating the task graph yourself (`CREATE OR REPLACE TASK`); no seeding tables or running models (`EXECUTE DBT PROJECT`); no `EXECUTE TASK`. Deploy only **creates** the objects (the task graph is left suspended) - running it is a separate, later step (see Activation), and only when the user asks. `scai code deploy` already does the deploy, in order:

- **Supporting artifacts first:** stages, file formats, the `control_variables` transient table, and shared `etl_configuration` functions/procedures the packages depend on. `etl_configuration/tables/landing_tables.sql` is in that set only when this conversion has `database-ingestion-config.json` and `database-manifest.json` shows that config applied to at least one snapshot table. A skipped config, a rejected config, and Change Tracking or CDC with no snapshot table leave that file out. A missing file does not fail deploy.
- **The dbt project(s):** each converted data flow registered as a dbt project.
- **The orchestration task graph:** created **suspended**, so nothing runs until you choose to activate it. These are Snowflake Task Graphs (Snowflake owns the scheduling); the converted SQL only defines the tasks.
- **Telemetry:** a `COMMENT` is set on each deployed object to record that it came from this tool.

After a successful deploy with the graph left suspended, the tool reports the suspended tasks so the user knows the graph will not run on its own.

**Tell the user WHERE it deployed (proactively, and never guess the account).** Right after a successful deploy, print a short "Deployed to" summary so the user does not have to ask, and so no connection detail is ever invented:

- **Connection / account:** the connection you deployed with (the `-c` value). Read its `account` and `host` from `snow connection list` or `~/.snowflake/connections.toml`. NEVER guess or assume the account, account locator, region, or Snowsight server. If you cannot read it from the connection, say so. Do not fabricate one (a wrong link is worse than none).
- **Database / schema:** the `-d` database and the schema the package deployed into (schema defaults to the connection's schema, else `PUBLIC`).
- **Deployed objects:** list each by fully-qualified name `DATABASE.SCHEMA.NAME` - the task-graph root task, its child tasks, and each dbt project - from the deploy result.
- **Snowsight link:** when the account is in `ORG-ACCOUNT` form, the base is `https://app.snowflake.com/<ORG>/<ACCOUNT>/`; link to the schema's object browser by appending `#/data/databases/<DATABASE>/schemas/<SCHEMA>`. If the account is a bare locator (no `ORG-ACCOUNT`), give the account, the FQNs, and the Snowsight home only, and note the deep path may need adjusting. Still never invent a locator or region.

The task graph is suspended, so this link is for inspecting the created objects, not a running pipeline.

**Flat-file packages become data-ready once files start landing.** Deploy creates `public.landing_stage` and the generated file formats; moving files into them is a separate hop on the host that owns them. When the conversion's ingestion manifest (`artifacts/ingestion/<conversion-run>/ingestion-manifest.json`) exists and lists sources, name the packages that read from the stage and offer [etl-file-ingestion](./etl-file-ingestion/SKILL.md) before activation. That skill hands over the landing contract and returns here to advance `deploy`.

**Database packages become data-ready once classified sources start landing.** When `artifacts/database-ingestion/<conversion-run>/database-manifest.json` exists and lists objects with `ingestion.state` of `ingestion`, offer [etl-database-ingestion](./etl-database-ingestion/SKILL.md) before activation. That skill hands over the landing contract and returns here to advance `deploy`. No manifest, or nothing classified, and deploy continues.

**Activation (only when the user asks to run or activate the tasks).** For a flat-file package, confirm files are landing first (above) — activating a graph over empty stage prefixes produces empty loads, not errors. Pass `snowflake_task_activate = true` to the `deploy` tool. It resumes each task graph's child tasks. The converted root tasks have no SCHEDULE or AFTER clause, so Snowflake will not resume the root itself; that is expected and is reported as a note, not an error. Run a suspended-root graph on demand with `EXECUTE TASK`.

When the deploy returns success, advance the machine:

```
transition_status(status="advance", task="deploy", outcome="completed", where="id = '<etl_id>'")
```

On `completed` the unit ends: `deploy` is the last task of this route, whether or not the project is deploy-only, once Snowflake holds its dbt project and tasks. The machine routes no seed or validation after it. (The two-sided route, chosen when a source system is available, has its own seed and validation tasks and does not use this skill.)

If the deploy fails and you cannot resolve it, call the same transition with `outcome="failed"` and a short `error=` summary, then surface it to the user.

## Step 5: Failures

If `etl-stabilization` halts because of an issue it cannot resolve on its own, mark the task as failed:

```
transition_status(status="advance", task="etlStabilization", outcome="failed", error="<short summary>", where="id = '<etl_id>'")
```

Then surface the issue to the user for resolution. When resolved, retry from Step 2 — `etl-stabilization` will resume from `STATE.md`.

Anything that is **not** resolvable within `etl-stabilization` (corrupt converted output, missing source file, Snowflake-side infrastructure problem) should be handled as an Error Recovery case within that skill before retrying.

## Step 6: Exclusion

If the user decides this ETL unit is out of scope (deprecated, replaced, manual migration), mark it out of scope:

```
update_registry(field="inScope", status="false", objects="<etl_id>")
```

Out-of-scope units stop appearing in `next_objects` and stop counting toward migration totals.
