# SSC-FDM-DS0009 — Terminator Stop Does Not Wait for Running Tasks

A DataStage Terminator activity stops the sequence and waits for running jobs. The converted Terminator only raises an exception (`sequence_aborted`). Tasks that are running at that moment are not cancelled, and tasks that have not started keep their dependency chain.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | Inline FDM comment (not `!!!RESOLVE EWI!!!`) |
| Breaks compilation? | **No** |
| Frequency | Common (once per Terminator activity) |
| Common action | Decide whether the difference matters; usually leave as-is |

## Identification

```sql
BEGIN
   --** SSC-FDM-DS0009 - IBM DATASTAGE TERMINATOR ACTIVITY STOP REQUESTS CANCEL ONLY THE TASKS EXECUTING AT THAT MOMENT AND DO NOT WAIT FOR THEM TO FINISH. TASKS THAT ARE NOT CANCELLED KEEP RUNNING AND STILL START THEIR DEPENDENT TASKS. **
   DECLARE
      sequence_aborted EXCEPTION (-20001, 'DataStage sequence job Seq_Demo_Load aborted by Terminator activity Terminator_Activity');
   BEGIN
      RAISE sequence_aborted;
   END;
END;
```

The marker sits on the block that raises `sequence_aborted`.

## Context

In DataStage, a Terminator can send a stop request to every running job and wait until they end. In a task graph, a task that raises an exception fails its own run. Its siblings in the same graph run are not stopped. Tasks that depend on a task that failed do not start, but tasks on other branches do.

## Fix Patterns

### Pattern 1: Leave as-is (default)

When the Terminator sits at the end of a failure path (after the last task on the branch), there is nothing left to stop. Keep the marker as documentation.

### Pattern 2: The branch has parallel work that must stop

If other branches would otherwise load data after the failure, cancel them in the same block:

```sql
-- After
BEGIN
   --** SSC-FDM-DS0009 - … (kept) **
   CALL SYSTEM$USER_TASK_CANCEL_ONGOING_EXECUTIONS('public.seq_demo_load_v0s20');
   CALL SYSTEM$USER_TASK_CANCEL_ONGOING_EXECUTIONS('public.seq_demo_load_v0s21');
   DECLARE
      sequence_aborted EXCEPTION (-20001, 'DataStage sequence job Seq_Demo_Load aborted by Terminator activity Terminator_Activity');
   BEGIN
      RAISE sequence_aborted;
   END;
END;
```

List only the tasks that can run at the same time as this Terminator. Confirm the list in the activity graph (`AFTER` chain), not by guessing.

## Key Points

- This FDM does **not** break compilation.
- Do **not** cancel tasks that have not started: the call only affects executions in progress.
- Pair with `SSC-FDM-DS0013` when the Terminator sits in the exception handler path.
- Do **NOT** remove the FDM comment — it documents a behavioral difference.
