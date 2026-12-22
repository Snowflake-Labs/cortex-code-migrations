# Customizing the migration plugin

The plugin walks each object through a sequence of tasks (register → convert → deploy → validate → ...). You can replace the skill that runs for any task with your own — useful when your team has a non-standard step (custom auth, in-house deploy tooling, extra validation, ...) without re-implementing the whole plugin.

This page is the contract you need: the list of overridable task ids, what each task is expected to do, and how to signal completion.

## How to override a task

Drop a `SKILL.md` under either path; the plugin loads it instead of the built-in skill the next time that task runs.

| Path | When to use |
|---|---|
| `<project_dir>/.scai/skills/<task_id>/SKILL.md` | Override scoped to a single project. Project-local overrides take precedence. |
| `$AIM_SKILL_EXT_DIR/<task_id>/SKILL.md` | Set `AIM_SKILL_EXT_DIR` to a directory you maintain (e.g. a shared internal skills repo). Used as a fallback when the project does not carry the override. |

Your override SKILL.md is loaded as a normal agent skill — write it the same way you would any other skill. There is no template to subclass and no required imports.

To replace the entire `main` pipeline for one `customKind` (FiveTran, Airflow, …), discovery writes `<project_dir>/.scai/skills/<customKind>.md` with the customer — see [Custom code units](#custom-code-units-kindcustom). That is a file, not a `<task_id>/SKILL.md` directory.

To check what's currently in effect, run:

```
migration_status(mode='extensions')
```

It returns the catalog of every overridable task, the default executor the plugin would use, and the path of any active override.

## How to exclude a task

Some tasks aren't relevant to every project. Disable one with the `configure` tool's `tasks` parameter — the plugin then treats it as `excluded` and follows the task's `excluded` branch instead of running it:

```
configure(tasks={"validateView": false})
```

The choice persists to `<project_dir>/.scai/config/plugin.yml` under `tasks.*`, so it holds across sessions.

- **Disable per-object tasks before registering any in-scope objects.** `main` tasks such as `validateView`, `migrateData`, and `validateData` are project-wide settings; new exclusions are rejected once an in-scope object is registered, including after a completed wave, so later waves cannot silently inherit them. Re-applying an existing disable is safe. One-time `setup` task exclusions are not subject to this timing guard.
- **Locked tasks can't be disabled.** Load-bearing steps are marked `locked` in the machine — `configure` rejects disabling them (the core setup steps, plus `registration`, `convert`, `deploy`, `etlStabilization`, `seedSynthetic`, `fixCode`).
- **Structural nodes can't be disabled.** Internal prompts, routers, and terminals have no executor to override — `configure` rejects attempts to exclude them too.

## Task catalog

Tasks fall into two categories: `setup` (one-time per project) and `main` (per-object migration). Below is every task id you can override; internal routing nodes and setup prompts are not listed.

<cat>

### `setup` (one-time per project)

| Task id | What it does |
|---|---|
| `dbtSetup` | Bootstraps a detected dbt project: resolves the source dialect from profiles.yml, initializes the project, and points the code-source step at local files so the generic dialect menu is never shown. |
| `midwayEntry` | Imports an existing pre-converted Snowflake project to be compatible with AIM projects. |
| `configureGit` | Configures git integration (main branch, remote, housekeeping commits). |
| `registerCode` | Pulls source SQL or ETL sources into the project. |
| `convertCode` | Runs the source → Snowflake conversion. |
| `dbtRepoint` | Agentic dbt repointing: validates and fixes dbt configs, macros, and refines converted SQL after the `--dbt` conversion. |
| `runAssessment` | Generates a migration assessment report. AIM first overlays the mode question as next_prompt (assessment_mode: full, waves_only or skip). Full then overlays Q1 (assessment_options); assessment/SKILL.md skips its Step 3 confirmation when those tokens are set, then still gathers Discovery / Data Lineage inputs before the two-turn dispatch. Waves only runs object exclusion and size-based waves and writes `.scai/assessment-waves-only-complete`. Skip disables this task (excluded) and puts every in-scope unit with no wave in wave 1. |
| `prepWorkload` | Makes sure no in-scope object depends on a missing or out-of-scope one before the migration walk: the agent fixes what the project's sources prove (temp tables, other spellings, unregistered DDL) and asks the user about the rest. |
| `configureSandboxProfile` | Configure a sandbox scai profile binding source and Snowflake target connections for iterative workload conversion. |
| `configureTesting` | Verifies the Snowflake side is ready for the chosen testing path (source data vs testbed). |
| `generateTestbed` | Bootstraps incremental testbed state from non-table coupling objects. Table CSVs are generated later by each table's deployCommonSandbox walker, in dependency order. On SQL Server, configure creates an empty AIMSBX_TB_* source catalog on the source connection and binds it in place of each source: entry not already bound to an AIMSBX_* catalog, and the rows load there. Other dialects, and a catalog configure could not create, keep the self-mapped entry: an extracted project then preserves its live source and loads no rows, and scai testbed load refuses any table holding rows it did not write. |
| `setupDataInfrastructure` | Configures the shared Data Migration & Validation infrastructure (compute pool for SPCS, or local) and generates the worker config, so it can be brought up at migration time with data_infrastructure(mode="up"). AIM overlays orchestrator/worker placement as next_prompt. |
| `dataStrategy` | Captures the project's data migration and validation strategy (migration type, sync strategy, extraction strategy, target table type; validation type + sync strategy) during setup so the choices are committed to the git main branch and shared with the team, instead of being decided ad hoc at first migration/validation. Snowflake-source projects skip the migration wizard and complete on validation type only. |
| `configureExtractionSource` | Configures the source database connection. |
| `prepareCode` | After the assessment and Continue, resolve file problems and missing references in a durable preparation loop, then refresh the migration plan (waves). The assessment report is not regenerated. |

### `main` (per-object migration)

| Task id | What it does |
|---|---|
| `registration` | Register (or update) one object's source DDL (per-object). |
| `convert` | Converts one object via SnowConvert (per-object). On SqlServer projects passes `--generate-source-bindable-format --generate-snowflake-bindable-format` (interactive and subagent); other dialects' settings do not define them, so they are left off. Deploy stays legacy-safe when no bindings yaml exists. |
| `dbtOrchestrator` | Validates configs, fixes macros, and refines converted dbt models for Snowflake. |
| `ssasOrchestrator` | Compiles an SSAS Multidimensional cube into a Snowflake physical view layer and one or more semantic views with the deterministic SSAS converter, then checks its manifest and validation evidence. |
| `deployCommonSandbox` | Populates the shared source catalog (WAVE_SRC) for one object, and only when `configure(subagent_mode=true)`. Tables/views/functions run this after convert: a table walker first spawns a testbed_generator helper that scoped-initializes, validates/enriches, compiles, and generates only that table (mutating CLI phases wait for a short pipeline lease rather than yielding; LLM enrich is concurrent), then this task deploys source DDL and loads the CSV (`scai testbed load --source-only --where`, expanded along the table's declared foreign keys, not the coupling cluster) only when `testing_data_source` is `testbed` or legacy `synthetic`; on `source_database` the live catalog already has data, and a table with no rows in the source catalog is accepted as an empty baseline and listed in the reply's `emptySourceTables` (a table an in-scope ETL unit inserts into is not probed: it is empty until the package runs). Views/functions/procedures deploy source DDL only. Procedures reach this after tests, then `deploy` onto Snowflake common, so both commons hold the object. CREATE is skipped when the object already exists. Interactive sessions skip this task because a live source already holds the objects, except a testbed project's tables (not the legacy synthetic path): its source catalog starts empty, so each table still generates and loads its rows here before `deploy` (an interactive Iceberg table keeps its direct `migrateData` route). Procedure EXEC stays in `createIsolatedSandbox`; this catalog is definitions, not a capture target. |
| `etlStabilization` | Stabilizes a converted ETL code unit (SSIS, Informatica, ...) and validates the functionality. |
| `auditDbtQuality` | Audits every dbt project of the migration in one in-process dbt-quality run. It lints all projects together so the cross-project rules see when projects should be consolidated, reports column findings where model output columns differ from the type and collation of the converted table DDL (the table named by the model or its alias, or the table its post-hook INSERT loads), and annotates the models with markers. It returns `delta`, the findings resolved and added since the previous audit, and `repairable`, the findings with an automatic repair per issue. A unit that passes with repairable findings runs `dbt_quality_repair`, then the audit again, before `deploy`. The inputs come from the project: the registry's dbt targets and table DDL, the `snow:` bindings and `.dbt-quality.yml`. It runs once every in-scope ETL unit with a dbt part has reached it, and stamps each waiting unit. Error findings in a unit's dbt projects, and column-contract (COL) findings left on its `table` and `incremental` models or on a table a post-hook loads, fail the unit into the fix loop with error `dbtQuality`. A registry dbt target with no project fails it with `dbtQualityInputs`, which needs a person. An ETL unit with no dbt part goes straight to `deploy`; disabling the task in `.scai/config/plugin.yml` skips it. |
| `validateEtl` | Runs the ETL comparison for the validate flow. A walker runs it with `walk_run(op="etl_validate")`, which runs `scai test etl-validate --platform <platform> --check-env` and, only when every check passes, the comparison for this unit, then reads the stamp the comparison wrote. Interactive sessions follow the etl-validate skill, which runs the same command. A `comparison` or `sql` failure enters the fix loop (applyRules, fixCode) in both modes; the run changed the sinks, so once the fix is in the walk resumes at `retryFrom`, which arranges the inputs again, and then validates. The comparison binds the unit's sandbox pair yaml while it lives, else the project bindings; a walker first pushes the package into its pair (`sandbox_object`) when the pair does not hold its files as on disk. A validated package goes on to extractRules (under `etl_sandbox: true`, a walker's SSIS unit first deploys it to the shared databases), so a fix becomes a rule the next package's applyRules can apply. |
| `seedEtlTests` | Validate flow: seeds the ETL test YAML (`scai test seed`; a walker through `walk_run seed`) and checks it can prove something. An interactive session confirms the YAML with the person; a walker has no person to confirm it. The seed op fails with a named error when it cannot: `EMPTY_COMPARISON` (no `comparison.tables` and no `comparison.sink: none`), `READ_TABLE_EMPTY` (a read table empty on either side), `SUSPICIOUS_KEY` (a key column excluded as a clock column, or null or repeated in a source sample), `SOURCE_SINK_NOT_EMPTY` (a replace sink holding rows on the live source). On a pass the walker records a `walk note` of the pairs, keys, exclusions and counts in place of the confirmation. A unit the seed skips with `no_executable_entry_point` (an Informatica mapping, which runs only inside its workflow) is excluded and its walk ends. |
| `validateEtlCoverage` | After a passing comparison, reads the package's testbed branch report (`.scai/testbed/branch-coverage/<package>.json`). Branches that got no rows (`not_covered`) go back to the testbed generator once per package: their read tables are regenerated and re-arranged, and the comparison runs again. A package with no pass to spend goes on to extractRules. What is still uncovered after that pass, and every `unknown` branch, is recorded on the unit and in the wave summary, never escalated. No report, or nothing uncovered, completes it without a dispatch. |
| `arrangeEtlData` | Validate flow, after `seedEtlTests`: readies the unit's own tables for the comparison (a walker through `walk_run arrange`, an interactive session through `setup_sandbox(mode="etl_arrange")`) and writes no other unit's table. Read tables are checked, never loaded: `READ_TABLE_EMPTY` (empty on either side) or `READ_COUNT_MISMATCH` (source and Snowflake counts differ) or `DEPENDENT_TABLE_MISSING` (not deployed on Snowflake yet; wait for its own unit) fails the task before anything is written, with every failed check reported together. A replace sink is emptied with `TRUNCATE` on Snowflake (a dynamic table is skipped); on a testbed `AIMSBX_TB_*` source catalog it is reset with `setup_sandbox(load_only)`. A sink in the unit's own pair (`etl_sandbox: true`) is not truncated: `deploy(sandbox=true, mode=reload_tables)` resets both halves from one origin, and the arrange fails unless both then hold the same rows. One holding rows on the live source fails with `SOURCE_SINK_NOT_EMPTY`. Only a sink the unit's `dependsOn` records it writing is touched, never while another walker claims it (a sink in the unit's own pair is no other walker's). A `target_prestate: source` sink is only counted. Row counts are read on SQL Server sources only; other sources still get their Snowflake sinks emptied. One whose seed names tables but that reads, empties, resets and deliberately skips none of them fails with `NOTHING_ARRANGED`, listing what it could not read; a seed naming no table (`sink: none`, files) completes. |
| `generateTestCases` | Generates a per-object test-case YAML from source-connected inputs (via `scai test seed`); reads source to build the cases, never writes to source. Used for both live source data and a generated testbed catalog. |
| `seedSynthetic` | Generates synthetic test inputs. |
| `seedScript` | Writes a BTEQ script's test YAML, resolving binding values and staging .IMPORT fixtures from the shell script that runs it via `scai test seed --bindings-from`; values that can't be resolved statically become `{ eval }` recipes or stay `__REPLACE_ME__` for manual fill, and bindings shared across scripts are hoisted to the global test_config.yaml. Requires the bteq binary on PATH. |
| `captureBaseline` | Captures a source object's output as a test baseline (procedures, functions, and BTEQ scripts). Call `run_tests(mode=capture)`; the tool injects `--database-bindings` from the object's leftover sandbox yaml after `createIsolatedSandbox`, else the project common yaml. |
| `createIsolatedSandbox` | For procedures, and SSIS ETL units on the validate flow when the project sets `etl_sandbox: true`, as a machine task, and only when `configure(subagent_mode=true)`. The object's first task after convert. An ETL unit's pair clones the tables its parts read and write and binds `AIM_DB` there; setup deploys no part of the package: `validateEtl` pushes it into the pair with `mode=redeploy_object` whenever the pair does not hold its files as on disk, as `runTests` does for a procedure (its dbt projects and tasks, bound to the pair yaml, with no registry update), and `deploy` puts it in the shared databases only once `validateEtl` passes, after which `walk finish` drops the pair. Creates the ephemeral `AIMSBX_*` catalogs unless a live leftover yaml already names a `ready` pair — then it does not DROP or CLONE. Leftover yaml that never reached `ready` is DROPped at the start of `mode=setup` so the retry remints. One sandbox deploy of an object runs at a time: a second call is refused with `setup_in_flight` naming the agent whose call holds it, so an unready pair is a corpse only when no call holds it. Converted-only procedures (no `source`, e.g. THROW_UDP) get a Snowflake-only binding: no SQL Server catalog and no `-t source`. Otherwise source side DROPs a leftover catalog of the same name first (captured `CREATE TABLE` is not idempotent), clones the closure's tables from the common catalogs named in `.scai/bindings/database-bindings.yaml` (`snow:`; an identity stub `hr: hr` is its own catalog), rebuilds them on the source from captured DDL, then deploys the closure's functions, views, and EXECUTE'd peer procedures on both sides, and this procedure on source only. Source rows follow `testing_data_source`: `source_database` copies the live source catalog's rows, `testbed` (or legacy `synthetic`) loads the testbed CSVs, and unset loads none and says so in the result. Every table in that closure is copied into the pair, whatever its `inScope` or `isMissing`, along with its schema (a new SQL Server database only has `dbo`); out-of-scope and missing procedures, functions and views are skipped on both sides and named in `sandbox.omittedDependencies`. Snowflake CREATE of this id is walker `redeploy_object` / sqlFixLoop, not a `ready` gate. Closure units with no source (SnowConvert helpers) are Snowflake-only even when the claimed procedure has a source twin. Walker calls: omit `mode` (or `mode=setup`) deploys the transitive closure (tables, peer functions/views/procs, this object on source) into the pair; `mode=redeploy_object` pushes this object onto Snowflake AIMSBX; after tests `deployCommonSandbox` publishes source DDL onto WAVE_SRC and `deploy` (no `sandbox`) pushes this object onto Snowflake common. `mode=reload_tables` resets the closure tables in that pair on both sides (testbed CSVs, or on `source_database` a fresh Snowflake CLONE plus a delete and recopy of the source rows); it is refused when `testing_data_source` is unset. Views and functions do not take this machine task; a sandbox_specialist may call `deploy(sandbox=true)` for one of them when fixture data must be reshaped for tests. The leftover yaml under `.scai/bindings/sandbox/{hash}.yaml` is that object's pair (`agent_id` only points at it), so `captureBaseline` and `runTests` both read this binding after MCP restart or a new Cortex child — two procedures never mutate the same rows. Interactive sessions skip this task and deploy to common. |
| `deploy` | Deploys one object to the Snowflake common catalogs. After sandbox tests, a procedure first publishes source DDL via `deployCommonSandbox`, then returns here. Success is INFORMATION_SCHEMA on those catalogs (`applyActiveBinding` is off so a live sandbox yaml cannot look done). A schema has no catalog view, so it completes from the stamp. An ETL unit completes from the stamp only while the database it names (`deployedTo`) still holds any dbt project, for a unit with a dbt part, and any task, for a unit with a task part (the check does not match the unit's own names); with no connection the stamp alone decides. An ETL unit on the stabilize route (and any deploy-only ETL unit) ends here: no seed or validation. AI-First units and the validate flow continue to `seedEtlTests`; when the project sets `etl_sandbox: true`, a walker's SSIS unit on the validate flow deploys here only after `validateEtl` passed in its pair, and goes on to `extractRules` (an Informatica unit keeps deploy first). An object missing from the catalog reads failed when `cloudStatus.deployment` holds an `sql`-classed failure (the walker's `advance`), so it enters sqlFixLoop; an `AIMSBX_*` `deployedTo` or an unclassified CLI error still reads pending, and a later `fixCode` completion clears it. |
| `validateView` | Validates a deployed view against its source. Only a tool's comparison completes it: `validate_data` on the view (the MCP's row compare records its verdict at `extensions.viewValidation`, which nothing else writes; a failed one stands until a new compare, run or hail-mary override) or a data validation run over it (its `validateView` attempt, read from DATA_VALIDATION; one that compared no values, L2 and L3 skipped, fails `uncompared`). An agent's `completed` with neither is refused. The `extensions.tasks.validateView` stamp keeps failures (its class also classes a failed compare or workflow it follows), a hail-mary override and legacy completions. A view with no `source` (converted-only, e.g. a SnowConvert helper view) has nothing to compare against: deploy routes it straight to `extractRules` (`source IS NULL`). |
| `migrateData` | Migrates data into a table. Interactive Iceberg tables skip `deploy` and reach this from `convert`; the orchestrator creates the database, schema, and Iceberg table here before loading. Subagent tables still `deploy`: sandbox setup forces a native target, and SQL Server runs synchronous `scai --direct` (no orchestrator). Interactive sessions are pure dispatch against the shared orchestrator+worker. |
| `validateData` | Validates migrated data against the source. SQL Server + subagent_mode is synchronous scai --direct (no orchestrator). Interactive sessions are pure dispatch against the shared orchestrator+worker. |
| `runTests` | Runs the scai test suite for an object. The `run_tests` tool (`mode=validate`, the default) injects `--profile` and `--database-bindings` from the object's leftover sandbox yaml when present, else the project common yaml. Isolation `--isolation-strategy bound` and `--restore-from-bindings` are added only for a procedure sandbox (the sandbox is the isolation, so nothing is cloned, but each case's mutated tables are restored from the common catalogs named in `.scai/bindings/database-bindings.yaml`). Under `subagent_mode`, procedure tests run in `AIMSBX_*` catalogs and then return to `deployCommonSandbox` (WAVE_SRC) then `deploy` (Snowflake common). Capture is `run_tests(mode=capture)` on the same object pair. `run_tests` returns a job id at once and runs scai in the background; `job_status(job_id, details=true)` carries the result under `details.result`, and a call on objects whose run is still going returns that run's job id (`already_running`) and starts nothing. |
| `improveCoverage` | Coverage helper (opt-in: `AIM_COVERAGE_HELPER`, SQL Server sources only). After a procedure's tests pass in its sandbox, `walk_run op=coverage` reads the procedure's Snowflake-side coverage from the last full validate and either returns the statements no case reached, which a `coverage_specialist` subagent first reviews from the code (exception handlers no test entered, ambiguous statements) and, when that review leaves the object below the bar, turns into new test cases, or records the task. The walker appends the rows, re-captures, re-tests and asks again, for a bounded number of rounds. Advisory: it only adds cases, and a failure never holds the object. |
| `verify` | Catch-all verification for a converted object whose type has no deploy/test path of its own (Oracle PACKAGE, PACKAGE_BODY, TYPE, TYPE_BODY, SYNONYM, ...), and for procedures/functions with no source side after they deploy (SnowConvert UDF helpers). Reached via convert's unfiltered `completed` transition (must stay last) or via deploy when `source IS NULL`. A SQL failure (including an invalidated helper whose named cases still mismatch the source builtin) enters sqlFixLoop the same way runTests does. |
| `extractRules` | Extracts reusable migration rules from a fix. An ETL unit on the validate flow reaches it once validated, and creates each rule with the `artifact_format` of the file the fix changed (`dbt_model` or `orchestration_sql`). |
| `applyRules` | Applies matched migration rules to an object. A rule applies only to its own `artifact_format`: a rule without one is a SQL-object rule. For an ETL unit on the validate flow (or AI-First) the server searches each part's files with that part's format (dbt model or orchestration SQL), and each match names its `file`. |
| `fixCode` | Diagnoses and fixes a failing object. |

</cat>

## Outcome vocabulary

Every task resolves to one **outcome**. Read-only detection (the resolver seeing a status source satisfied) and the `transition_status(status='advance', outcome=…)` write speak the same vocabulary:

| Outcome | Meaning |
|---|---|
| `completed` | The task finished successfully. |
| `failed` | The task could not finish; carries an `error` class (below). Routes into the fix loop, or the errored bucket. |
| `excluded` | The task was disabled for this project/object (see [How to exclude a task](#how-to-exclude-a-task)); the machine follows the task's `excluded` branch. |
| `skipped` | Deferred for now (not disabled) — the task may still run later. |
| `inProgress` | The task has started but has not completed. It remains the current blocking task. |

**`error` classes** (required on `failed`):

| Class | Use for |
|---|---|
| `sql` | A SQL/DDL bug the fix loop can address. |
| `infra` | A transient environment failure (timeout, connection drop, cancelled run) — retry with `reset`. |
| `data` | Set by the plugin, not by hand: a `validateData` run finished with mismatches. The walk stops there; resolve it with re-validation or a data/mapping fix, not the fix loop. |
| `human` | Only a person can resolve it. Don't set this class by hand — call `transition_status(status='escalate', task=…, asks=[…])`, which sets it for you. Passing `outcome='failed'` without an error class instead sends the object into the fix loop, where no code change resolves it. A judgment you *can* make is `status='note'` (does not park; review later), not this class. |

## Per-task contracts

Every entry below names the task id, what your override needs as input, and the signal that tells the plugin the task is complete. "Done when" is the only completion contract — once the listed condition holds, the plugin moves on.

> **Signaling completion.** After the work, call `transition_status(status='advance', task='<task_id>', outcome=…)` so `TASK_EVENTS` get an `advanced` row — do not leave completion to `migration_status` / `next_task` alone when a status source already looks done. For agent and mcpTool tasks, also call `transition_status(status='started', task=…, where=…)` once at skill entry (MCP tools separately emit `mcp_tool_started` / `mcp_tool_returned` around the tool call). The plugin still reads the "Done when" condition (registry field, file on disk, Snowflake object, job progress) to confirm; completed advances without a registry stamp are allowed when that source confirms and refused when it disagrees. Use `advance` for failures, judged outcomes, and overrides (`bypass` / `reset` / `skip`) as well. A registry-field "Done when" reads completed when `status = 'completed'` (or when the field exists, if it has no `status`).

> **Signaling completion via session config.** Setup tasks that gather user choices complete by calling the `configure` MCP tool with the relevant field set (e.g. `configure(source_language='sqlserver')`). The plugin reads from the session config to know the task is done.

> **ETL route selection.** Missing `etl_flow` and `etl_flow=stabilize`
> follow `convert` → `etlStabilization` → `auditDbtQuality` → `deploy`, and
> `deploy` ends the unit: nothing seeds or validates it afterwards.
> `etl_flow=validate` follows `convert` → `auditDbtQuality` → `deploy` →
> `seedEtlTests` → `arrangeEtlData` → `validateEtl` → `extractRules`, in
> interactive and autonomous sessions alike. When the project sets
> `etl_sandbox: true`, a walker's SSIS unit validates in its own sandbox pair
> first:
> `convert` → `auditDbtQuality` → `createIsolatedSandbox` → `seedEtlTests` →
> `arrangeEtlData` → `validateEtl` (pushes a stale package into the pair) →
> `deploy` (the shared databases) → `extractRules`. Deploy, dbt-quality and
> validation failures enter the fix loop (`applyRules` → `fixCode`).
> `auditDbtQuality` waits until every in-scope ETL unit with a dbt part has
> reached it (`allUnitsReached`), and is skipped for a unit with no dbt part
> or when disabled. The machine selects the route; the shared migration
> skills do not.

<cntrc>

### `setup` (one-time per project)

#### `dbtSetup`
- **Inputs:** A source directory containing dbt_project.yml (detected by the `detectDbt` gate).
- **Done when:** Project is initialized (`.scai/config/project.yml`) with `source_language` resolved from profiles.yml.

#### `midwayEntry`
- **Inputs:** An existing project tree containing source SQL and pre-converted Snowflake SQL.
- **Done when:** Project is initialized (`.scai/config/project.yml`) and at least one file exists under both `source/**/*.sql` and `snowflake/**/*.sql` (produced by `scai code sync`).

#### `configureGit`
- **Inputs:** A user who has opted into git. Reached only when enableGit answer is true.
- **Done when:** Session config has `git_main_branch` set.

#### `registerCode`
- **Inputs:** Either a configured source connection (extracted via scai), a folder of source files to register as-is, native ETL packages under `source/_etl/**` (SSIS `.dtsx` / Informatica PowerCenter), or AI-First ETL sources under `source/_etl_aifirst/**` (Apache Hop, Pentaho, and other platforms SnowConvert does not natively convert — registered via `create_registry_unit`).
- **Done when:** Project is initialized and an import succeeded: at least one unit is registered in the Code Unit Registry (SQL, native ETL, dbt, or AI-First ETL via `create_registry_unit`), or `reports/AddReport.*.csv` exists, which `scai code add` writes only after a successful add (code-conversion-only projects register no units). Files under `source/` alone are not enough: a failed `scai code add` or `scai code extract` can leave them there.

#### `convertCode`
- **Inputs:** Registered source code from the `registerCode` task.
- **Done when:** Project is initialized, `<project_dir>/snowflake/**/*.sql` exists, and a convert succeeded: `reports/ConversionSummary.*.txt` exists or a registry unit has `codeStatus.conversion.status = 'completed'` while no in-scope SQL unit is still pending. scai writes the summary only once every check that can fail the convert passed. Converted SQL alone is not enough: the engine writes it mid-run and leaves it on failure.

#### `dbtRepoint`
- **Inputs:** A dbt project converted by `scai code convert --dbt` (kind=dbt CUR entries).
- **Done when:** The dbt skill has finished agentic refinement. It writes `<project_dir>/.scai/dbt-repoint-complete` as a deterministic project-scope completion signal (a `registryField` status object is per-object and cannot be read by the project-scope Setup machine).

#### `runAssessment`
- **Inputs:** A converted project from the `convertCode` task.
- **Done when:** `scai assessment report` has finished: it writes `<project_dir>/assessment/report/index.result.json` beside the HTML hub as its last step, on success and on PDF failure. The HTML and PDF alone do not: the HTML lands before the PDF render, and the command still archives the conversion reports after the PDF. Or `<project_dir>/assessment/multi_report.html` exists, the report an earlier release wrote, so a project assessed before the hub layout is not asked to assess again. Or a waves-only run wrote `<project_dir>/.scai/assessment-waves-only-complete`. Reports anywhere else, including the older stamped names directly under `assessment/` and the analysis children's pages under `artifacts/assessment/`, never count, and setup does not search the project for them.

#### `prepWorkload`
- **Inputs:** An assessed project whose user chose to continue into migration setup (`continueToMigration`, then run mode and git).
- **Done when:** No in-scope unit the walk has still to finish has a `dependsOn` edge to a missing stub, to an id the registry does not hold, or to an out-of-scope unit with a missing one behind it, i.e. no object would park on a dependency nothing deploys. Also done once setup went past this step (`configureSandboxProfile` is done, or a later step is in `committed_setup_tasks`), so a project set up before it existed is never sent back. The commit loop commits nothing past it while it has work left.

#### `configureSandboxProfile`
- **Inputs:** Chosen source and Snowflake connections; confirmed source→Snowflake database bindings written to `.scai/bindings/database-bindings.yaml`.
- **Done when:** Session config has `snowflake_connection`, a `sandbox_profile` that resolves to a `sandbox: true` profile in `.scai/config/profiles.local.yaml`, and `source_connection` unless `migration_scope` is `deploy_only` or `no_source_connection=true`, and, when ETL units exist under a bindings profile, a `snow: AIM_DB:` entry in the bindings file — a finished project without one comes back to this step. Call `configure(sandbox_profile=..., source_connection=..., snowflake_connection=..., ensure_target_database=true)` after `scai profile create --sandbox`; never `snowflake_database` once the bindings file exists. `no_source_connection=true` replaces `source_connection` only for a project with nothing to extract whose AI-First ETL runs through an `external_command` launcher; `configure` refuses it otherwise.

#### `configureTesting`
- **Inputs:** Source and Snowflake connections from `configureSandboxProfile` (or `configureSnowflakeTarget` on the Snowflake-source path); the testing path choice from `chooseTestingPath`; optionally a query-log CSV.
- **Done when:** Session config has `testing_data_source` set — call `configure(testing_data_source=...)`. A SQL Server testbed on the validate ETL route also needs the `testbed_source_odbc` prereq to have passed: `configure(ensure_metadata_schema=true)` runs `scai testbed load --check-source`, which opens the source the way the walkers' testbed loads will. Any other project, including a SQL Server testbed with no `etl_flow` or on `stabilize`, reads `not_applicable`: there a missing ODBC driver first shows at the walkers' testbed loads.

#### `generateTestbed`
- **Inputs:** A converted, assessed workload with testbed mining artifacts under `artifacts/**/testbed/*.testbed.json`. A source connection is still required downstream.
- **Done when:** The incremental bootstrap deliverable exists at `testbed/bootstrap/summary-view.json`. This deliberately says nothing about table CSVs; each table's deployCommonSandbox task owns its own scoped generation and source load.

#### `setupDataInfrastructure`
- **Inputs:** A configured Snowflake target and source connection from `configureSandboxProfile` (non-Snowflake) or `configureSnowflakeTarget` (Snowflake-source).
- **Done when:** Either `.scai/config/dew_configuration.toml` (worker config, written for both local and SPCS) or `.scai/settings/cloud-migration.yaml` (SPCS compute pool) exists, or plugin.yml records `data_orchestrator_placement: direct` (a small SQL Server source: no orchestrator or worker, so neither file is written). The setup walkthrough writes the worker config, so local completes here too — unlike the dashboard `dataInfrastructure` tile, which still requires a compute pool.

#### `dataStrategy`
- **Inputs:** A source language chosen in setup and the intent to migrate/validate table data (the data-infrastructure step establishes that intent).
- **Done when:** The data-validation-setup wizard and, for non-Snowflake sources, the data-migration-setup wizard (`progress_setup(mode="data_validation"|"data_migration")`) have run to completion: every question they ask, the re-run strategy included, is answered. Snowflake-source projects skip the migration wizard.

#### `configureExtractionSource`
- **Done when:** Session config has `source_connection` set — call `configure(source_connection=...)`. A project with nothing to extract whose ETL is AI-First (source side run by an `external_command` launcher) may instead record `configure(no_source_connection=true)`.

#### `prepareCode`
- **Inputs:** The assessed project, any import and conversion attempts the loop saved, and user decisions; new files may join any round.
- **Done when:** Every delivered SQL file is readable or approved for exclusion, current in-scope code is converted with no missing dependencies, and, when the loop changed the code, its migration plan has been refreshed. Also done once setup went past this step, so a project set up before it existed is never sent back.

### `main` (per-object migration)

#### `registration`
- **Inputs:** Object id with source DDL available.
- **Done when:** Registry field `codeStatus.registration` reads completed.

#### `convert`
- **Inputs:** Registered object.
- **Done when:** Registry field `codeStatus.conversion` reads completed.

#### `dbtOrchestrator`
- **Inputs:** Converted dbt project in snowflake/models/; source platform resolved from project config or profiles.yml.
- **Done when:** Registry field `codeStatus.dbtRepointing` reads completed.

#### `ssasOrchestrator`
- **Inputs:** An SSAS Multidimensional project registered as one `kind=custom` unit with `source.customKind=ssas_multidimensional_cube` (via `register_units`); an optional SQL source and Snowflake target for validation.
- **Done when:** Registry field `extensions.tasks.ssasOrchestrator` reads completed.

#### `deployCommonSandbox`
- **Inputs:** Converted object whose dependencies have completed their own deployCommonSandbox. Testbed setup bootstrap has initialized non-table coupling objects. Procedures arrive after passing tests.
- **Done when:** `SANDBOX_EVENTS` latest `source_ready` / `source_failed` watermark is `source_ready`.

#### `etlStabilization`
- **Inputs:** A converted ETL code unit (converted artifacts + source definition resolved from its registry entry); its dependency tables deployed. New units require Stage-0 `stabilize_prepass.py` / `prepass_receipt.json` before planning; tracking is residual-only; multi-unit estates claim via `unit_walker.py`.
- **Done when:** Registry field `codeStatus.stabilization` reads completed.

#### `auditDbtQuality`
- **Inputs:** Every in-scope ETL unit with a dbt part converted, and stabilized on the default flow.
- **Done when:** Registry field `extensions.tasks.auditDbtQuality` reads completed.

#### `validateEtl`
- **Inputs:** ETL test YAML present from seedEtlTests; the unit deployed (under `etl_sandbox: true`, a walker's SSIS unit into its sandbox pair); source and Snowflake connections configured (no source connection with `external_command.side: source`); executed packages deployed. Under `etl_sandbox: true` no walker unit has the deploy precondition, since session config cannot name a unit's platform; an Informatica unit still deploys first by route order.
- **Done when:** `scai test etl-validate` stamps registry field `codeStatus.validateEtlValidate` completed (failed runs stamp failed + error). The field keeps the name of the task this one replaced, because `scai test etl-validate` writes it. Units skipped for a missing YAML stay pending.

#### `seedEtlTests`
- **Inputs:** Converted ETL unit deployed to Snowflake (deploy enforced via precondition), or under `etl_sandbox: true` bound to its own sandbox pair for a walker's SSIS unit (route order, not a precondition). It waits until the procedures its parts EXECUTE pass `runTests` and the packages they Execute pass `validateEtl`; one no deploy will create (missing, out of scope, local dbt) does not hold it. Under `etl_sandbox: true` no walker unit has the deploy precondition, since session config cannot name a unit's platform; an Informatica unit still deploys first by route order.
- **Done when:** Registry field `extensions.tasks.seedEtlTests` reads completed.

#### `validateEtlCoverage`
- **Inputs:** A passing validateEtl and the package's branch report from the testbed run.
- **Done when:** No report, no `not_covered` branch, or `extensions.testing.branchCoverage` records the package's pass (`passes`, remaining `gaps`, `unknown`).

#### `arrangeEtlData`
- **Inputs:** ETL test YAML from seedEtlTests; ETL unit deployed to Snowflake (deploy enforced via precondition), or under `etl_sandbox: true` its sandbox pair ready for a walker's SSIS unit (route order, not a precondition). Under `etl_sandbox: true` no walker unit has the deploy precondition, since session config cannot name a unit's platform; an Informatica unit still deploys first by route order.
- **Done when:** Registry field `extensions.tasks.arrangeEtlData` reads completed.

#### `generateTestCases`
- **Inputs:** Object that needs test inputs; configured source connection.
- **Done when:** Per-object YAML at `<project_dir>/<files.artifacts.path>/test/<name>.yml` contains at least one test case entry.

#### `seedSynthetic`
- **Inputs:** Object that needs test inputs (no source connection required).
- **Done when:** Per-object YAML at `<project_dir>/<files.artifacts.path>/test/<name>.yml` contains at least one test case entry.

#### `seedScript`
- **Inputs:** A converted BTEQ script unit; the shell script(s) that set its variables and run bteq (plus any invocation args); configured source connection; bteq binary installed.
- **Done when:** Per-object YAML exists at `<project_dir>/<files.artifacts.path>/test/<name>.yml`.

#### `captureBaseline`
- **Inputs:** Object with seed data; configured source connection.
- **Done when:** Procedures/functions: `VALIDATION.BASELINE_METADATA` has a row for the object whose `SUCCESS` is true, or whose `ROW_COUNTS` sum to more than zero. A row stamped with a `CODE_UNIT_ID` counts only for that code unit; an unstamped row matches by target name. Only suites whose YAML is still in the object's `test/` folder count (a `TEST_NAME` that is the stem of a current `*.yml`, or the legacy `''`), and only on the object's newest capture date, so a deleted or renamed suite or an older capture cannot complete it. A capture older than the object's latest `reset` of this task does not count. A failed capture with an empty count stays pending. This does not read `SANDBOX_EVENTS.source_ready`. BTEQ scripts have no rows in that table, so they fall through to registry field `extensions.tasks.captureBaseline`.

#### `createIsolatedSandbox`
- **Inputs:** Converted procedure SQL, or a converted SSIS ETL unit on the validate flow under `etl_sandbox: true`; table dependencies already validated (`validateData`). The `walker` machine waits only for their `migrateData`, so its sandbox tests start while their data is still being validated; its final `deploy` still waits for `validateData`.
- **Done when:** `live_bindings` returns a binding (`SANDBOX_EVENTS` ready watermark with parseable DETAIL). Ready is source closure + this object + data and Snowflake closure only — not this object's converted body.

#### `deploy`
- **Inputs:** Converted SQL for the object. An ETL unit, whose own `dependsOn` is empty, waits for the deploy of every table its parts read or write, and of the tables behind a view they read; one no deploy will create (missing, out of scope, a parameterized reference) does not hold it.
- **Done when:** Snowflake metadata on the common catalogs (schema: `cloudStatus.deployment`; ETL: that record, confirmed by the dbt projects and tasks in its database).

#### `validateView`
- **Inputs:** Deployed view; configured source connection.
- **Done when:** The view's latest `validate_data` comparison passed (`extensions.viewValidation`, else its latest data validation workflow).

#### `migrateData`
- **Inputs:** A converted table (deployed for native and subagent targets; created by the orchestrator for interactive Iceberg targets) and a configured source connection. Interactive path also needs shared data infrastructure brought up once via data_infrastructure(mode="up").
- **Done when:** Live cloud migration job reports the table loaded (DATA_MIGRATION.TABLE_PROGRESS).

#### `validateData`
- **Inputs:** Object with migrated data. Interactive path also needs shared data infrastructure brought up once via data_infrastructure(mode="up").
- **Done when:** Live cloud validation job reports every enabled level done (DATA_VALIDATION.TABLE_PROGRESS_DETAIL), and L2 or L3 compared values. A run with L1 (schema and counts) only reads failed with error `uncompared`, and no agent may override it: only a person's `resolution='unvalidated'` passes it over, and the table then counts as unvalidated, never validated.

#### `runTests`
- **Inputs:** Object with a captured baseline; procedures and functions are also deployed first (BTEQ scripts are not).
- **Done when:** The latest run of every test case in `VALIDATION.RESULTS` passed. A leftover `codeStatus.testing` stamp is read only as a fallback for legacy projects; nothing writes that field.

#### `improveCoverage`
- **Inputs:** A procedure whose `runTests` passed under `subagent_mode`, with a coverage report from that run.
- **Done when:** Registry field `extensions.tasks.improveCoverage` is set: the procedure reached the coverage bar, no gap a case could reach is left, a round gained nothing, or the round limit was hit.

#### `verify`
- **Inputs:** A converted object of a type the machine routes nowhere else, or a deployed procedure/function with no source counterpart.
- **Done when:** Registry field `extensions.tasks.verify` reads completed.

#### `extractRules`
- **Inputs:** A fixed object's diff (the change you want to make reusable).
- **Done when:** Registry field `extensions.tasks.extractRules` is set, or the object's converted SQL is unchanged since its last conversion.

#### `applyRules`
- **Inputs:** An object with outstanding issues that one or more migration rules apply to.
- **Done when:** Latest `advanced` / `overrode` event in `TASK_EVENTS` (and the local spool) for this object+task, unless a later failed `runTests` result, `sql`-classed `deploy` failure, failed ETL validation or failed dbt-quality audit landed after that stamp.

#### `fixCode`
- **Inputs:** A failing object (compilation error, EWI, test failure).
- **Done when:** Latest `advanced` / `overrode` event in `TASK_EVENTS` (and the local spool) for this object+task, unless a later failed `runTests` result, `sql`-classed `deploy` failure, failed ETL validation or failed dbt-quality audit landed after that stamp.

</cntrc>

## Custom code units (`kind=custom`)

Per-task overrides and custom machines are about **how** work runs. Custom code units are about **what** work runs on. The conversion engine generates a known set of object kinds (tables, views, procedures, functions, SSIS packages, …); anything outside that — orchestration tools (FiveTran, Airflow, Informatica), BI assets (SSAS Tabular models, Tableau extracts, dbt models), object kinds the engine doesn't generate yet (Oracle PACKAGE bodies, SQL Server triggers in some flows), or hand-maintained scripts — won't show up in the registry unless you put it there yourself.

The registry's top-level `kind` is a closed enum with four values: `"databaseObject"`, `"script"`, `"etl"` (the three the conversion engine emits) and `"custom"` (everything else). Custom units carry an additional `customKind` discriminator on `source` and `target` — that's the free-form string the agent uses to group, filter, and route. Each custom unit carries:

- **`kind`** — always `"custom"` for these units. The closed enum keeps registry queries and bindings simple.
- **`source.customKind` / `target.customKind`** — the free-form discriminator (`"fivetran"`, `"ssasCube"`, `"oraclePackage"`, `"airflowDag"`, …). Pick a stable name; this is what `query_registry where="source.customKind = '<x>'"` filters on. Cannot be one of the four reserved Kind values.
- **`source.name`** — display name.
- **`source.objectType`** — *optional*. When the asset maps cleanly to a built-in `ObjectType` (e.g. an Oracle PACKAGE → `package`), set it so the unit groups with its siblings in `migration_status`. `"other"` is fine when nothing fits.
- **`files.source.path`** — *optional* path to a config file or definition, **relative to the project root** (e.g. `"source/fivetran/orders_sync/connector.py"`). Assets living outside the project must be copied under `<project_dir>/source/` first; an absolute or escaping path is reported in `warnings[]` because it breaks for every other checkout.
- **`dependencies.dependsOn[]`** — ids of other units (built-in or custom) this one reads/writes. `requiredBy` back-edges and `planning.topologicalRank` are derived from this by the registry on every write — never hand-write either.
- **`extensions.machine`** — name of the state machine that drives this unit, as a plain string. Only the four compiled-in machines resolve (`main`, `setup`, `data-migration-setup`, `data-validation-setup`); see the gap note below. When unset or unresolvable, a `.scai/skills/<customKind>.md` skill (if present) replaces `main`; otherwise the unit walks `main`.

### Registering custom units

One tool, `register_units`, three shapes. Search that name if the tool is not already loaded — there is no `register_custom_unit` / `register_custom_units_from_manifest`.

| Shape | Call | When |
|---|---|---|
| One unit | `register_units(custom_kind, name, ...)` | Walking the user through one item. |
| A list | `register_units(entries=[...])` | Manifest with many entries (CSV/JSON/YAML the user has on hand). |
| Findings | `register_units(expected_slugs=[...])` | Investigation agents already wrote `.scai/tmp/extras/findings/<slug>.json`. |

It rejects the four reserved Kind values (`databaseObject`, `script`, `etl`, `custom`) as a `customKind`. Built-in kinds go through the regular `scai code add` / `scai code extract` paths. Per-row failures are collected into `failed[]` rather than aborting the run.

Snake_case (`custom_kind`, `source_path`, `depends_on`, `expected_slugs`) and camelCase (`customKind`, `sourcePath`, `dependsOn`, `expectedSlugs`) both work. `dependsOn` takes either a JSON array of ids or a comma/newline-separated string.

Every shape returns the same envelope — `registered[]` (each row has `id`, `customKind`, `name`, `machine`, `dependsOnResolved`, `dependsOnMissing`, `warnings`) plus `failed[]` / `withMissingDependencies[]` / `withWarnings[]`. Read `dependsOnMissing`: ids in it are recorded but match no unit, which is expected when the dependency is registered later and a typo otherwise. Read `warnings`: an unresolvable machine name (unit uses a `.scai/skills/<customKind>.md` skill if present, otherwise `main`) or a `sourcePath` that isn't repo-relative. Don't re-query to confirm the write — `query_registry`'s default projection is `id` / `source` / `files`, so `dependencies` and `extensions` come back absent and the unit looks empty. Pass `fields=["*"]` if you do need to read them back.

Investigation fans out; the write does not. Investigation agents write one JSON fragment each under `.scai/tmp/extras/findings/<slug>.json`. The orchestrator calls `register_units(expected_slugs=[...])`, which merges those files and registers — it does not concatenate fragments in context. Registry writes take an exclusive lock and each triggers a registry-wide graph refresh, so parallel writes from the agents themselves are slower than one batch and fragment the failure report.

### Per-customKind skills

Discovery writes `<project_dir>/.scai/skills/<customKind>.md` with the customer (one cookbook per kind, reused for every object of that kind). When that file exists, those units skip `main` (register → convert → …) and run the skill as their whole workflow. Completion is the same stamp `verify` already uses:

```
transition_status(status='advance', task='verify', outcome='completed', where="id IN ('<id>')")
```

Done when `extensions.tasks.verify` reads completed. `next_objects` / `next_task` carry `skillPath` pointing at the file. The file must be a procedure (On Entry → steps → stamp); see `setup/discover-extras/cookbook-template.md`.

A loaded `extensions.machine` still wins when that name is compiled in. A `verify/SKILL.md` task override does not steal these units.

### Gap: per-customKind machines are not implemented

`Machines` loads only the four machines compiled into the server. Nothing reads `<project_dir>/.scai/machines/`, so a machine file written there is inert, and `extensions.machine` naming it resolves to nothing — `machine_for_unit` then uses a `.scai/skills/<customKind>.md` skill if present, otherwise `main`.

Consequences to keep in mind when extending this area:

- Don't author a per-`customKind` machine file and report the flow as wired. The fallback is silent at resolve time; the only signals are `warnings[]` on each `registered[]` row (`withWarnings[]` on the `register_units` report) and the `Warning:` line from `update_registry(field="extensions.machine", ...)`.
- The executor kinds are `mcpTool`, `shell`, and `agent`. There is no `manual` kind and no `instructions` field — a machine using them fails to deserialize, which is a second reason a hand-written machine never takes effect.
- Making this real means loading and validating `.scai/machines/*.json` into `by_name` alongside the built-ins, and threading `project_dir` into the ~15 `Machines::load_builtin()` call sites. That's a feature, not a doc fix.

### Invoking discovery

The skill at `setup/discover-extras/SKILL.md` registers the units, then co-authors a `.scai/skills/<customKind>.md` cookbook per kind with the customer. Load it when the user has extras to register — it is not a step in the compiled `setup` machine.

Re-entering the skill at any time afterward is safe — it picks up where the user left off and lets them add more units.

### Worked example: FiveTran sync depends on a table

1. Register the FiveTran sync as a custom unit pointing at the table it reads from:
   ```
   register_units(
     custom_kind="fivetran",
     name="orders_sync",
     source_path="source/fivetran/orders_sync.yaml",
     depends_on=["<id-of-dbo.Orders-table>"],
     description="Daily ingest from Shopify",
   )
   ```
   Check `dependsOnMissing` on the registered row — if the table id is in there, look it up again with `query_registry` before moving on. `requiredBy` on the table and `topologicalRank` on the sync are filled in by the registry; don't touch them.
2. Discovery writes `.scai/skills/fivetran.md` with the customer (what "done" means, how one connector is migrated). Leave `machine` unset — a `fivetran-flow` machine can't load (see the gap above).
3. Run `migration_status(mode="next_objects")` — once the table the sync depends on is migrated, the FiveTran sync appears in the queue with `skillPath` pointing at that cookbook.
