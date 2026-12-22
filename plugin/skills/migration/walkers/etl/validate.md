# Validate ETL

Compare the package's source output with its Snowflake output.

## Run

```
walk_run(object_id="<object_id>", op="etl_validate")
```

One call. It runs `scai test etl-validate --platform <platform> --check-env`
first, then, only when every check passes, the comparison for this unit. The
comparison binds the unit's sandbox pair when the step carries one (`etl_sandbox: true`). When
the pair does not hold the package as on disk, it first pushes it there (`sandbox_object`); a failed push is the reply,
with `before`: do what its `fix` says. Then
it reads the stamp the comparison wrote (`codeStatus.validateEtlValidate`). A
completed stamp records the task and returns the next step.

Do not run `scai test etl-validate` yourself, and never re-run it to read a
result. Each run executes both pipelines again and appends to their sinks.

## Verdict

| Reply | Do |
|---|---|
| The next step | Done: `walk_run` already recorded it. |
| `failed`, `class=comparison` or `sql` | Recorded. `next` is the fix loop (`applyRules`, then `fixCode`): follow it. |
| `failed`, `class=DEPENDENT_TABLE_MISSING` or `UNRESOLVED_BINDING_TOKEN` | Recorded; nothing ran, and the code was not shown wrong. Never edit code. See below. |
| `failed`, `class=SOURCE_BUSY`, `ISOLATION_REFUSED` or `SOURCE_LAUNCH_FAILED` | Recorded; the source never ran, and the code was not shown wrong. Never edit code. Fix the cause the run names (or wait for the other validation), then `walk(action="goto", task="arrangeEtlData", reason=<what changed>)`. Still refused → `walk(action="escalate")` with the error. |
| `failed`, `class=SOURCE_UNBINDABLE` | Terminal: the launch method cannot honour the unit's bindings. Never edit code, never retry or reset. `walk(action="escalate")` with the error. |
| `failed`, `class=tooling` | Recorded. `next` names the stop: relay it. Do not edit code. |
| `failed`, `class=production_run` | The tables matched, but the Snowflake re-run failed: not validated. `walk(action="escalate")` with `details.productionRun.error` from the `detail` file. |
| `failed`, `failing_checks` | The pre-flight failed, so nothing was compared. `walk(action="escalate", cause="infra")` with the checks. |
| `failed`, the stamp is missing | Nothing was stamped (no ETL test YAML, or the registry write failed). `walk(action="escalate")` with the error. Never `walk done`. |
| `walk_run` refused the call | Do what `fix` says. |

The full output is in the reply's `detail` file. Read it for the per-table
differences; the reply carries only the end.

An SSIS source run whose error contains the package's `expected_failure.message`
is a designed outcome: the run stamps it completed. Leave it on that path.

## The environment, not the code

A missing table or binding is fixed where it lives, never in the code:

1. A table that is another unit: `walk(action="lookup", name=<table>)`. Its
   `state` is not `done` → `walk(action="escalate")` naming it; nothing here
   waits for it.
2. Absent from the registry, or a binding token left unbound → one
   foreground `cur_reconciler`. Present but empty on the side named → one
   foreground `sandbox_specialist` with the error.
3. Resolved → `walk(action="goto", task="arrangeEtlData", reason=<what changed>)`
   to arrange and validate again. Not resolved → `walk(action="escalate")` with
   the error.

## Nothing can be compared

No source-to-target pair, every sink outside Snowflake, or a package that only
launches a host process: the unit is not validated. `walk(action="escalate")`
with asks offering `unvalidated`, a person's call you never make. Never
`walk done` it.
