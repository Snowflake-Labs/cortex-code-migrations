# SSC-FDM-DS0013 — Exception Handler Runs Once at the End

The DataStage exception handler of a sequence job becomes a Snowflake task graph `FINALIZE` task. A finalizer runs once, after every other task has finished. It does not run in the middle of the flow, and the DataStage reserved variables are not set.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | Inline FDM comment (not `!!!RESOLVE EWI!!!`) |
| Breaks compilation? | **No** |
| Frequency | Common (once per sequence job with an exception handler) |
| Common action | Review the handler's activities; read the error details from `TASK_HISTORY` |

## Identification

```sql
--** SSC-FDM-DS0013 - THE IBM DATASTAGE EXCEPTION HANDLER RUNS ONCE, AFTER EVERY OTHER TASK HAS FINISHED, SO A TERMINATOR ON ITS ROUTE HAS NOTHING TO STOP. $ERRSOURCE, $ERRNUMBER AND $ERRMESSAGE ARE NOT SET, AND A JOB THAT FAILED TO RUN LOOKS LIKE ONE THAT ABORTED. **
CREATE OR REPLACE TASK public.seq_demo_load_v187s35
WAREHOUSE=DUMMY_WAREHOUSE
FINALIZE=public.seq_demo_load
AS
BEGIN
   IF (EXISTS (
      SELECT 1
      FROM TABLE(INFORMATION_SCHEMA.TASK_HISTORY(ROOT_TASK_ID => SYSTEM$TASK_RUNTIME_INFO('CURRENT_ROOT_TASK_UUID'), RESULT_LIMIT => 10000))
      WHERE GRAPH_RUN_GROUP_ID = SYSTEM$TASK_RUNTIME_INFO('CURRENT_TASK_GRAPH_RUN_GROUP_ID')
      …
```

The marker is on the `FINALIZE` task. The task checks the graph's own history for a failed task before running the handler activities.

## Context

DataStage runs the exception handler when an activity fails without a trigger to catch it, and gives the activities in it `$ERRSOURCE`, `$ERRNUMBER` and `$ERRMESSAGE`. A finalizer task runs after the graph, whether it succeeded or failed. The converter wraps the handler in an `EXISTS` check on failed tasks so it runs only when something failed.

A Terminator in the handler (a common "log and abort" pattern) stops nothing, because the rest of the graph has already ended. The handler also cannot see which activity failed.

## Fix Patterns

### Pattern 1: Report the failing task from TASK_HISTORY

```sql
-- After (inside the IF EXISTS branch)
LET failed_task VARCHAR := NULL;
LET failed_error VARCHAR := NULL;
SELECT NAME, ERROR_MESSAGE INTO :failed_task, :failed_error
FROM TABLE(INFORMATION_SCHEMA.TASK_HISTORY(ROOT_TASK_ID => SYSTEM$TASK_RUNTIME_INFO('CURRENT_ROOT_TASK_UUID'), RESULT_LIMIT => 10000))
WHERE GRAPH_RUN_GROUP_ID = SYSTEM$TASK_RUNTIME_INFO('CURRENT_TASK_GRAPH_RUN_GROUP_ID')
  AND STATE = 'FAILED'
ORDER BY SCHEDULED_TIME
LIMIT 1;
```

Use these in place of `$ERRSOURCE` and `$ERRMESSAGE`. There is no `$ERRNUMBER`: use `ERROR_CODE`.

### Pattern 2: Handler only sends a notification

Drop the activity and attach the error integration to the root task instead (see `SSC-EWI-DS0001`, Pattern 3).

### Pattern 3: Handler decides whether the next run may start

If a later run must not start after a failed one, record the failure in a control variable (`UpdateControlVariable`) in the finalizer, and check it at the start of the root task.

## Key Points

- This FDM does **not** break compilation.
- The finalizer is a separate task: it does not appear in the `AFTER` chain of the main flow.
- A handler that only logs to an audit table that nothing reads may be unnecessary: classify it with the Routine checklist in `sequence-job-guide.md`.
- Do **NOT** remove the FDM comment — it documents a behavioral difference.
