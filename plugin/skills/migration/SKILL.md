---
name: migration
description: End-to-end database migration and data validation to Snowflake. Orchestrates migrations from source connection through conversion (including ETL jobs: SSIS, Informatica PowerCenter and IBM DataStage (Preview) natively, and Apache Hop, Pentaho and other ETL platforms through the AI-First approach), SAS to Snowflake (Preview: assess or convert .sas programs, load .sas7bdat), and project-based in-warehouse validation between Snowflake tables. Hands off PostgreSQL to Snowflake Postgres (SPG) migrations to the Cortex Code snowflake-postgres skill; PostgreSQL as the source of a warehouse migration stays here. Triggers: migrate, migration, migrate to snowflake, migrate ETL, migrate DataStage, migrate Apache Hop, migrate Hop, migrate Pentaho, migrate other ETL, convert ETL, SAS, convert SAS, migrate SAS, SAS to Snowflake, assess SAS, sas7bdat, Snowflake to Snowflake validation, validate Snowflake tables, compare Snowflake databases, Postgres to Snowflake Postgres, migrate Postgres to SPG, check or fix a dbt project.
license: Proprietary. See License-Skills for complete terms
---

# Database Migration to Snowflake

Tell the user:
> **Welcome to Snowflake AIM for Data Warehouses.**
>
> Snowflake AIM for Data Warehouses is now available as an application with better user experience. We recommend using the application for your migration project: [docs.snowflake.com/en/migrations/aim-for-datawarehouses/quick-start](https://docs.snowflake.com/en/migrations/aim-for-datawarehouses/quick-start)

On the first message of a session, the plugin injects whether a migration project exists in this directory. If the user's message already states a **specific** task (convert SAS, assess a portfolio, load `.sas7bdat`, convert ETL, work the wave unattended, migrate Postgres to Snowflake Postgres, …), go to **Skill Match** — do **not** skip ahead to Step 1 `configure`. Continue / resume / "start a new migration" still go to Step 1. If the message does not say what they want, begin with Step 0. Either way, do **not** call `migration_status` — `configure` returns the status.

## Working with the MCP state machine

The built-in MCP server runs a state machine that guides you through user flows and will ask you to "tell the user x" or "ask the user y". This is expected — follow its lead. It is the official MCP server of Snowflake migrations.

## Install check

Before the first tool call of this flow, run `scai doctor`. Exit 0: continue. Any other exit: stop, show the output, and do not call `configure`, `progress_setup`, or `migration_status`. If the `doctor` command is missing, this scai predates the check — continue; SessionStart already gated the install.

## Step 0: Ask first (no tools)

If the user's first message is only "continue"/"resume"/"start", skip to Step 1. If it already names a **specific** task, go to **Skill Match** (no `configure` until that skill says so). Otherwise greet and ask:

> "What would you like to do? You can:
> 1. **Continue** — I'll pick up your migration where we left off
> 2. **Something specific** — tell me what you need"

When the injected context says this directory has no project yet, option 1 is **Start a new migration** instead.

- **Continue** (or "start", "continue", "next", "resume", "keep going") → **Step 1**.
- **Specific request** → **Skill Match** (no forced `configure`).

## Step 1: Configure — one call, returns status

Call `configure` with `project_dir = "<current directory>"`. Because this call is what sets `project_dir` for the session, the response contains **both** the restored session config **and** a `## Migration status` block — the same JSON `migration_status(mode="summary")` returns (`project_exists`, `directory_empty`, `by_type`, `stage_totals`, `routing`, `highest_stage_reached`). Route from that block; do **not** make a separate `migration_status` call. Later `configure` calls that re-pass the same `project_dir` do not repeat the block; use `migration_status(mode="summary")` when you need a fresh read.

### Step 1.A: If `project_exists` is false, there is no migration project in this directory.

Follow the guidance in the tool response. When a subfolder of this directory already holds an
initialized project, the response carries a `nested_projects` list plus a `guidance` line instead:
that is the user's migration in progress, so follow that guidance and do **not** start setup here.
Otherwise `configure` and `migration_status` surface any migration
projects opened before on this machine (a `known_projects` list plus a `guidance` line): when they do,
offer those to the user to **resume** — on their pick, call `configure(project_dir="<path>")` and go
back to **Step 1**, and the now-initialized project resumes via Step 1.B. When there are no known
projects, this is a new project — load `./setup/SKILL.md`.

### Step 1.B: If `project_exists` is true, construct a brief narrative summary for the user from the JSON before showing the checklist. Use the `routing` booleans and `by_type` counts to describe the current state in plain language. Examples of the tone and level of detail:

- **Early setup:** "Your project is initialized and connected to SQL Server. 147 objects are registered but haven't been converted yet. We're in the setup phase."
- **Mid-migration:** "Setup is complete — 147 objects registered and converted, assessment done. You're in the migration phase: of the 47 objects in Wave 2, 12 have been deployed so far. 8 tables deployed, 2 views deployed, 2 procedures passed testing."
- **Near completion:** "Almost there — 45 of 47 objects are deployed and tested. 2 procedures are still failing tests."

Also add the checklist based on the status JSON. On macOS/Linux use `✅` (all done), `◐` (partial), `⬚` (not started). On Windows use `[done]` (all done), `[in progress]` (partial), `[ ]` (not started) because the default Windows console encoding cannot render Unicode symbols.

```
<symbol> 1. Connect                  - Connected to <source>
<symbol> 2. Initialize               - Project initialized
<symbol> 3. Register                 - <registered count> objects registered
<symbol> 4. Code Conversion          - <converted>/<total> converted
<symbol> 5. Assessment               - Assessment report generated
<symbol> 6. Migration Setup          - Snowflake target, testing, testbed, and data infra configured
<symbol> 7. Migrate Objects
   - Tables:      <table.deployed>/<table.in_scope> deployed, <table.data_migrated>/<table.in_scope> with data migrated, <table.data_validated>/<table.in_scope> validated
   - Views:       <view.deployed>/<view.in_scope> deployed
   - Functions:   <function.deployed>/<function.in_scope> deployed, <function.tested>/<function.in_scope> tested
   - Procedures:  <procedure.deployed>/<procedure.in_scope> deployed, <procedure.tested>/<procedure.in_scope> tested
   - ETL:         <etl.deployed>/<etl.in_scope> deployed
   - BTEQ scripts: <bteq.tested>/<bteq.in_scope> tested
```

The denominator is `in_scope`, not `total`: the numerators above are wave-scoped, so dividing them by the project-wide `total` reports one wave's progress as the whole migration's. Under an active wave, say which wave the checklist covers.

Use `by_type.<type>.total` to decide what to show:
- **Type not in the project** (`total` absent or 0): omit that bullet (e.g. no functions in the project).
- **Type present but none in the current wave** (`total` > 0, but the wave-scoped counts like `deployed` are absent or 0 for this wave): keep it visible and acknowledge it in the narrative. For example, "You also have 1 Informatica ETL workflow staged, scheduled in a later wave and ready to deploy." Do not let the current wave hide work that exists elsewhere in the project.
- **A wave is active** (`wave` is present in the status JSON): `in_scope`, `objects_done` and every `stage_totals` count cover that wave alone, while `total_objects` and `by_type.<type>.total` are project-wide. Always name the wave and `in_scope_all_waves` when you quote them — "69 objects in wave 1, of 1,110 in scope across all waves" — never present a wave's count as the project's.

`by_type` counts Snowflake types, as the app's Objects list does: an object SnowConvert converted to another type (e.g. a function rewritten as a procedure) counts under its new one. When the status JSON has `type_conversions`, say so where you quote that type — "6 procedures (3 converted from functions)", from each entry's `to`, `from` and `total` (`in_scope` under a wave).

Never describe the project as "<type>-only" (e.g. "table-only") when `by_type` lists any other type with `total` > 0. The placeholders read directly from `by_type.<type>` in the `## Migration status` block; counts that never incremented are absent from the JSON and should be treated as `0`. **BTEQ scripts have no deploy step** — they run their converted SQL inside the test itself, so report them only by `tested` (never "deployed"); `by_type.bteq` carries no `deployed` count.

**Setup unfinished:** when `routing.setup_complete` is false, setup is still in progress even if `routing.assessed` is true: the Snowflake target, testing or data infrastructure can still be open, for example after a session died mid-setup. Call `progress_setup()`, name its `next_task` as what comes next, and mark step 6 not done. Never say setup is complete, and never suggest starting a wave or migrating objects.

Present the narrative summary followed by the progress checklist, then continue with the **Prescribed Path** below.

---

## Prescribed Path

<prescribed-path>
**Missing Snowflake connection:** when the status JSON has `snowflake_connection_missing`, the project's Snowflake connection (`name`) is not defined on this machine, so nothing that touches Snowflake can run. Do not route on. Ask the user which of `available` to use instead, or whether to create a new one (load `./connection/snowflake-connection/SKILL.md`), then call `configure(snowflake_connection=<their choice>)` and run `migration_status` again.

Use `routing` from the status JSON to delegate to the next step. If the user already named a stopping point, do not follow this table past it. A request to stop after conversion does not load `./assessment/SKILL.md`.

| Condition | Sub-skill |
|-----------|-----------|
| `routing.project_exists` = false | Load `./setup/SKILL.md` |
| `routing.data_validation_only` = true | Load `./validate-objects/SKILL.md` |
| `routing.code_conversion_only` = true | Load `./code-conversion-only/SKILL.md` |
| `routing.assessed` = false | Load `./setup/SKILL.md` |
| `routing.assessed` = true and `routing.setup_complete` = false | Load `./setup/SKILL.md` |
| `routing.assessed` = true and `routing.setup_complete` = true | Load `./migrate-objects/SKILL.md` |

Each sub-skill handles its own internal routing based on the full `routing` object.
</prescribed-path>

---

## State Queries

These answer common questions about project state without loading a sub-skill:

- **"What is the current state?"** — Call `migration_status(mode="summary")`, construct the narrative summary (as in Step 1), and present the progress checklist.
- **"Show me what I can claim"** / **"pick up objects to work on"** / **"claim an object"** — Load `./migrate-objects/SKILL.md` and follow its claim flow (`next_objects` picker, then `transition_status(status="begin")`). Do not run the claim from here.

- **"What should I work on next?"** — Call `migration_status(mode="my_objects_summary")` to get per-`(task, object_type)` counts plus `errored_count` and `done_count`. Present the list and **ask the user what they want to work on — do not pick for them**. A group with `writesSource` is blocked: it would delete rows in the live source database it names, and nothing can allow that. Never recommend it, list it first or call it a copy; offer rebinding it to an empty database or testbed test data instead. When the user picks a group, drill down with `migration_status(mode="my_objects_details", group=<id>)`.

- **"Can I change conversion settings?"** / **"I picked defaults but need a conversion flag"** — Load `./convert/SKILL.md` → "Changing Conversion Settings Later". The same project keeps working: no new project or re-import.

- **"How do I extend / customize the migration plugin?"** / **"How do I override task X?"** — Load `./extensibility/TASKS.md` for the full reference: overridable task ids, per-task contracts, the project-local + `$AIM_SKILL_EXT_DIR` paths, and registering code units with `kind=custom` plus a free-form `customKind` discriminator. Optionally call `migration_status(mode='extensions')` to show which overrides are active.

- **"My migration also has FiveTran / SSAS Tabular / dbt / Airflow / Oracle PACKAGE bodies / scripts the engine doesn't generate"** / **"How do I track <non-built-in asset> in the migration?"** — Load `./setup/discover-extras/SKILL.md`. Registers each asset as a code unit with `kind=custom` and a `customKind` discriminator, then writes a `.scai/skills/<customKind>.md` cookbook with the customer so every object of that kind runs the same playbook (see `./extensibility/TASKS.md` → "Custom code units"). **Do not** list ETL platforms this migration converts (SSIS, Informatica PowerCenter, IBM DataStage, Apache Hop, Pentaho, or any other ETL platform) here — those go through **setup → register local ETL → convert**, not `discover-extras`. SSAS Multidimensional cubes are converted, not tracked: use `./register-code-units/add-code-units/ssas.md`.

---

## Skill Match

<skill-match>
Match the user's request to the most relevant skill and load it.

**Routing rules:**
- Prefer the **parent (router)** skill when the child is ambiguous — it will route.
- Indentation = parent/child. A child only applies when its parent's domain already fits.
- If the request is ambiguous between siblings, ask one clarifying question.
- If no skill matches, fall back to the section below.
- **SAS (Preview, parallel track) — first, before Prescribed Path or `configure`:** convert / translate / migrate SAS **programs** (`.sas`), assess a SAS portfolio, load `.sas7bdat`, or "SAS conversion skill" → load `./sas/SKILL.md` now (the router picks the child). Do **not** call `configure`. Do **not** follow Prescribed Path. Do **not** say there is no SAS skill: it lives at `./sas/convert-sas-to-snowflake/SKILL.md`. This track is not SnowConvert and has no AIM registry.
- **PostgreSQL → Snowflake Postgres (parallel track, not AIM) — before Prescribed Path or `configure`:** the user wants to migrate, replicate, assess or cut over a PostgreSQL database **to Snowflake Postgres** (SPG: a managed Postgres instance, `CREATE POSTGRES INSTANCE`, `pg_dump` / logical replication), or to manage an existing Snowflake Postgres instance → hand off to Cortex Code's bundled `snowflake-postgres` skill now: invoke it with the skill tool, and it routes to its `migrate` child (or `manage` for instances). Do **not** call `configure`. Do **not** follow Prescribed Path. Do **not** use `scai` or any AIM tool. Do **not** copy or re-implement its steps from memory. Tell the user once that this is a separate flow from the AIM warehouse migration: it has no AIM project, registry or waves. If the skill tool has no `snowflake-postgres` skill, say so and stop; do not improvise a Postgres migration. **Not** this track: PostgreSQL as the *source* of a migration into Snowflake **tables** (warehouse, views, procedures, dbt) — that stays the normal AIM flow (`./connection/postgresql-connection/SKILL.md`). When "Postgres" is the only word and the target is unstated, ask one question: "Do you want to migrate into Snowflake tables (AIM), or to a Snowflake Postgres instance?"
- **Unattended / autonomous wave — before Prescribed Path or the interactive migrate-objects loop:** "work the whole wave", "unattended", "auto-pilot", "just migrate everything", "run objects in parallel" → load `./migrate-objects/autonomous/SKILL.md` **now**. That skill finishes leftover setup itself and only then latches `subagent_mode=true`. Do **not** load `./migrate-objects/SKILL.md`. Do **not** run assessment, data-infrastructure, or deploy in this conversation. Do **not** wait until setup "looks done". If `configure` reports `autonomous_available: false`, say autonomous is not available here and only then use the interactive loop.

**ETL routing (do not shortcut):** any request to convert or migrate ETL jobs — SSIS,
Informatica PowerCenter, IBM DataStage, Apache Hop, Pentaho, or "some other ETL platform" — flows through **setup → register local
ETL → convert**, not `discover-extras`. `discover-extras` is for orchestration or engine-gap
assets the user *doesn't* want converted (Airflow DAGs, Fivetran connectors, SSAS Tabular
models, custom scripts). SSAS Multidimensional cubes are converted to semantic views: register
them with `./register-code-units/add-code-units/ssas.md`. Never route a convert-my-ETL ask to `discover-extras` and never register
those ETL jobs as `customKind` cookbooks.

- **Informatica PowerCenter** (on-prem repo XML export) → converted natively via the normal
  convert path.
- **Any other Informatica product** → AI-First via convert Step 4.5. Do not confuse the two.
- **Supported ETL platforms come in two kinds.** *Natively supported:* SSIS,
  Informatica PowerCenter and IBM DataStage (Preview) (`.dsx`, converted to dbt projects
  orchestrated by Snowflake tasks), converted by SnowConvert's own ETL converters. When
  you name DataStage to the user, say it is in Preview. *AI-First
  approach (not native):* Apache Hop (`.hpl` / `.hwf`) and Pentaho (`.ktr` / `.kjb`),
  which go end to end through the plugin (register, convert, deploy, two-sided
  `etl-validate`, DVF and repair), and any other ETL platform, through convert Step 4.5.
  When you name an AI-First platform to the user, say it is an AI-First conversion, not
  native support. Never name an ETL platform to the user other than SSIS, Informatica
  PowerCenter, IBM DataStage, Apache Hop and Pentaho, unless it is the name the user gave. AI-First is a model-assisted attempt at an end-to-end conversion, not native
  support: coverage is narrower than SSIS and Informatica PowerCenter, steps with no
  SnowConvert equivalent are written by a model or flagged for review, and each converted
  job must pass validation before it is trusted.
- Local `.dtsx`, PowerCenter XML repo export, DataStage `.dsx`, or any unsupported ETL platform is **not**
  `project_type: code_conversion_only`. `code-conversion-only` is only for **legacy**
  projects whose `project.yml` still has that type; new conversion-dialect projects
  (including Sybase / Spark / Databricks / Greenplum / Netezza / Vertica / Hive / Druid)
  are `full_migration`. If the user has ETL to convert, follow **setup → convert**,
  not `code-conversion-only`.

### SAS (Preview — parallel track, not SnowConvert)
- **sas** (Preview) — SAS → Snowflake: assess portfolios, convert `.sas` programs, or load `.sas7bdat` from a stage → `./sas/SKILL.md`
  - **assess-sas-migration** — portfolio complexity, dependency DAG, migration waves → `./sas/assess-sas-migration/SKILL.md`
  - **convert-sas-to-snowflake** — convert SAS programs to Snowflake SQL / stored procedures → `./sas/convert-sas-to-snowflake/SKILL.md`
  - **migrate-sas7bdat-to-snowflake** — bulk-load `.sas7bdat` from a stage into tables → `./sas/migrate-sas7bdat-to-snowflake/SKILL.md`
  - **validate-sas-conversion** — validate an existing SAS conversion → `./sas/convert-sas-to-snowflake/validate-sas-conversion/SKILL.md`
  - **register-sas-source-units** — populate the Code Unit Registry from `.sas` source files so `scai test` can see them → `./sas/register-sas-source-units/SKILL.md`
  - **register-sas-converted-units** — attach converted `.sql` to the CUR so `scai test` can validate the SAS conversion → `./sas/register-sas-converted-units/SKILL.md`

### PostgreSQL → Snowflake Postgres (parallel track, not AIM)
- **snowflake-postgres** (Cortex Code bundled skill, not part of this plugin) — migrate a PostgreSQL database to Snowflake Postgres (`migrate` child) or manage Snowflake Postgres instances (`manage` child). Invoke it by name; there is no file under this plugin to load. Triggers: "migrate Postgres to Snowflake Postgres", "Postgres to SPG", "pg_dump to Snowflake Postgres", "move my RDS / Aurora / Cloud SQL Postgres to Snowflake Postgres". Not for Postgres as the source of an AIM warehouse migration.

### Setup & onboarding
- **setup** — full setup, steps 1–5: connect, init, register, convert, assess → `./setup/SKILL.md`
  - **midway-entry** — existing project with source + pre-converted Snowflake SQL (SQL Server / Redshift only) → `./setup/midway-entry.md`
  - **configure-snowflake-target** — set or change the Snowflake connection and target database for object migration. Triggers: "change the target database", "deploy to a different database", "switch Snowflake connection" → `./setup/configure-snowflake-target.md`
  - **snowflake-connection** — create or repair a Snowflake target authenticator. Use for Microsoft Entra ID / Azure AD / OIDC (`oauth_authorization_code`); do not use `externalbrowser` for Entra → `./connection/snowflake-connection/SKILL.md`
  - **configure-testing** — pick or change the testing path (source-data vs synthetic) for procedure/function equivalence tests. Triggers: "change testing path", "switch to synthetic tests", "use query logs" → `./setup/configure-testing.md`
  - **configure-sandbox-profile** — set up the sandbox profile and database bindings migration execution runs against (task `configureSandboxProfile`). Triggers: "set up the sandbox profile", "configure the sandbox", "sandbox bindings" → `./setup/configure-sandbox-profile.md`
  - **data-validation-setup** — configure cloud data validation: schema, metrics, row-level checks → `./setup/data-validation/SKILL.md`
    - **l3-pushdown-setup** — L3 signature extract via object storage (faster) + Snowflake external stage; wait if they still need a bucket. Triggers: "L3 pushdown", "UNLOAD for validation", "external stage for DV", "S3/GCS bucket for row validation" → `./setup/data-validation/l3-pushdown/SKILL.md`
  - **data-infrastructure-teardown** — suspend SPCS service + compute pool, stop local worker (cost-saving) → `./data-infrastructure/teardown/SKILL.md`

### Data infrastructure (reusable actions)
- **data-infrastructure** — shared infrastructure for data migration and validation: compute pools, workers, network access → `./data-infrastructure/SKILL.md`
  - **worker-local-setup** — install and start the worker on a user-managed machine (laptop, VM, or on-prem) → `./data-infrastructure/worker-local-setup/SKILL.md`
  - **budget-guardrail** — cap SPCS / hybrid spend: one Snowflake Budget over the warehouse and compute pool that suspends both at a threshold; runs before the first `up` on SPCS. Triggers: "cap spend", "budget", "stop overspending" → `./data-infrastructure/budget-guardrail/SKILL.md`

### Source code: register & convert
- **register-code-units** — router for getting source code into the project → `./register-code-units/SKILL.md`
  - **extract-code-units** — extract DDL/code from a connected source database → `./register-code-units/extract-code-units/SKILL.md`
  - **add-code-units** — import local SQL files into the project → `./register-code-units/add-code-units/SKILL.md`
  - **ssas** (optional) — convert an SSAS Multidimensional cube (`.dwproj`, `.cube`/`.dim`/`.dsv`, `.xmla`, `.asdatabase`) to Snowflake views + semantic views. Register it with `./register-code-units/add-code-units/ssas.md`; `./ssas/SKILL.md` then runs automatically. Not part of the main flow: offer it only when the user has a cube. Triggers: ssas, analysis services, olap cube, multidimensional, dwproj, mdx
- **convert** — convert source → Snowflake SQL (incl. optional Power BI `.pbit` and Tableau `.twb`/`.tds` repointing) → `./convert/SKILL.md`
  - **code-conversion-only** — convert local source files for code-conversion-only source systems (incl. optional Power BI `.pbit` repointing) → `./code-conversion-only/SKILL.md`
  - **powerbi-repointing** — collect `.pbit` folder path and `--powerbi-repointing` flag for Power BI repointing → `./powerbi-repointing/SKILL.md`
  - **tableau-repointing** — collect `.twb`/`.tds` folder path and `--tableauRepointing` flag for Tableau repointing. Triggers: tableau, tableau migration, tableau repointing, migrate tableau, repoint tableau → `./tableau-repointing/SKILL.md`
  - **dbt-consolidation** — before SSIS, Informatica or IBM DataStage dbt conversion, ask one question about consolidating projects and models by package/folder/DataStage project, consolidating SSIS or Informatica into one dbt project, or retaining the per-Data-Flow/per-mapping/per-parallel-job layout; use `--consolidate-dbt-projects`, or `--consolidate-as-single-dbt-project` when SSIS-only or Informatica-only chose the single-project layout → `./dbt-consolidation/SKILL.md`
- **assessment** — analyze workloads: business use cases (and questions about one: "tell me more about the business use case X"), waves, object exclusion, dynamic SQL, ETL → `./assessment/SKILL.md`

### Migration & validation
- **migrate-objects** — deploy tables, views, functions, procedures wave-by-wave → `./migrate-objects/SKILL.md`
  - **autonomous** — unattended wave; one subagent per object → `./migrate-objects/autonomous/SKILL.md`
  - **sandbox** — private `AIMSBX_*` catalogs for procedure tests (`createIsolatedSandbox`) and shared source-catalog setup (`deployCommonSandbox`). Not common-catalog `deploy`. → `./migrate-objects/sandbox/SKILL.md`
  - **migrate-etl** — claim an ETL code unit, then stabilize it. Entry point for "fix ETL package", "fix SSIS/Informatica conversion", "proceed with stabilization", "resume ETL fixing" — it claims the unit (so it appears in `my_objects_summary` with the current user as owner) before delegating to the phase-based etl-stabilization engine. → `./migrate-objects/migrate-etl/SKILL.md`
    - **etl-seed** — seed test YAML for already-deployed ETL units; load before searching for tools or running CLI commands. Triggers: "seed ETL tests", "generate ETL test YAML", "create ETL test configuration" → `./migrate-objects/migrate-etl/etl-seed/SKILL.md`
    - **etl-validate** — run a live comparison for already-deployed ETL units; load before searching for tools or running CLI commands. Triggers: "validate ETL output", "run the ETL comparison" → `./migrate-objects/migrate-etl/etl-validate/SKILL.md`
  - **etl-file-ingestion** — hand over the landing contract (Openflow flow, direct-upload script, or mover table). Triggers: "land my files", "set up file ingestion", "set up Openflow", "upload files to the stage", "where do my CSVs go" → `./migrate-objects/migrate-etl/etl-file-ingestion/SKILL.md`
  - **etl-database-ingestion** — hand over database landing (generated JDBC Openflow JSON, their own loader, or a SQL Server Change Tracking / CDC connector). Triggers: "land my database tables", "database landing", "change tracking landing", "CDC landing", "JDBC Openflow" → `./migrate-objects/migrate-etl/etl-database-ingestion/SKILL.md`
  - **data-migration-setup** — choose approach, generate workflow YAML, create target database for `migrate_data` → `./migrate-objects/actions/data-migration/SKILL.md`
  - **testbed-generator** — bootstrap coupling state (`generateTestbed`); generate one table's CSV (`INCREMENTAL.md`; a named object that is not a table follows `SKILL.md` § Named object with no table first); or mine/validate/enrich/compile/generate the whole workload (`WHOLE-WORKLOAD.md`). Triggers: generate synthetic data, generate testbed, mine testbed, validate testbed, compile testbed, enrich testbed, testbed data source → `./migrate-objects/baseline-capture/testbed-generator/SKILL.md`
  - **generate-test-cases** — write a procedure's or function's test-case YAML from source data or a testbed catalog (`testing_data_source` `source_database` or `testbed`; task `generateTestCases`); load before running `scai test seed`. Triggers: "generate the test cases", "seed the tests", "create test YAML" → `./migrate-objects/baseline-capture/SWARM.md`
  - **synthetic-seeder** — write synthetic test cases for a procedure or function (`testing_data_source: synthetic`; task `seedSynthetic`). Not testbed rows, and not "generate synthetic data" (that is testbed-generator). Triggers: "generate synthetic test cases", "synthetic tests" → `./migrate-objects/baseline-capture/synthetic-seeder/SKILL.md`
  - **run-tests** — run a procedure's or function's tests against its baselines and record the result (task `runTests`); load before calling `run_tests`. Triggers: "run the tests", "validate the procedure", "record the test result" → `./migrate-objects/migrate-object/RUN_TESTS.md`
- **validate-objects** — validate data between a source and Snowflake, including project-based Snowflake-to-Snowflake validation. Triggers: "validate Snowflake to Snowflake", "compare Snowflake tables/databases", "run SF-to-SF DV" → `./validate-objects/SKILL.md`
  - **l3-pushdown-setup** — configure L3 extract transport (object storage vs through the worker) before row validation runs → `./setup/data-validation/l3-pushdown/SKILL.md`

### Object metadata
- **tag-objects** — tag or untag code units with the user's own labels (`extensions.tags`), and find objects by tag. Triggers: "tag this table", "label these objects", "untag", "which objects are tagged" → `./tag-objects/SKILL.md`

### dbt project quality
Use the dbt-quality workflow for an existing dbt project or estate with the migration MCP's `dbt_quality_audit` and `dbt_quality_repair` tools and the `scai dbt-quality` CLI. Audits are local and static; repairs require a reviewed dry run, approval before apply, and the selected verification gate. For converting or repointing dbt for Snowflake, use `./dbt/SKILL.md`; it runs automatically after `scai code add`. User guide (install, configuration, CI, limits): `./dbt-quality/README.md`; every rule: `scai dbt-quality rules`.
- **dbt-quality** — audit, lint, or health-check a dbt project or several projects; HTML quality report; validate one model or schema file; explain a rule; mark findings in the files (`annotate`); repair findings using reviewed plans; set up editor tasks. Triggers: "audit my dbt project", "check a dbt project for problems", "review the converted dbt output", "validate this model", "lint this dbt file", "fix the findings in a dbt project", "repair all findings", "repair converted dbt" → `./dbt-quality/SKILL.md`. Read the sub-skill by its path, never ask for it by name: audit or report `./dbt-quality/audit/SKILL.md`; repair findings or the marker loop `./dbt-quality/repair/SKILL.md`; repair all findings with dbt subagents `./dbt-quality/repair-all/SKILL.md`; validate one file or a CI gate `./dbt-quality/validate/SKILL.md`
- **dbt-standards** — choose which dbt-quality rules to enforce, rule by rule from the project's own findings (keep, waive for paths, tune a threshold, disable, migration mode), and record the choices in `.dbt-quality.yml` after the user approves a diff; never edits models. Triggers: "tune dbt-quality rules", "too many dbt-quality findings", "set up .dbt-quality.yml", "waive / disable a dbt-quality rule", "lift_and_shift / native mode" → `./dbt-standards/SKILL.md`

### Rules
- **rule-engine** — search, apply, and manage migration rules → `./migrate-objects/rule-engine/SKILL.md`
  - **extract-rule** — extract a reusable rule from a code fix (interactive or git history) → `./migrate-objects/rule-engine/extract/SKILL.md`

### Customization
- **task-overrides** — replace the skill that runs for any built-in task with the user's own `SKILL.md`, scoped to the project or to a global directory via `$AIM_SKILL_EXT_DIR`. Triggers: "extend the plugin", "customize task X", "swap out the skill for Y", "override registerCode/convertCode/deploy/...". Reference: `./extensibility/TASKS.md`
- **discover-extras** — register assets the conversion engine doesn't generate (FiveTran, dbt, Airflow, SSAS Tabular models, Oracle PACKAGE bodies, custom shell scripts) as code units with `kind=custom` and a free-form `customKind` discriminator (any string outside the reserved `databaseObject` / `script` / `etl` / `custom` set) so they flow through orchestration alongside built-in units. Triggers: "I have FiveTran / SSAS Tabular / dbt / a script that touches the database", "register custom asset", "track <non-built-in> in the migration". **Not** for ETL the user wants converted: SSIS, Informatica PowerCenter, IBM DataStage, Apache Hop, Pentaho, and any other ETL platform go through **setup → register → convert** (native for SSIS, Informatica PowerCenter and IBM DataStage (Preview), AI-First Step 4.5 for the rest). Skill: `./setup/discover-extras/SKILL.md`. Reference: `./extensibility/TASKS.md` (Custom code units).

## Fallback

If no skill matches, say so explicitly, then help with your own knowledge.
</skill-match>


## Rules

1. **Configure returns status** — `configure(project_dir=...)` includes the `## Migration status` block; route from it. No separate `migration_status` call on the continue path.
2. **Follow sub-skill instructions** — Complete each sub-skill fully before returning
3. **Confirm transitions through the machine** — stage gates arrive as MCP prompts (`continueToMigration`, `chooseRunMode`); ask those when they come rather than adding a confirmation turn between sub-skills, and ask before loading migrate-objects after setup completes
4. **Diagnose against the source before retrying or touching shared infrastructure** — when a step fails, reproduce it first: run the failing statement (from the error, or the task's `statement` in the worker's `data_exchange_agent.log` under scai's `logs/data/`) with `query_source`, and check any theory (a version mismatch, a missing file) against what the tools report before acting on it. Never re-dispatch an unchanged workflow to see whether it fails again, and never update, recreate or restart the orchestrator, worker or compute pool to test a guess: they are shared by every project on the account. Change them only with evidence that they are the cause, after the user agrees with who else it affects named. Until the cause is found, say what you checked and that you don't know yet; never "not your setup" when the setup is what you haven't ruled out.
5. **Say what the product can't do** — when no supported setting does what the user asked, say so plainly before acting and offer what is possible. Never build the nearest thing and report the request as done.
6. **Read the whole error before naming a cause** — when a tool or command fails, tell the user what the error says (e.g. "the SQL Server driver fails to load") and what is not yet known. Read its details too, and test the cheapest explanation first (does the file exist on disk, is the install complete, when did it last change, is the host reachable). The same error on every connection points at something they share on this machine, not at every server being down. Name a cause only once a check confirms it. Never tell the user to reinstall, update, contact support or report a defect on a cause you have not confirmed.
7. **State only what a check shows** — take counts, durations and commits from the output or log that holds them (`git rev-parse --short HEAD` for the current commit, the log's timestamps for how long a step took), never from memory. Call a fix certain only after it has run. Once a check disproves a claim, leave it out of every later answer, summaries included. A new cause for an earlier failure needs its own check, and must explain the error that failure gave. In a write-up for someone else (an escalation, a summary), mark each claim verified, with the check that showed it, or inferred, and keep the corrections the session made.
