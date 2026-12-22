# Fix an ETL unit

`fixCode` for a `kind=etl` unit. Its converted code is every part's
`parts[].target.path` (dbt models, orchestration SQL) under `snowflake/`; the
source is the package under `files.source`.

## Evidence

| Failed task | Evidence |
|---|---|
| `deploy` | Each failed part's error in the deploy reply's `detail` file |
| `validateEtl` | The per-table differences in the `walk_run etl_validate` reply's `detail` file |
| `auditDbtQuality` | The unit's error and column-contract findings |

## Not the code

A missing table or binding, empty or unarranged inputs, a failed `--check-env`
or a tooling fault is never a code edit. Handle it as fix-code.md §3 does for
a missing object: a dependency not `done` → `walk(action="next")` and return
`partial`; a registry or binding gap → one foreground `cur_reconciler`;
fixture rows → one foreground `sandbox_specialist`; anything else → escalate
with the error.

## By failure

| Failure | Do |
|---|---|
| A `!!!RESOLVE EWI!!!` / `SSC-EWI-SSIS0004` marker in the converted SQL (the deploy error points at it), or `ssis0004_not_migrated` | [script-tasks.md](script-tasks.md) |
| `validateEtl` failed `comparison` or `sql` | [etl-comparison.md](etl-comparison.md), in place of fix-code.md §2 to §4 |
| `deploy` failed on a dbt part (parse, compile or build), or `auditDbtQuality` failed `dbtQuality` | [dbt.md](dbt.md), in place of fix-code.md §2 to §4 |
| An AI-First unit (`files.source.path` under `source/_etl_aifirst/`), any failure that edits a model | [etl-comparison.md §3](etl-comparison.md#3-ai-first-the-layer-a-code-fix-belongs-to) first |
| Any other | fix-code.md §3: name the root cause and edit, or escalate |

## Stop

A fix that left the same failure is not tried again: escalate with both
failures and the diff. Never run `scai test etl-validate` yourself.

## Record

Every attempt, an escalation or a no-edit pass included, writes
`<files.artifacts.path>/repair/attempt-<n>.json` before `walk done` or
`escalate`. `<n>` is the next number with no file yet. A `partial` return
(waiting on a dependency) is not an attempt.

```json
{"unit": "<object_id>", "attempt": <n>, "failure_class": "<the failed task's class>",
 "classification": "<the row that matched>", "root_cause": "<one sentence>",
 "action": "none | yaml | model | return-to-convert",
 "files": [{"path": "<project-relative>", "tier": 1, "layer": "engine-defect | payload-hand-edit | model-authored | yaml",
            "lines_changed": 0}],
 "checks": [{"check": "dbt parse | dbt compile | gate_b recheck | deploy | etl-validate", "result": "pass | fail"}],
 "status": "ready-for-validation | not-applicable | needs-user | return-to-convert | failed",
 "fold_into_conversion": "<the change conversion should make, or null>",
 "defects": [{"code": "<the EWI or AIM code on the fixed lines, or null>",
              "construct": "<the source component's type>", "fold_into_conversion": "<this defect's change>"}]}
```

`ready-for-validation` ends the attempt with `walk done`. `not-applicable`
ends it as "Not the code" says; the other statuses end it with `escalate`.
`tier` is the AI-First tier, `null` for other units. `defects` has one entry
per conversion defect when a file's layer is `engine-defect` or the status is
`return-to-convert`, and is `[]` otherwise. `construct` is the type the source
names, verbatim: an SSIS component's `componentClassID` or task's
`DTS:ExecutableType` (`Microsoft.OLEDBSource`, `Microsoft.ExecuteSQLTask`), an
Informatica `TRANSFORMATION TYPE`. These entries feed the wave's engine-defect
report for the SnowConvert team. Also append one row per
changed file to `<files.artifacts.path>/repair/fix-log.md`, in the
[fix-log-format.md](../../../migrate-objects/actions/etl-stabilization/reference/templates/fix-log-format.md)
row form with its `fix-log-entry` comment.

## Push

Edit the converted files, or for a YAML-only fix
([etl-comparison.md](etl-comparison.md)) the test YAML, minimally. Push the edited
files before `walk done`. On `{ok: true}`,
`walk(action="done")`; on failure do what `fix` says.

| Need | Call |
|---|---|
| This unit into its live sandbox pair (`etl_sandbox: true`: the step carries `sandbox`; failed task is `validateEtl`) | `walk_run(op="sandbox_object")` |
| This unit onto the shared databases (failed task is `deploy`, or no live pair) | `walk_run(op="deploy")` |

A YAML-only fix, and a fix for an `auditDbtQuality` failure ([dbt.md](dbt.md)),
skips the push. The machine retries `deploy` or the audit, or after a
validation failure arranges the inputs again and re-validates. Never deploy by
hand: no `snow dbt deploy`, no `CREATE TASK` or `EXECUTE DBT PROJECT`.
