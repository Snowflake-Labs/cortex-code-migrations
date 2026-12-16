# Deploy

Guide for the `deploy` task — common catalogs. The machine invokes this to
push converted SQL to the project's Snowflake database.

## Step 0: Record task start

```
transition_status(status="started", task="deploy", where="id = '<object_id>'")
```

Do this once at entry. Finish with `transition_status` after deploy succeeds or fails.

## Call the tool

Use the `deploy` MCP tool with `object_name` = `<object_name>` (or the
`invocation` from `next_task`). When several objects of the group are at
`deploy`, deploy them in one call with `where="id IN ('<id1>', '<id2>')"`
instead of one `object_name` per call; scai reports each object separately.
A Deploy group can hold an FK child next to the parent it waits on: scai
deploys a set parent first, so keep them in one call. A claimed schema and its
tables come back as two Deploy groups, schema first; run both in the same pass.
Unclaimed clean tables go through `deploy(clean_tables=true)` from the picker
([claim_objects.md](../actions/claim_objects.md#bulk-deploy)), not this guide.

The tool uses the connection and database from `configure` and deploys via `scai code deploy`.
Do **not** pass `--profile` or `--database-bindings` yourself — the tool injects them.

**`deploy` is Snowflake-only**, onto the common catalogs. Common-catalog deploy
injects `--database-bindings` from this walker's active yaml so `<%token%>`
substitutes; `-d` only when convert wrote no bindings file.

**Do NOT deploy by executing the CREATE PROCEDURE/FUNCTION SQL directly.** Always use the `deploy` tool to ensure proper tracking and consistency.

## ETL units (`kind=etl`)

Do **not** call `deploy` with `object_name` for ETL units. ETL `source.objectType` is `other`, so it does not provide the ETL deployment scope.

Use the `deploy` MCP tool with `where` = `id = '<etl_id>'` or `kind = 'etl'`.

This guide only handles the current `deploy` task. It does not select an ETL flow or advance a unit to `deploy`. Any required stabilization and ROADMAP work must already be complete.

`scai code deploy` deploys the supporting helpers, dbt project(s), and orchestration task graph. The task graph is created suspended; do not `EXECUTE TASK` here.

On the stabilize flow (the default) ETL is stabilized first and ends at `deploy`, with no seed or validation, in a deploy-only project or not. The validate flow deploys right after conversion and then seeds and validates. The unit counts as deployed only while Snowflake still holds some of what was deployed: any dbt project for a dbt part and any task for a task part, in the database the deploy record names. The check does not match the unit's own project or task names, so a database holding other units' objects passes it. A deploy record whose objects are gone reads pending, and `finish` refuses the unit until it is deployed again. A successful `deploy` stamps `cloudStatus.deployment` itself when `scai` did not.

**If an ETL deploy fails, stamp it.** The `deploy` result lists each failed part under `errors` (object, part path, Snowflake error, suggestion) and says the next step in `next_step`. Tell the user those errors, stamp `transition_status(status="advance", task="deploy", outcome="failed", error="sql", where="id = '<etl_id>'")`. On the validate flow or an AI-First unit, follow the advance result's `skillPath` (`applyRules` then `fixCode`, which retries the deploy), not `next_step`; on stabilize, stop that unit. Do not fix it in this guide. Never deploy an ETL unit by hand: no `snow dbt deploy`, no `CREATE TASK` / `EXECUTE DBT PROJECT` through `sql_execute`, no edits to `dbt_project.yml`, `profiles.yml` or the task SQL under `snowflake/**`. The pre-deploy checks below are for converted SQL objects, not ETL output.

An `errors` entry with `errorCode` `DEP0041` (validate flow only) is not a code failure: the package waits for a task of another ETL package that is not deployed, and scai created nothing of it and already recorded the failure. Do **not** stamp it (`error="sql"` would send it to code repair); report the entry and stop that unit.

## Pre-deploy file checks

Converted files may contain issues that need manual fixes before deployment:

1. Leave a leading `USE DATABASE` in the file. The tool comments it out after substituting bindings (or after `-d` when convert wrote no yaml).
2. Keep the converted qualifier (`<%token%>.dbo.X`, `TaskTracker.dbo.X`, or `schema.X`). `deploy` injects `--database-bindings` from the session's active yaml so tokens resolve at deploy time. Do **not** write the SNAP / configure database name into the file. `-d` is only used when convert wrote no bindings file.
3. **Variable binding in LANGUAGE SQL procedures:** Parameters and variables inside SQL statements (SELECT, INSERT, WHERE, etc.) must use `:param_name` syntax. SnowConvert often omits the colon prefix — always verify.
4. **Preserve original comments:** When editing or rewriting converted SQL, always retain the original source code comments (synopsis, metadata, author, archive, change log, etc.). These comments document provenance and authorship — do not strip them during conversion or fixes.
5. **A `DEFAULT` on an output argument:** Snowflake supports optional arguments (`HISTORICALPERIODS INT DEFAULT 12`) and, in `LANGUAGE SQL` procedures, output arguments (`TARGETID OUT INT`) — but not both on one argument. `TARGETID OUT INT DEFAULT NULL` fails to compile; delete the `DEFAULT` from that argument and leave the signature otherwise alone. The other arguments keep their defaults, `OUT` stays, and callers keep their calling convention — do not bundle the outputs into a `RETURNS OBJECT`, return a result set, or drop the output arguments, all of which change every call site to work around a one-token defect.

## If deployment fails

| Error | Cause | Fix |
|-------|-------|-----|
| Syntax error | Invalid SQL | A pre-deploy check above, if one matches — otherwise `transition_status(outcome='failed', error='sql')` and let the fix loop take it |
| `Unresolved EWI marker(s): …` | SnowConvert left `!!!RESOLVE EWI!!!` where it could not convert; scai sent nothing | `transition_status(outcome='failed', error='sql')`: the fix loop resolves the named EWI lines |
| `unexpected 'DEFAULT'` | An output argument carries a default | Pre-deploy check 5 — delete that argument's `DEFAULT`, nothing else |
| Unknown function `<name>` | Missing or non-bindable dependency | If that object's SQL/CUR has no `<%token%>`, spawn `cur_reconciler`; otherwise deploy that function first |
| Object does not exist | Missing table/view | Deploy or check schema |
| Schema does not exist | Missing schema | `CREATE SCHEMA IF NOT EXISTS <schema>` |
| `Error [XXXXXXX]: ...` | Planner error | Try to fix the SQL and redeploy; if the error persists, do **not** use `sql_execute` — leave the task unstamped if a known dependency is not ready (the walk will show `blockedOn`), or `error='sql'` / escalate if a person must register or stub a missing object |

1. **Read the error message** — identify the line/issue.
2. **Look for EWI comments** — SnowConvert comments (`--** SSC-`) near the error indicate unconverted constructs.
3. **Fix it only when it is one of the pre-deploy checks above** — those are known, bounded edits. Make the minimal change and redeploy.
4. **Otherwise stamp `outcome='failed', error='sql'`** — `applyRules` → `fixCode` owns converted-SQL defects, carries the diagnosis guidance, and turns the fix into a rule other objects reuse. Rewriting the object here skips all three, and a redeploy loop on a real conversion defect churns the file instead of fixing it.

## File-update rule

When you make code changes, you **MUST** edit the SQL file in `snowflake/` — do NOT just deploy directly to Snowflake. If you only deploy without updating the file, your changes will be **overwritten** the next time someone deploys from the repository.

Workflow:
1. Edit the file in `snowflake/`
2. Deploy using `deploy` with `where`: `object_id IN (<your_object_ids>)`. For ETL, use the `id` or `kind` selector above.

## After deployment

A response with `nothingDeployed: true` created nothing, even with `failed: 0`:
tell the user its `reason` and `errors`, and never report it as deployed.

Confirm the deploy status source (`remoteDeploymentInfo` / `cloudStatus.deployment` as
appropriate), then stamp so `TASK_EVENTS` get an `advanced` row:

- **Succeeded** → `transition_status(status="advance", task="deploy", outcome="completed", where="id = '<object_id>'")` (or `id IN (...)` for every object that deployed)
- **Failed** with anything the pre-deploy checks do not cover → `transition_status(status="advance", task="deploy", outcome="failed", error="<sql|infra>", where="id = '<object_id>'")`
- **Failed only because a parent in the same call failed** (its error names that parent as missing) → leave the child unstamped; scai keeps going past a failure, and the child deploys again with or after its parent

If completed advance refuses (`does not confirm completion`), wait for the
status source and retry — do not leave success to `next_task` alone. See
[Advancing and reporting](../SKILL.md#advancing-and-reporting).
