# snowflake-migration MCP Server

Rust MCP server that exposes Snowflake database migration tools — registry status, rule engine, testing orchestrator, deployment, and direct SQL execution — to any MCP-compatible client.

Snowflake connectivity: the desktop app, shipped plugin binaries, and Plugin CI compile with `--features universal-driver` (the crate default) and run SQL in-process through `sf_core` (bounded pool, `MIGRATION_SQL_POOL_SIZE`, default 8, `1` = serial). There is no `scai mcp worker` subprocess. No Python runtime is required.

## Metadata database

Setup's `configure(ensure_metadata_schema=true)` creates a metadata database in the user's Snowflake account, `SNOWCONVERT_AI` (with the project's database prefix, if any) unless `metadata_database` in `.scai/config/plugin.yml` or the `CUSTOM_SNOWCONVERT_DATABASE` env var names another (`src/snowpark.rs` `metadata_database`); `recreate_metadata_database=true` starts it fresh. It is separate from the target `snowflake_database`. Several projects can share one: each project's rows carry its `project_id` from `project.yml` (`Config::project_key`), and only a legacy project without one falls back to its target database as the key. Once a project has used one, moving it to another while the old one still runs `DATA_MIGRATION_SERVICE` or unfinished workflows, or cannot be checked, is refused until `confirm_metadata_database_switch=true` (`src/schema_manager.rs` `guard_metadata_database_switch`), and `data_infrastructure` `status` / `down` report such leftovers as `stranded_orchestrators` without touching them.

Normal setup deploys the server's own three schemas, listed in `src/cloud_state/schema/catalog.rs` `features()`:

- `COMMON`: the cloud-state feature tracker and project-key migrations. The .NET data stack uses this schema too.
- `RULE_ENGINE`: the rule search and repair catalog (`RULES`, `RULE_EVENTS`, `CODE_UNITS_SQL`).
- `ORCHESTRATION`: `OBJECT_CLAIMS`, `TASK_EVENTS`, `TASK_ATTEMPTS`, `ESCALATIONS`, `SANDBOX_EVENTS`, `CASE_ACCEPTANCES`, `TASK_INVALIDATIONS`, `AGENTS` and `AGENT_ACTIONS`. See `crates/mcp-server/design/state.md` for how the resolver reads them.

`DATA_MIGRATION`, `DATA_VALIDATION` and `TEMP` belong to the .NET data stack and are installed by `scai data migrate-schema` once data migration is opted in.

These are internal: the app's prompt keeps them out of the agent's updates and explains them only when the user asks (`ai/app/app-skills/aim-app-guide/SKILL.md`).

## Tools

### Configuration

| Tool | Description |
|------|-------------|
| `configure` | Set session defaults: `project_dir`, `source_connection`, `snowflake_connection`, `snowflake_database`, `dashboard_port`. Call once at session start. Also `subagent_mode` (latch persisted to plugin.yml) and `require_independent_override_accept` (persisted to plugin.yml) — see below. |

### ETL route (`etl_flow`)

`configure(etl_flow=…)` or `etl_flow:` in `.scai/config/plugin.yml` picks the ETL route after conversion. It locks once post-convert ETL work starts.

| Value | Route |
|-------|-------|
| absent or `stabilize` | Default. `convert` → `etlStabilization` → `auditDbtQuality` → `deploy`, where it ends (`TASKS.md`). |
| `validate` | `convert` → `auditDbtQuality` (dbt parts) → `deploy` → `seedEtlTests` → `arrangeEtlData` → `validateEtl` → `extractRules`, no stabilization (full route in `skills/migration/extensibility/TASKS.md`). Interactive and autonomous sessions walk the same tasks; each task has a walker card (subagent mode) and an interactive skill. Deploy, dbt-quality and validation failures enter the shared fix loop (`applyRules` → `fixCode`); after a validation fix the walk arranges the inputs again before it re-validates. An unresolved Script Task (`SSC-EWI-SSIS0004`) fails `deploy`, and the fix loop resolves it. `seedEtlTests` waits until the procedures a package EXECUTEs pass `runTests` and the packages it Executes pass `validateEtl`; a walker's seed is checked by a guard instead of a person. `arrangeEtlData` only counts the tables a unit reads and empties only its own sinks (`walk_run arrange`, or `setup_sandbox(mode="etl_arrange")` interactively). A validated package goes on to `extractRules`, which records each fix as a rule scoped to its `artifact_format` (`dbt_model` or `orchestration_sql`). After a wave, `migration_status(mode="defects")` writes the ETL engine defects its repair records name to `reports/engine-defects/`. AI-First units take this route whatever the project flow. The setup prompt `chooseEtlFlow` offers this one and `stabilize`. |

### Per-agent identity (`subagent_mode`)

One MCP session serves an orchestrator and every subagent under it, so the transport cannot tell two callers apart (measured on stdio and streamable HTTP alike — the session tracks the client process, not the caller). Cortex stamps identity on Pre/PostToolUse (`agent_id` = child conversation session id; absent on the parent — the same payload still has `session_id`). A PreToolUse hook copies that onto every MCP `tool_input.agent_id` (always override caller-supplied values). Parent + `subagent_mode` latch → the PreToolUse `session_id` (persisted at `.scai/config/orchestrator_agent_id`). Interactive (no latch, no hook `agent_id`) → leave the call alone. Do not pass `agent_id` yourself — it is a system field. A separate PreToolUse hook on Task fills `tool_input.model` from `$AIM_MODEL_<SUBAGENT_TYPE>` when that variable is set in the Cortex process and the call omitted `model` (e.g. `AIM_MODEL_GENERAL_TASK=claude-sonnet-4-6` for `subagent_type: "general_task"`). Unset, empty, an already-supplied `model`, or a `resume` call leaves the params unchanged.

An orchestrator that dispatches subagents calls `configure(subagent_mode=true)` once; from then on `transition_status`, `update_registry`, `deploy`, `migrate_data`, and `validate_data` require a stamped `agent_id`. The parent session id is refused on those object-mutating tools. Interactive sessions that never set the latch still omit `agent_id`.

- Any non-empty string that is not the parent session id is a walker (typically a Cortex child session UUID).
- `transition_status(status="begin")` records the stamped id on the object's claim, and every later write for that object must carry the same one. A write aimed at an object another agent holds is refused, naming both agents. A leftover first-send is a new child; `begin` reclaims a dead conversation's hold.
- `override_accept_case` is refused for the claim holder (the runTests walker) unless `.scai/config/plugin.yml` has `require_independent_override_accept: false`. After the fix loop, spawn one `test_case_verifier` with fresh context for the remaining failing cases on that object. Do not set `subagent_mode` for that — the latch is the autonomous orchestrator's, before dispatching walkers. Omitting `agent_id` is refused only after that latch is already on; Cortex stamps the verifier. On by default (key absent or `true`).
- `prepare_code: false` in `.scai/config/plugin.yml` (default on; set by the project owner or the run launcher, never through `configure`) turns off setup's `prepareCode` loop: after git, setup goes to `prepWorkload`, the dependency gate dbt and midway projects use. The first time setup reaches either step it records that route in `.scai/prepare-code/route`, and a later change to the key moves no project into or out of the loop; a loop started before routes were recorded counts as routed to it. `transition_status(status="reset", task="routePreparation")` forgets the route and the loop's start marker (its decisions stay), so the next walk reads the key again.
- `accept_runtests_by_verifier: true` in `.scai/config/plugin.yml` (default off; set by the project owner or the run launcher, never through `configure`) lets `finish` close an object whose latest `runTests` verdict is `accepted` without a person's Accept as is, when every non-passing case is a failed comparison whose `match_type` is `delta_mismatch`, `metrics_mismatch` or `vacuous_match` (never `error`, a schema-level type or an unknown one) that an independent `test_case_verifier` override-accepted. It needs `require_independent_override_accept` on (the default). The object is done, never passed: the `done` event carries `detail.closedBy: "verifier_policy"`, the registry carries `extensions.testing.closedByVerifierPolicy`, and the finish response lists it under `closedByVerifierPolicy`. A run with an errored, unrun or unaccepted case still refuses, as does any project without the key.
- `update_registry(patch={"dotted.path": <json>}, reason=..., objects|where=...)` and `update_registry(unit={...}, reason=...)` are reserved for a hook-stamped `cur_reconciler` or a hook-stamped `hail_mary`. `patch` bypasses the normal field and object-binding allowlists; `unit` mints a Code Unit (existing identity is returned, not duplicated). A unit minted with `inScope: false` is stamped `extensions.testDouble: true`: a test double that never blocks its dependents, unlike an object an escalation `skip` took out of scope. Both record the actor, reason, and payload in `TASK_EVENTS`. Hail-mary still must not patch an object another live walker holds.
- The parent session id is the orchestrator's, for `reset`, `escalate`, `review`, and relaying an explicit user answer from the parent Cortex conversation. It cannot directly `begin`, `finish`, stamp, `bypass`, `note`, use setup `skip`, `deploy`, or dispatch `migrate_data` / `validate_data`. Under `subagent_mode`, `status='answer'` is that parent relay or a hook-stamped `hail_mary` child; ordinary walkers are refused so their writes cannot look like a person. A person's `ANSWERED_BY_AGENT` is empty (`human: true`); a parent relay or hail_mary answer stamps its id (`human: false`). An answer resolution of `skip` removes the object from the migration (out of scope, dependents stay blocked); `skip_data`, accepted only on a `migrateData` escalation, keeps the table in scope with its structure deployed but no rows copied, stamping `extensions.taskExclusions` for its `migrateData` and `validateData` so dependents follow each gate's declared `onDependencyExcluded`; `mark_done` records the decision but stays parked until an interactive session finishes it. A `test_case_verifier` honors override-accept from an `answered` row with `human: true`.
- `$AIM_HAIL_MARY` (passthrough on this MCP server) is the parent's dispatch policy, a tri-state: unset/`off` (default), `on` (`1`/`true`/`yes` still mean on) last-ditch after ordinary paths are exhausted — not a sweep of parked objects — and `full` dispatch for any escalation. Privileges follow the hook-ledger type `hail_mary`, whatever the env. That child may answer, edit source/target, register missing units, override a disagreeing status source, bypass a step, and `finish(force=true)`. It is a walker: it occupies a dispatcher slot (`walkerRunning`) and stamps `flight`. It must not touch an object another live walker holds. In a k8s hail_mary pod, `$AIM_HAIL_MARY_OBJECTS` (read only for the pod's own `$AIM_WALKER_AGENT_ID`) names what it holds: comma-separated ids it may `begin` one at a time and owns as its own, or empty for project scope — no `begin`; it repairs through files, the registry and transitions on objects no live walker holds. Unset, it holds only its ledger-bound object. `$AIM_HAIL_MARY` is ignored for `SCAI_CALLER=aim-app`: there the app's Settings → Internal → "Hail mary" (Off / On / Full, On by default, off while autonomous mode is off) decides, for dispatch and privileges; set to Off, configure's policy line says so (`hailMaryMode: off — …`), so the parent tells the user that setting is why no hail_mary ran on an object left escalated. Board fields: `hailMaryMode`, `hailMaryRunning`, `hailMaryAgentId`. Each privileged write (and `status='hail_mary_step'`) lands in `TASK_EVENTS` as `event='hail_mary'`.
- The mode persists in `.scai/config/plugin.yml`, so a later session on the project restores it; omitting the parameter leaves it as it is. `configure(subagent_mode=false)` from the parent session (the one talking to the user) switches the project back to manual: it clears the latch in the server, removes the key from plugin.yml, deletes `.scai/config/subagent_mode` and `orchestrator_agent_id`, and records `run_mode: manual`. It is refused for a walker's stamped `agent_id`, and refused while walkers are running or claims are open, naming them, because the latch is what keeps two agents off one object mid-wave. Latching records `run_mode: autonomous` when the run mode was already answered. Sessions that never set it are unaffected — `agent_id` stays optional.
- After the latch is on, a later `configure` is attach-only: it names the caller (hook-stamped `agent_id`), `source_connection`, the Snowflake connection, and `active_bindings` (path plus inlined `source:` / `snow:` maps — the catalogs to qualify against), and announces any live job to that id. It does not bind a dashboard or rewrite other session defaults. An orchestrator attach applies and persists `wave` (or advances a finished wave); every attach validates and persists `etl_flow` when supplied. Setup answers (`run_mode`, `autonomous_max_subagents`, `sandbox_profile`) still apply, from the app only when it answers a setup card; `run_mode=manual` on a latched project is refused. The reply lists other passed settings as `Not applied:` only when they differ from current values, excluding attach keys (including `dashboard_port`, which attach does not bind). Walkers, a `test_case_verifier`, and a `sandbox_specialist` omit `agent_id`.
- `ORCHESTRATION.AGENTS` has one row per Cortex child (and the parent session id) keyed with the MCP run as `SESSION_ID`, so `TASK_EVENTS` joins. Nullable `OBJECT_ID` and `AGENT_TYPE` are filled from hub `subagent_start` / `task` PostToolUse detail (late fill via MERGE). `ORCHESTRATION.AGENT_ACTIONS` records `subagent_start`, `subagent_stop`, and MCP `tool_call` (tool name / agent_type / object_id — not prompts). Non-MCP tools such as Bash are not logged. The hub spool (`.scai/monitor`) is the live view; Snowflake is the durable log. Cortex `SubagentStart` does not carry the child prompt, so the parent's `PostToolUse` on `task` is what joins returned `agentId` to `objectId` in the prompt (and `resume` on a later send) while the walker is still `running`. `transition_status(begin)` backfills that join from the claim `where` when it is still empty. Other MCP calls (including `query_registry` `where`) do not move it; the first non-empty `object_id` wins.

### Autonomous mode (desktop app only, off by default)

**The standalone plugin never offers autonomous mode**, whatever its
environment says. It is a desktop-app surface, gated on the same
`SCAI_CALLER=aim-app` the app-only tools use, so a marketplace install driven
by the `cortex` CLI always runs a project manually.

Within the app it is behind `AIM_AUTONOMOUS`, read once at startup; set it to
`1` or `true` before launching to turn it on. While it is off:

- `chooseRunMode` asks only whether to continue to a full migration setup or
  to deploy & fix only, and `chooseAutonomousSubagentCount` is not part of
  the setup machine at all.
- `configure(run_mode="autonomous")` and `configure(subagent_mode=true)` are
  refused, so the dispatcher skill cannot start a wave a user asked for in chat.

A GUI launch does not see a shell's environment; on macOS use
`launchctl setenv AIM_AUTONOMOUS 1` before starting the app, or launch it from a
terminal that already exports it.

The desktop app drops the variable before launching anything when its own build
is a preview (`-pr`), so a value exported for a dev build does not follow the
user into a preview install — the variable lives on the machine, not in the
bundle. Running the plugin through the `cortex` CLI does not go through the app
and so is not subject to that.

### Local dashboard (opt-in)

The server can host a small read-only HTML dashboard on `127.0.0.1` (no data leaves the host). It is **off by default** — enable it one of three ways:

- **Per project (persisted):** call `configure(dashboard_port=-1)` for the default port `7878`, or `configure(dashboard_port=<port>)` for an explicit port. The chosen port is saved to `.scai/config/plugin.yml` and the dashboard auto-starts on every future MCP session for that project. To opt out later, remove `dashboard_port` from `plugin.yml`.
- **One-shot, no persistence:** set `MIGRATION_DASHBOARD_ADDR=127.0.0.1:7878` (or any `host:port`) before launching the server. The env var is checked once at startup and never written to disk.
- **Idempotent:** repeat `configure(dashboard_port=...)` calls report the existing URL instead of re-binding. Bind failures (e.g. port already in use) are surfaced in the `configure` response, so the agent can offer a different port.

### Local (no Snowflake connection needed)

| Tool | Description |
|------|-------------|
| `migration_status` | Project status. `mode="summary"` (default) returns by-type counts, stage totals, routing flags. `mode="next_objects"` pulls main and returns the next ready objects in the current wave plus leftover open claims (`object_id`, `display_name` — no `agentId` to copy). `mode="next_task"` walks one object's machine; a walker's stamped `agent_id` registers a `wait` on a `blockedOn` migrate/validate so the entry can return `waiting`. `next_objects` and `mode="my_objects_summary"` carry `solo_project: true` when no other Snowflake user holds an open claim on the project, so the skills drop teammate wording. |
| `transition_status` | Drive the per-object git+claim lifecycle and task event stamps. `status="begin"` claims; `status="finish"` merges/closes. `status="started"` records a task-level `started` TASK_EVENT for **agent** and **mcpTool** tasks — call at skill entry; finish with `status="advance"`. MCP tools also emit `mcp_tool_started` / `mcp_tool_returned` (tool span). `status="advance"` stamps outcome when the status source confirms (including stamp-free ones). Refused for shell on `started`. |
| `update_registry` | Scope flags, tags, and machine name. Not task status. |
| `query_registry` | Query the project registry with SQL-like filters |
| `list_source_databases` | The distinct source databases the registered code lives in, read from every unit (no `limit` cap): each one's bindings-file token, `source:` database, placeholder flag and unit count, plus the units with no database. The sandbox-profile skill binds from it. |
| `register_units` | Register custom (`kind=custom`) units: one unit (`custom_kind`+`name`), a list (`entries`), or investigation findings (`expected_slugs`) |
| `app_info` | Report the desktop app's installed version and last app-update-check time. **App-only** — hidden from non-app callers (`SCAI_CALLER != aim-app`), so it doesn't ship to the standalone CLI. No Snowflake connection or project needed. |

### Rule engine (need Snowflake connection)

| Tool | Description |
|------|-------------|
| `search_rules` | Find migration rules matching a SQL file (regex + Cortex semantic search + EWI scan) |
| `find_similar_rules` | Search rules by text description (Cortex semantic). `search_rules`, `find_similar_rules` and `create_rule` take `artifact_format` (`sql_object` by default, `dbt_model`, `orchestration_sql`): a rule applies only to its own format |
| `create_rule` | Create a new migration rule |
| `list_rules` | List migration rules with optional filters |
| `record_rule_application` | Record a rule application outcome |

### Deployment & data

| Tool | Description |
|------|-------------|
| `deploy` | Deploy converted objects via `scai code deploy`. Three walker calls: (1) `sandbox=true` omit `mode` = transitive closure into the sandbox (creates `AIMSBX_*` unless leftover yaml already names the pair — then no DROP/CLONE, but still deploys tables, peer functions/views/procs, and this object on source; Snowflake CREATE of this id is `mode=redeploy_object`). A setup failure that discarded the pair returns `torn_down: true` and `next_invocation` `mode=setup`; (2) `sandbox=true` `mode=redeploy_object` = this object only into a live pair; (3) omit `sandbox` = this object only onto the Snowflake common catalogs. Procedures take (1) as `createIsolatedSandbox`, publish source DDL via `deployCommonSandbox` after tests, then (3). `mode=reload_tables` resets closure table rows (testbed CSVs, or live source rows on `source_database`; wipes AIMSBX DML; refused when `testing_data_source` is unset). On `testing_data_source=source_database` setup copies the closure tables' live rows from the source catalog into the `AIMSBX_*` tables. |
| `setup_sandbox` | Shared source catalog: source DDL plus testbed load for tables only when `testing_data_source` is `testbed` or legacy `synthetic`, in local projects and when database bindings route extracted projects to an isolated source catalog. On `source_database` the live catalog already has data, so the load is skipped, and a table with no rows in the source catalog is accepted as an empty baseline and listed in `emptySourceTables`; a table an in-scope ETL unit inserts into is not probed, since it is empty until the package runs. Extracted projects without bindings preserve the connected live source without DDL or fixture loading. Existing bound objects still receive isolated fixture rows on the fixture path. `scai testbed load --where` expands along the table's declared foreign keys, not the coupling cluster: the table and its descendants are cleared and reloaded, and the parents they reference are loaded only when empty. `mode=load_only` reloads this object's isolated CSV (same FK expansion) and is refused without fixtures or for an unbound live source. Failure JSON carries `failure_class` (SQL 547 is `fixture_fk`; SQL Server 4060, a source catalog that is missing, inaccessible to the login or unavailable, is `cannot_open_database` with `database` and a `hint`; unmapped is `other`), `sample_rows`, and `next_invocation`. |
| `run_tests` | `mode="validate"` (default) runs `scai test validate`; `mode="capture"` runs `scai test capture`. Injects `--profile` / `--database-bindings` from the session pair; bound isolation only on validate when restore is set. Compact JSON: counts plus optional `captured_rows` (capture) and capped `failing`; mixed runs (success false with passed > 0) are a summary, not a CLI error. Returns `{status: "started", job_id, monitor}` at once and runs in the background (relay kind `test_run`); the result lands under `detail.result` on the terminal event and `details.result` in `job_status(details=true)`. A call on objects a live run already covers returns that `job_id` with `status: "already_running"`; one that overlaps it only partly is refused. The guard is the run records in `.scai/monitor/test-runs/`, shared by every MCP process on the project. |
| `query_source` | Run SQL against the source database via `scai query`. SELECT plus CREATE / ALTER / EXEC / DML. Cancelled after `timeout_secs` (default 300 s, max 540). When a live sandbox binding exists, mutating SQL that names a common catalog is refused (qualify `AIMSBX_*`). A speculative fixer's `${token}`s bind to its own scratch pair and its writes may land nowhere else. |
| `testbed` | Drive one Synthetic Testbed Generator phase (`phase` = bootstrap \| mine \| validate \| enrich \| compile \| generate \| release) via `scai testbed`; returns `{phase, rc, message}`. With `objectId`, mine/validate/propose-enrichments call the CLI's native per-object projection and consume `<CUR files.artifacts.path>/testbed/{unsolved,readiness,enrichment}-view.json` without overwriting project-level views. Scoped enrich reads `<CUR files.artifacts.path>/testbed/fragments/` and critic files under `<CUR files.artifacts.path>/testbed/critic/`. A scoped re-mine re-inits its table and removes its views and critic files but keeps `fragments/`: the reply names what it reset and lists the kept files as `kept_fragments`, and the next enrich re-checks them. A cross-walker lease is held only around each mutating CLI call; acquire waits up to 30s rather than failing immediately. Whole-workload calls retain `testbed/{mine,validate,enrich}/...`. The deterministic critics, envelope assembly, ledger, and quarantine loop are native Rust (`src/testbed/`) — the LLM boundary stays the on-disk `fragments/` + `verdict.json` handoff. |
| `migrate_data` | `mode="setup"` requires `where` and generates a per-`where` workflow YAML at `artifacts/data_migration/workflows/<hash>.yaml` (forwarding `where` to scai's `--where`); `where` is **not** stored on the session. Wave-level knobs persist under `data_migration:` in `plugin.yml`. The agent reviews/edits before running. `mode="run"` on SQL Server + `subagent_mode` is synchronous `scai data migrate start --direct` (one table; generates YAML from `where` when `workflow_path` is omitted). Interactive `mode="run"` takes the `workflow_path` and binds objects from that file's `tables:` list (pure dispatch against the shared orchestrator + worker). `mode="record"` checks a finished run the MCP did not dispatch (`workflow_name`), then records it as each table's attempt without reloading. |
| `validate_data` | Validate migrated data between source and Snowflake. `mode="setup"` generates workflow YAML; `mode="run"` on SQL Server + `subagent_mode` is synchronous `scai --direct`; interactive `mode="run"` executes against the shared orchestrator; `mode="revalidate"` retries failed partitions from a finished parent workflow. `mode="record"` does the same for a finished validation run. |
| `job_status` | Report long-running job state (`migrate_data` / `validate_data` runs and `run_tests`). A per-job Monitor terminal event already carries the authoritative compact result in `detail.completion`; use `job_status` for on-demand status, recovery, or deeper diagnostics. Live migrate/validate polling uses the same StatusSource `TABLE_PROGRESS` probes as the object-status knowledge base (one batched Snowflake query per job type per tick). `monitor=true` starts the background relay and returns `orchestrator_watch` (wake instructions for the parent) plus a per-job `watch_command`; `wait=true` blocks until the next wake line (the parent / omitted `agent_id` also needs `confirm=true`, otherwise a reminder is returned and the call does not block); `wake=true` re-attaches a walker to a job it already dispatched (dependents do not use this — `next_task` registers that wait); `details=true` is the only path that still shells `scai data … status` (full payload plus parsed CSV failure reports in `details.reports.files`). |
| `hub` | Orchestrator view of Cortex children **and** jobs. `mode="status"` (default) drains the agent spool and returns `agents` (`running` / `idle` / `walker_running` / `walker_idle` / `by_object`), `pending_wakes`, `jobs`, reminder intervals, and `orchestrator_watch`. `by_object` joins each claimed object to the live walker `agent_id` (the Task resume id). Live dispatcher slots are `walker_running`. Stop settles a yielded walker: a parked waiter is `harvested` (not `walker_idle`) and `completed` leaves the roster. Do not call `agent_output`. `mode="wait"` is the same blocking wait as `job_status(wait=true)` (the parent needs `confirm=true`); a walker yielding writes a wake naming the recorded orchestrator (none before one is recorded), and an assessment child yielding writes one naming the session that spawned it, so the wait returns when a slot frees. Otherwise it returns at its timeout. Walkers do not call this. |

## Building

```bash
crates/mcp-server/build-plugin.sh
```

This builds the Rust binary to `plugin/mcp-server/bin/`.

## Running

```bash
# Directly
plugin/mcp-server/bin/migration-mcp-server

# Or hosted by scai (what an MCP client launches)
scai mcp run
```

`scai mcp run` locates the binary next to the `scai` executable (or via `MIGRATION_MCP_SERVER_BIN`) and runs it with inherited stdio. Cortex plugin hooks are the same binary as one-shots (`migration-mcp-server hook <name>`); `hooks/mcp-hook.cmd` finds that sibling and execs it so PreToolUse does not start the .NET apphost. The resolved path is cached at `<cwd>/.scai/tmp/mcp-server-bin` so later hooks skip the locate. The cache also records the resolved `scai` it came from and is rebuilt when `scai` on PATH resolves elsewhere (an upgrade or relink). A hook name the server does not implement (plugin and scai on different versions) exits 0 with a note on stderr instead of denying the tool call: a guard that build cannot run is skipped rather than blocking every Bash call. SessionStart stays a plugin shell script because it installs `scai`.

## Dependencies

- Rust toolchain (for building)
- `scai` CLI on PATH — `deploy`, `query_source`, `migrate_data` (Snowflake SQL is in-process `sf_core`)
- Snowflake connection configured in `~/.snowflake/connections.toml`

## License

Copyright (c) Snowflake Inc. All rights reserved.

Licensed under the [Apache 2.0 license](https://www.apache.org/licenses/LICENSE-2.0).
