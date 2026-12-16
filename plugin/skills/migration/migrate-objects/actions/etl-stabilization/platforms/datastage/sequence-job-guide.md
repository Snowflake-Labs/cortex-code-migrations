# DataStage DSX Navigation Guide — Sequence Jobs

Reference for reading a DataStage `.dsx` export to extract sequence-job structure (activities, execution order, trigger conditions, parameters), and for deciding what to do with each activity the converter could not convert. For stages inside a parallel job, see `parallel-job-guide.md`.

## Contents

- DSX Structure
- Activities
- Links and Trigger Conditions
- Conversion Output Structure
- Activity Recipes
- Parameters, Variables and Secrets
- Prefer Snowflake Built-ins (Routine activities)

## DSX Structure

A `.dsx` is text, not XML. It is a stream of `BEGIN … END` blocks.

```
BEGIN HEADER                       ← exporting tool, server name, server version
END HEADER
BEGIN DSJOB                        ← one job; Identifier is the job name
   Identifier "Seq_Demo_Load"
   BEGIN DSRECORD                  ← one record per element of the job
      Identifier "ROOT"
      OLEType "CJobDefn"           ← the job itself (JobType "2" = sequence, "3" = parallel)
      JobControlCode =+=+=+=       ← BASIC code DataStage compiled the job to
      …
   END DSRECORD
   BEGIN DSRECORD                  ← an activity
      Identifier "V0S39"
      OLEType "CJSJobActivity"
      Name "Run_Customer_Load"
      InputPins "V0S39P1"
      OutputPins "V0S39P2|V0S39P3"
      BEGIN DSSUBRECORD            ← a repeating property: one parameter binding
         Name "pBatchId"
         Description "GetBatchId.Batch_Id"
      END DSSUBRECORD
      StageType "CJobActivity"
   END DSRECORD
   BEGIN DSRECORD                  ← a pin; links are pairs of pins
      Identifier "V0S39P2"
      OLEType "CJSActivityOutput"
      Partner "V0S40|V0S40P1"      ← the activity and pin this link reaches
      ConditionType "2"
      TriggerExpression "\"Executed OK\""
   END DSRECORD
END DSJOB
```

Rules that matter when reading one:

- **Identifiers are unique only inside a job.** `V0S1` names a different activity in every job. Always qualify an activity as `<job>/<identifier>`.
- **Activity records and pin records are siblings.** An activity names its pins (`InputPins`, `OutputPins`, separated by `|`); the pin records follow it in the file.
- **`Partner "V0S40|V0S40P1"`** carries two values: the target activity and the target pin.
- **A `DSSUBRECORD` is one entry of a repeating property.** Job-activity parameter bindings, user-variable definitions and stage properties are all sub-records.
- **`JobControlCode`** is generated, and often lists every user variable and where it is used (`* IdV101S6%%UserVar%%1 <= GetProcId.Process_Exec_Id`). It is a quick way to see which activity feeds which value.

## Activities

Each activity is a `DSRECORD` whose `OLEType` starts with `CJS`. `element-types.md` lists them all with their Snowflake equivalent.

| Activity (`StageType`) | Properties worth reading |
|---|---|
| `CJobActivity` | `Jobname` (the job it runs), `ExecutionType`, parameter-binding sub-records (`Name`, `Description` = the bound value) |
| `CRoutineActivity` | `CatalogueName` (for example `DSU.<Routine>`), argument sub-records, `RoutineType` |
| `CUserVarsActivity` | `Variables` sub-records: `Name` and `Description` = the expression, often `ExecuteSQL("…")` |
| `CNotificationActivity` | `Servername`, `RecipientAddress`, `SendersAddress`, `Subject`, `Body` |
| `CExecCommandActivity` | `Path`, `Parameters` |
| `CTerminatorActivity` | `TerminationType` |
| `CSequencer` | `SequencerType` (ALL or ANY) |
| `CStartLoopActivity` | `LoopType`, `NumericLoopStart`, `NumericLoopIncrement`, `NumericLoopEnd` |
| `CExceptionHandler` | no properties; it runs when an activity fails |

## Links and Trigger Conditions

A link is a pair of pins: a `CJSActivityOutput` on the source and a `CJSActivityInput` on the target, joined by `Partner`. The trigger lives on the **output** pin.

| Property | Meaning |
|---|---|
| `ConditionType` | `0` unconditional, `1` otherwise, `2` OK, `3` failed, `4` warning, `6` custom expression (`0` and `3` are inferred; confirm against `TriggerExpression`, see `element-types.md`) |
| `TriggerExpression` | the text of the condition (`"Executed OK"`, `Get_Param.v_Flag = 'Y'`, `N/A`) |
| `LinkType` (input pin) | `1` ordinary link, `4` loop link |

To find the predecessors of an activity, read its `InputPins`, then look up the pins whose `Partner` names it.

## Conversion Output Structure

A sequence job converts to a **Snowflake task graph in one `.sql` file**.

```sql
-- Root task: the job, carrying its parameters
CREATE OR REPLACE TASK public.Seq_Demo_Load
WAREHOUSE=DUMMY_WAREHOUSE
CONFIG = $${ "BatchControl": { "BatchControl.pSMTPServer": {"value": "…", "type": "VARCHAR", "is_parameter": true} } }$$
AS
BEGIN
   LET BatchControl_config VARCHAR := SYSTEM$GET_TASK_GRAPH_CONFIG('BatchControl');
   LET scope VARCHAR := 'Seq_Demo_Load';
   CALL public.ClearVariables(:scope);
   CALL public.InitVariablesFromConfig(:scope, :BatchControl_config);
END;

-- One task per activity, chained with AFTER. The suffix is the activity identifier.
CREATE OR REPLACE TASK public.seq_demo_load_v0s39
WAREHOUSE=DUMMY_WAREHOUSE
AFTER public.seq_demo_load
AS
BEGIN
   CALL public.SetRunContext();
   LET dbt_vars_json VARCHAR := public.BuildDbtVarsJsonUDF('Seq_Demo_Load');
   LET full_args VARCHAR := 'build --target dev --select tag:Job_Demo_Customer --vars ''' || dbt_vars_json || '''';
   EXECUTE DBT PROJECT public.demo_project ARGS=:full_args;
END;

-- The exception handler: a FINALIZE task that checks whether any task failed
CREATE OR REPLACE TASK public.seq_demo_load_v0s90
WAREHOUSE=DUMMY_WAREHOUSE
FINALIZE=public.seq_demo_load
AS
BEGIN
   IF (EXISTS (SELECT 1 FROM TABLE(INFORMATION_SCHEMA.TASK_HISTORY(…)) … AND STATE = 'FAILED')) THEN
      BEGIN … END;
   END IF;
END;
```

How to read it:

| In the SQL | Comes from |
|---|---|
| `public.<job>` root task and its `CONFIG` | `CJobDefn` and the parameter sets it uses |
| task `<job>_v<N>s<M>` | the activity with identifier `V<N>S<M>` |
| `AFTER <task>` | an inbound link; several `AFTER` predecessors come from a Sequencer or several inbound links |
| `EXECUTE DBT PROJECT … --select tag:<Job>` | a Job activity that runs a parallel job |
| `FINALIZE=<job>` | the exception handler |
| `RAISE sequence_aborted` | a Terminator activity |

**An unconverted activity is a task whose body is `NULL;`**, preceded by `!!!RESOLVE EWI!!! /*** SSC-EWI-DS0001 … ***/!!!` and the original record as `--` comments. The task still exists in the graph and still sits in the `AFTER` chain; only its work is missing.

The converted graph states dependency (`AFTER`) and the exception handler (`FINALIZE`). Check each trigger separately: an OK, failed, warning or custom-expression trigger (`ConditionType` other than `0`) has to be reproduced by the task body, or accepted as the default "run after every predecessor succeeded".

## Activity Recipes

For each `SSC-EWI-DS0001` marker, read the commented `DSRECORD`, then:

| Activity | Recipe |
|---|---|
| Routine | Classify it first, see [Prefer Snowflake Built-ins](#prefer-snowflake-built-ins-routine-activities). Do not translate a routine just because a marker is there. |
| UserVars | A variable computed from `ExecuteSQL("SELECT … nextval FROM DUAL")` becomes a sequence or `UUID_STRING()`, or a `SELECT … INTO :var` in the task body. Store it with `InsertControlVariable(name, scope, value, type)` (it does nothing when the row exists) and `UpdateControlVariable(name, scope, value)`, so later tasks read it with `GetControlVariableUDF(name, scope)`. A variable from a literal or a parameter becomes a control variable set at the root. |
| Notification | Prefer the task graph's error integration for failure mail. Otherwise `CALL SYSTEM$SEND_EMAIL(…)` with a notification integration. Take the subject and body from the record. Recipients and SMTP host are configuration, not code. |
| ExecCommand | Read `Path` and `Parameters`. A file copy or transfer becomes a stage operation (`PUT`, `GET`, `COPY INTO @stage`). Any other script has no Snowflake equivalent: mark `needs-user` and say what the script does. |
| Terminator | Converted to `RAISE` of a named exception. `SSC-FDM-DS0009` applies: the stop does not wait for tasks that are already running. If the marker is `SSC-EWI-DS0001`, raise the exception the same way. |
| Sequencer | `AFTER a, b` with all predecessors for ALL. ANY (run when one predecessor finished) has no direct task-graph form: use `needs-user` unless the branches are mutually exclusive. |
| Start/End loop | A loop over a numeric range or a list of values. Prefer one dbt run that receives the value list as `--vars`, or a Snowflake Scripting `FOR` loop in one task. Never one task per iteration. |
| Exception handler | Already a `FINALIZE` task. `SSC-FDM-DS0013`: it runs once, after the whole graph, and `$ERRSOURCE`, `$ERRNUMBER` and `$ERRMESSAGE` are not set. Read the failing task from `TASK_HISTORY` instead. |
| Job activity | Converted. Check `--select tag:<Job>` names the job's dbt tag, and every parameter binding reaches `--vars` (see below). |

Mark an activity you cannot resolve `needs-user` with the original record kept as comments. A `NULL;` stub with the marker removed is not a fix, unless the user confirmed the activity is redundant and the task body says which built-in replaces it.

## Parameters, Variables and Secrets

DataStage passes values four ways, and each lands somewhere different.

| DataStage | Converted to | Marker when missing |
|---|---|---|
| Parameter set field (`#BatchControl.pSMTPServer#`) | task graph `CONFIG`, then a run variable | `SSC-FDM-DS0011` when the set is not in the provided source |
| Job parameter with no declared value | empty entry under `vars:` in `dbt_project.yml` | `SSC-FDM-DS0006` |
| Parameter-set value file chosen by a Job activity | the value file's values replace the defaults | `SSC-FDM-DS0014` |
| User variable (`GetBatchId.Batch_Id`) | control variable read with `GetControlVariableUDF` | none |

A Job activity binds each of the job's parameters. A parameter set name bound to `"(As pre-defined)"` produces an `SSC-EWI-DS0005` marker: it means "use the set as defined", so remove the marker and keep the set in the task graph config. Every other binding names a value (`GetBatchId.Batch_Id`, `'literal'`, `Set.field`) that must appear in the `--vars` JSON passed to the dbt run.

**Secrets.** An export can hold `{iisenc}…` values: DataStage-encrypted passwords. Do not copy them into a task `CONFIG`, a `vars:` entry or a comment. Replace them with a Snowflake secret, a connection, or an empty value plus an `SSC-FDM-DS0006`-style note, and say so in the fix log.

## Prefer Snowflake Built-ins (Routine activities)

A DataStage **Routine activity** calls a server routine written in DataStage BASIC. Teams use them for audit and monitoring (write a row when a batch starts, when a job ends, when it fails), to fetch an id, and sometimes for real work. The converter cannot translate BASIC, so every Routine activity becomes a `NULL;` task with `SSC-EWI-DS0001`.

Do **not** start by rewriting the routine. First decide whether the activity is still needed, because Snowflake already records most of what these routines wrote by hand.

### Classify the routine

Read the routine body (under `catalogs/routines`, `OLEType "CRoutine"`, the `Source` property) and the activity's argument sub-records.

| Class | How to recognize it | What to do |
|---|---|---|
| **Observability-only** | The routine only inserts or updates rows in audit, log or process-control tables, or sends a notice. Nothing in the workload reads those rows back. | Recommend removing the activity, and give the replacement (below). Needs the user's confirmation. |
| **Control-state** | Something else depends on it: the activity's return value or an id it creates is passed on, restart logic reads its tables, or target rows carry values it produced. | Keep the behavior. Reimplement the id or state (sequence, control variable, procedure). |
| **Business logic** | It moves data, calls `ExecuteSQL` against business tables, reads or writes files, or computes a value the data needs. | Convert to a stored procedure or a dbt model. |

When unsure, treat it as control-state.

### Evidence checklist

Run every check before classifying a routine observability-only. A single hit makes it control-state.

1. **Tables it writes.** List the tables in its `ExecuteSQL(...)` calls and `INSERT`/`UPDATE` statements.
2. **Readers of those tables.** Search the whole export, converted SQL and dbt models for each table name. A job that reads it, or a model that joins it, is a reader.
3. **Return value.** Search the job for `<ActivityName>.$ReturnValue`. A reference means a later activity or trigger uses it.
4. **Ids it creates.** If a UserVars activity or a routine produces an id (`Process_Exec_Id`, `Batch_Execution_Id`) check where the id goes. When it is bound to a job parameter, search the models for that parameter: `{{ var('pProcessExecutionId') }}` in a model means the id is written into target rows.
5. **Restart or reprocess flags.** Parameters such as a restart flag, and columns such as a process-status or reprocess code on target rows, mean the audit tables drive logic.
6. **Outside readers.** Reports, SLA checks and reconciliation jobs may read the audit tables from outside the export. This cannot be found in the source: ask the user.

### Built-ins that replace observability routines

| What the routine recorded | Snowflake built-in |
|---|---|
| Batch or job start, end, duration, status | `INFORMATION_SCHEMA.TASK_HISTORY` and `SNOWFLAKE.ACCOUNT_USAGE.TASK_HISTORY`; `INFORMATION_SCHEMA.COMPLETE_TASK_GRAPHS` for one row per graph run |
| Failure and error text | the same views (`STATE`, `ERROR_MESSAGE`), and the `FINALIZE` task already in the graph |
| Per-model results and row counts | dbt run results from `EXECUTE DBT PROJECT`, and `QUERY_HISTORY` / `ACCESS_HISTORY` |
| Failure notification | the task graph error integration, or `SYSTEM$SEND_EMAIL` |
| Custom metrics or log lines | an event table with `SYSTEM$LOG` |

When recommending removal, include a replacement query for the audit question the old tables answered, for example:

```sql
SELECT name, state, scheduled_time, completed_time, error_message
FROM TABLE(INFORMATION_SCHEMA.TASK_HISTORY(
  SCHEDULED_TIME_RANGE_START => DATEADD('day', -7, CURRENT_TIMESTAMP())))
WHERE graph_run_group_id = '<run group id>'
ORDER BY scheduled_time;
```

### What to do with the answer

- **Never remove a routine on your own.** Present the evidence (tables written, readers found or not found, return-value use) and ask once per routine family, not once per activity. One answer applies to every activity that calls the same routine. Until the user answers, the element stays `needs-user`.
- **Record the outcome.** In the fix log, say the activity was replaced by a built-in and name it. Do not leave a bare deletion.
- **Remove what only fed it.** After removing a routine, drop the job-parameter bindings only that routine used (data source name, user, password, schema owner), and the `SSC-EWI-DS0005` markers on them. Do not carry its credentials forward.
- **Keep the graph shape.** Remove the task body, not the task, when later tasks are `AFTER` it. Replace the body with a comment naming the built-in that now covers it.
- **Control-state routines stay.** Rebuild only what is read: an id from a sequence, a control variable, a small procedure. Say what was dropped.

### The same question for other activities

The routine is the clearest case, but ask "does Snowflake already do this?" for these as well.

| Activity | Built-in to prefer |
|---|---|
| Notification | task graph error integration, `SYSTEM$SEND_EMAIL` |
| Sequencer (ALL) | `AFTER` with several predecessors |
| Terminator | `RAISE`, task retries, `SUSPEND_TASK_AFTER_NUM_FAILURES` |
| Exception handler | the `FINALIZE` task |
| Start/End loop | one dbt run with `--vars`, or a Scripting loop |
