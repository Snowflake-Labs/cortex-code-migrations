# DataStage Element Type Reference

Quick reference for what each DataStage element does and how it maps to Snowflake. Read this when you meet an unfamiliar `OLEType` or `StageType` in a `--BEGIN DSRECORD` comment block, in `ETL.Elements.*.csv`, or in an EWI description.

Status values use the assessment's vocabulary:

- **Converted**: the converter emits working SQL; check it, do not rewrite it.
- **Partial**: SQL is emitted, but a part of it carries an EWI or FDM marker.
- **Not supported**: the converter emits a placeholder and an EWI. The original `DSRECORD` is kept as `--` comments.

## Sequence Job Activities

A sequence job converts to a Snowflake task graph: one root task, and one task per activity chained with `AFTER`. Every activity is a `DSRECORD` whose `OLEType` starts with `CJS`. Its `StageType` is the shorter name used in EWI text (for example `CRoutineActivity`).

| OLEType | StageType | What it does | Snowflake equivalent | Status | Marker |
|---|---|---|---|---|---|
| `CJSJobActivity` | `CJobActivity` | Runs a parallel or sequence job, binding job parameters | Task body `EXECUTE DBT PROJECT … ARGS='build --select tag:<Job>'` with run variables from `BuildDbtVarsJsonUDF` | Partial | `SSC-EWI-DS0005` on parameter bindings, `SSC-FDM-DS0014` for a parameter-set value file |
| `CJSSequencer` | `CSequencer` | Joins several inbound links (`SequencerType` ALL or ANY) | One task with several `AFTER` predecessors | Converted, or Not supported in some configurations | `SSC-EWI-DS0001` |
| `CJSCondition` | `CCondition` | Branches on a trigger expression | Dependency only; the branch condition is not carried by `AFTER` | Verify | none |
| `CJSRoutineActivity` | `CRoutineActivity` | Calls a server routine, often for audit rows or an id | Remove, or a stored procedure | Not supported | `SSC-EWI-DS0001` |
| `CJSUserVarsActivity` | `CUserVarsActivity` | Computes user variables, often from `ExecuteSQL(...)` or a routine | Control variable (`InsertControlVariable` and `UpdateControlVariable`) or a `SELECT … INTO` | Not supported | `SSC-EWI-DS0001` |
| `CJSMailActivity` | `CNotificationActivity` | Sends an email | `SYSTEM$SEND_EMAIL`, or a task error integration | Not supported | `SSC-EWI-DS0001` |
| `CJSExecCmdActivity` | `CExecCommandActivity` | Runs an operating-system command or script | Stage operation, stored procedure, or an external orchestrator | Not supported | `SSC-EWI-DS0001` |
| `CJSTerminatorActivity` | `CTerminatorActivity` | Stops the sequence (`TerminationType`) | `RAISE` of a named exception inside the task body | Converted, or Not supported in some configurations | `SSC-FDM-DS0009`, `SSC-EWI-DS0001` |
| `CJSExceptionHandler` | `CExceptionHandler` | Runs when any activity fails | A `FINALIZE` task that checks `TASK_HISTORY` for failed tasks | Converted | `SSC-FDM-DS0013` |
| `CJSStartLoopActivity` | `CStartLoopActivity` | Starts a numeric or list loop (`LoopType`) | Procedure loop, or `dbt --vars` fan-out | Not supported | `SSC-EWI-DS0001` |
| `CJSEndLoopActivity` | `CEndLoopActivity` | Closes the loop | Same as the start | Not supported | `SSC-EWI-DS0001` |
| `CJSActivityInput` / `CJSActivityOutput` | (pins) | Link ends. An output pin carries `ConditionType` and `TriggerExpression` | `AFTER` edges | Converted | none |
| `CParameterSet` | (parameter set) | Named group of job parameters with value files | Task graph `CONFIG` and `vars:` in `dbt_project.yml` | Converted | `SSC-FDM-DS0006`, `SSC-FDM-DS0011` |

### Trigger conditions

An output pin's `ConditionType` is the trigger of the link. Values seen in exports:

| ConditionType | Meaning | Evidence |
|---|---|---|
| `0` | Unconditional | the most common value |
| `1` | Otherwise (`TriggerExpression "N/A"`) | |
| `2` | OK (`"Executed OK"`) | |
| `3` | Failed | inferred: the remaining standard trigger |
| `4` | Warning (`"Execution finished with warnings"`) | |
| `6` | Custom expression (`TriggerExpression` holds it) | |

Treat `0` and `3` as the usual reading and confirm against the `TriggerExpression` text when a link looks wrong.

## Parallel Job Stages

A parallel job converts to a dbt project: `models/<Job>/staging` (`stg_raw__*`), `models/<Job>/intermediate` (`int_*`) and `models/<Job>/marts` (the target tables). Every stage is a `DSRECORD`; the `StageType` (also named in `StageTypeIDs`) is the one to read.

| StageType | What it does | dbt layer | Status | Marker |
|---|---|---|---|---|
| `OracleConnectorPX` (source) | Reads a table or user-defined SQL | staging (`stg_raw__*`) | Converted, or Not supported | `SSC-FDM-DS0005`, `SSC-EWI-DS0002` |
| `OracleConnectorPX` (target) | Writes with a write mode (insert, update, update-then-insert) | marts | Converted, or Partial | `SSC-FDM-DS0002`, `SSC-EWI-DS0024` |
| `CTransformerStage` | Derivations, constraints, stage variables, reject links | intermediate or marts | Converted, or Partial | `SSC-EWI-DS0005`, `DS0017`, `DS0019`, `DS0020` |
| `PxJoin` | Joins two or more inputs on keys | intermediate | Converted, or Not supported | `SSC-EWI-DS0002` |
| `PxLookup` | Looks up reference rows, with failure behavior | intermediate | Converted, or Not supported | `SSC-EWI-DS0002` |
| `PxFilter` | Row filter | intermediate | Converted | none |
| `PxCopy` | Fans a link out | intermediate | Converted | none |
| `PxFunnel` | Unions inputs | intermediate | Converted, or Not supported | `SSC-EWI-DS0003` |
| `PxRemDup` | Keeps one row per key | intermediate | Converted | `SSC-FDM-DS0007` |
| `PxSort` | Sorts; its keys order later windowed stages | intermediate | Converted | none |
| `PxAggregator` | Group-by aggregates | intermediate | Converted | none |
| `PxPivot` | Pivots rows or columns | intermediate | Partial | `SSC-EWI-DS0022` |
| `PxDataSet` | Intermediate dataset between jobs | staging or marts | Converted | none |
| `PxSequentialFile` | File source or target | staging | Converted | none |
| `PxColumnGenerator` | Adds generated columns | intermediate | Not supported | `SSC-EWI-DS0002` |
| `PxPeek` | Logs rows for debugging | none | Not supported | `SSC-EWI-DS0002` |
| `XMLStagePX` | Parses or writes XML (`Hierarchical_Data`) | intermediate | Not supported | `SSC-EWI-DS0002` |
| `JavaStagePX` | Runs a Java connector, often to extract blobs | intermediate | Not supported | `SSC-EWI-DS0002` |

## Other Elements

| Element | Meaning | Marker |
|---|---|---|
| Table definition (`TableDefinition`) | Column metadata shared across jobs | `SSC-EWI-DS0008` when not converted |
| Server routine (`CRoutine`) | BASIC code under `catalogs/routines`, called by Routine activities and by Transformer derivations | none |
| Job parameter | Value read as `#Set.param#`, `$param`, or a parameter-set field | `SSC-FDM-DS0006` when empty |
