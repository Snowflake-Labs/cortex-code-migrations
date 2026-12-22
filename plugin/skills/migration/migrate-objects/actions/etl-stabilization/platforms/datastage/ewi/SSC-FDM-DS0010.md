# SSC-FDM-DS0010 — Warning Trigger Never Fires

A DataStage trigger with the condition "Warning" runs its target when the upstream job finishes with warnings. `EXECUTE DBT PROJECT` has no "finished with warnings" outcome. The converted task runs `WHEN FALSE`, so it and every task after it are always skipped.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | Inline FDM comment (not `!!!RESOLVE EWI!!!`) |
| Breaks compilation? | **No** (but the branch never runs) |
| Frequency | Rare (once per warning trigger) |
| Common action | Decide what the warning branch did; keep it dead, merge it into the OK branch, or drive it from a result check |

## Identification

```sql
--** SSC-FDM-DS0010 - EXECUTE DBT PROJECT HAS NO FINISHED-WITH-WARNINGS OUTCOME, SO A DATASTAGE SEQUENCER WARNING TRIGGER NEVER FIRES. THE TASK RUNS WHEN FALSE, SO IT AND ITS SUCCESSORS ARE ALWAYS SKIPPED, WHILE DATASTAGE RUNS THEM WHEN THE JOB FINISHES WITH WARNINGS. **
CREATE OR REPLACE TASK public.seq_demo_load_v0s14
WAREHOUSE=DUMMY_WAREHOUSE
AFTER public.seq_demo_load_v0s10
WHEN FALSE
AS
…
```

The `WHEN FALSE` clause is the sign. In the sequence job, the trigger from the Job activity has `ConditionType "4"` (see `sequence-job-guide.md`, "Links and Trigger Conditions").

## Fix Patterns

### Pattern 1: Warning branch only notified someone

Drop it, or fold the notification into the finalizer (see `SSC-FDM-DS0013`). Keep the task with `WHEN FALSE` if the user wants to see the original flow.

### Pattern 2: Warning branch is the same work as the OK branch

DataStage often wires "OK" and "Warning" to the same next activity. Replace the dead task with an `AFTER` on the same predecessor as the OK branch, and remove `WHEN FALSE`.

### Pattern 3: Warning branch runs a different recovery

A dbt run that has errors fails the task, and a run with no errors succeeds. There is no middle state. Ask the user what "warning" meant for this job (rejected rows, truncation, a non-zero count in a log). If it can be measured, check it in the next task:

```sql
-- After: the next task decides on a count
LET rejected NUMBER := (SELECT COUNT(*) FROM public.demo_rejects);
IF (:rejected > 0) THEN
   -- warning-branch work
END IF;
```

## Key Points

- This FDM does **not** break compilation.
- A `WHEN FALSE` task is valid and silent: nothing in the run history shows it was skipped for this reason.
- Check every successor of the dead task. They are skipped too.
- Do **NOT** remove the FDM comment unless the branch was rewired.
