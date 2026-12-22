# SSC-EWI-DS0001 — Sequence Job Activity Cannot Be Converted

A DataStage sequence job activity (Routine, UserVars, Notification, ExecCommand, loop, Sequencer or Terminator) has no conversion to Snowflake Scripting. The `!!!RESOLVE EWI!!!` marker **breaks compilation**. The task still exists in the graph and still sits in the `AFTER` chain, but its body is `NULL;`. The original `DSRECORD` is kept as comments.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | `!!!RESOLVE EWI!!!` (compilation-breaking) |
| Breaks compilation? | **Yes** |
| Frequency | Very common (once per unconverted activity; Routine and UserVars dominate) |
| Common action | Classify the activity; remove it when Snowflake already covers it, otherwise rewrite the body |

## Identification

```sql
CREATE OR REPLACE TASK public.seq_demo_load_v0s36
WAREHOUSE=DUMMY_WAREHOUSE
AFTER public.seq_demo_load
AS
BEGIN
   !!!RESOLVE EWI!!! /*** SSC-EWI-DS0001 - IBM DATASTAGE SEQUENCE JOB STAGE CRoutineActivity CANNOT BE CONVERTED TO SNOWFLAKE SCRIPTING. ***/!!!
   --BEGIN DSRECORD
   --Identifier "V0S36"
   --   OLEType "CJSRoutineActivity"
   --   Name "Log_Batch_Start"
   --   CatalogueName "DSU.LogBatchStart"
   --END DSRECORD
   NULL;
END;
```

The stage type is in the marker text (`CRoutineActivity`). The activity name and its properties are in the commented record.

## Decision Tree

1. **Which activity is it?** Read the stage type in the marker.
2. **Routine (`CRoutineActivity`)?** Do not translate it yet. Classify it (observability-only, control-state or business logic) with the evidence checklist in `sequence-job-guide.md`, section "Prefer Snowflake Built-ins". Ask the user once per routine family.
3. **UserVars (`CUserVarsActivity`)?** Read each variable and its expression. Find who uses the variable (bindings of later Job activities, trigger expressions).
4. **Notification (`CNotificationActivity`)?** Replace with a Snowflake notification.
5. **ExecCommand (`CExecCommandActivity`)?** Read what the command does. File transfer or copy maps to stage operations. Anything else needs the user.
6. **Loop (`CStartLoopActivity`, `CEndLoopActivity`)?** Replace the pair with one loop construct, not one task per iteration.
7. **Sequencer (`CSequencer`) or Terminator (`CTerminatorActivity`)?** These usually convert. When the marker appears, apply the recipe in `sequence-job-guide.md`.

## Activity Reference

| Activity | Snowflake approach | Auto-fixable? |
|----------|-------------------|---------------|
| Routine, observability-only | Remove; use `TASK_HISTORY` and `COMPLETE_TASK_GRAPHS` | After user confirmation |
| Routine, control-state | Rebuild the id or state it provides | No (needs a decision) |
| Routine, business logic | Stored procedure | No |
| UserVars | Control variable (`InsertControlVariable`, `UpdateControlVariable`), sequence, `UUID_STRING()` | Partially |
| Notification | `SYSTEM$SEND_EMAIL`, or the task graph error integration | Partially |
| ExecCommand | Stage operation, procedure, or external orchestrator | No |
| Start/End loop | `--vars` fan-out, or a Scripting `FOR` loop | No |
| Sequencer | `AFTER` with several predecessors | Yes for ALL |
| Terminator | `RAISE` a named exception | Yes |

## Fix Patterns

### Pattern 1: Routine confirmed as audit only — remove, keep the task

```sql
-- Before (breaks compilation)
   !!!RESOLVE EWI!!! /*** SSC-EWI-DS0001 - IBM DATASTAGE SEQUENCE JOB STAGE CRoutineActivity CANNOT BE CONVERTED TO SNOWFLAKE SCRIPTING. ***/!!!
   --BEGIN DSRECORD
   --   Name "Log_Batch_Start"
   --   CatalogueName "DSU.LogBatchStart"
   --END DSRECORD
   NULL;

-- After (marker removed; the built-in that replaces it is named)
   -- REPLACED-BY-BUILTIN: routine DSU.LogBatchStart wrote batch start rows to an audit table
   -- that nothing reads. Run history is in INFORMATION_SCHEMA.TASK_HISTORY and
   -- INFORMATION_SCHEMA.COMPLETE_TASK_GRAPHS. Confirmed by the user.
   --BEGIN DSRECORD
   --   Name "Log_Batch_Start"
   --   CatalogueName "DSU.LogBatchStart"
   --END DSRECORD
   NULL;
```

Keep the task: later tasks may be `AFTER` it. Keep the original record as comments so the decision can be traced.

### Pattern 2: UserVars that creates an id

```sql
-- Before: ExecuteSQL("SELECT process_exec_ids.nextval FROM dual")
   !!!RESOLVE EWI!!! /*** SSC-EWI-DS0001 - IBM DATASTAGE SEQUENCE JOB STAGE CUserVarsActivity CANNOT BE CONVERTED TO SNOWFLAKE SCRIPTING. ***/!!!
   --BEGIN DSRECORD
   --   Name "GetProcId"
   --   … Name "Process_Exec_Id" …
   --END DSRECORD
   NULL;

-- After: a Snowflake sequence feeds a control variable that later tasks read
   LET process_exec_id VARCHAR := (SELECT TO_VARCHAR(public.process_exec_ids.NEXTVAL));
   CALL public.InsertControlVariable('GetProcId.Process_Exec_Id', 'Seq_Demo_Load', TO_VARIANT(:process_exec_id), 'VARCHAR');
   CALL public.UpdateControlVariable('GetProcId.Process_Exec_Id', 'Seq_Demo_Load', TO_VARIANT(:process_exec_id));
```

Create the sequence once (`CREATE SEQUENCE IF NOT EXISTS public.process_exec_ids;`). `InsertControlVariable` creates the row only if it is missing and `UpdateControlVariable` only updates, so call both. Later Job activities bind the value through `BuildDbtVarsJsonUDF('Seq_Demo_Load')`. A value that no later task uses can be dropped with the activity.

### Pattern 3: Notification

```sql
-- After
   CALL SYSTEM$SEND_EMAIL(
      'demo_email_integration',
      'data-team@example.com',
      'Seq_Demo_Load failed',
      'See TASK_HISTORY for the failing task.');
```

The recipient is configuration, not code. Prefer attaching the task graph's error integration to the root task and dropping the activity.

### Pattern 4: Cannot resolve from the export — needs-user

```sql
-- After (marker removed, decision requested)
   -- NEEDS-USER: DataStage ExecCommand ran `sftp_put.sh #pOutput#report.csv`. The script is not in
   -- the export. Decide: COPY INTO @stage / external transfer, or an external orchestrator.
   --BEGIN DSRECORD
   --   Name "Send_Report"
   --   Path "#Params.pScripts#sftp_put.sh"
   --END DSRECORD
   NULL;
```

## Key Points

- **Must** remove the `!!!RESOLVE EWI!!!` marker line — it breaks compilation. Do not remove it without one of the patterns above.
- **Keep** the task, its `AFTER` clause and the commented `DSRECORD`, unless the whole branch is removed with the user's confirmation.
- A bare `NULL;` with no comment is **not** a fix. It hides a missing step.
- Never copy credentials (`{iisenc}` values, passwords in parameters) into the replacement.
- A Routine is often the last thing to touch. Classify before translating: many are audit-only and Snowflake already records the same facts.
