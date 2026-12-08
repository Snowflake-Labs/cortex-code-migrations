# Improve Coverage

`improveCoverage` for one procedure, after `runTests` passed and before `deployCommonSandbox`. On only when the run sets `AIM_COVERAGE_HELPER`. Advisory: it adds cases, never removes one, and a failure here never holds the object.

## 1. Ask what is missing

Call the step's `run` (`walk_run op=coverage`). It reads this procedure's Snowflake-side coverage from its last full validate and decides; you never read the coverage report or a percentage.

- **`done: true`** (`why`: `at_bar`, `no_branch_gaps`, `no_gain`, `max_rounds`, `no_report`, ...) → the task is recorded and the reply carries `next`. Carry on with that step.
- **`gaps`** → §2. The reply also has `round`, `yaml_path`, `out_path`, `needs_data_path` and `prompt` (every fact the specialist needs). The same `round` again means the op was called twice for one report: carry on with the specialist you already have for it, if any.

## 2. One fresh specialist

Launch one `coverage_specialist`, `run_in_background=true`, with `prompt` verbatim: the agent definition is the contract, no pasted instructions, no gaps of your own. Wait with `agent_output(agent_id=<id>, wait=true, timeout_ms=120000)`; still running when the wait returns → wait again, never `sleep`, at most 10 waits; still running after them → `walk(action="done", failed="infra", reason="coverage_specialist timed out")`. A model error (`Error: internal error`, `server_error`, `response incomplete`) → relaunch once, at once. A second one, or no `review:`, no rows and no `skipped`, → `walk(action="done", failed="infra", reason="coverage_specialist gave nothing")`.

When the prompt carries a review, it first reviews the exception handlers no test entered and the ambiguous statements, and asks the server whether that reaches the bar; only below it does it write cases. It writes `out_path` (else read it from its reply): `review:` (`submitted`, `at_bar`, `counted`, `defects`), `test_cases:` rows, `seeded:` (rows it already added to this object's sandbox, on both sides, with the snapshot refreshed), and `skipped:` gaps it found no input for. Never add or change sandbox rows yourself here, and never `walk_run sandbox` after it seeded: that reloads the CSVs and drops the rows.

`review.at_bar: true` with no rows → `walk(action="done")`: the review reached the bar. `review.defects` above 0: the server already listed them in `<project_dir>/.scai/coverage/handler-defects/<object id>.yml`; name the count in your report and go on. A defect never holds the object and is never a reason to escalate.

## 3. Add the rows

First copy `yaml_path` to `yaml_path` + `.before-coverage` (overwrite an older copy). Every exit below taken before `walk_run(op="test")` runs the new rows restores that copy over `yaml_path` first, so a later `runTests` never meets rows with no baseline. Then append its `test_cases:` rows after the existing ones in `yaml_path`, each comment prefixed `# coverage_specialist:` (its own `# coverage <node>: ...` stays after the prefix). Drop a row that repeats an existing one exactly. Every existing row stays; do not touch `steps:`, `modifies_data:` or `affected_tables:`. Add `# coverage round <round>` directly above `test_cases:` (keep earlier ones).

`skipped` entries of kind `needs_data`: append them, with this object's name, to `needs_data_path` (this object's own file: create it; one list, one entry per gap) for the next testbed run. `unreachable` ones need nothing.

No rows and nothing `seeded` → `walk(action="done")`; nothing was added to `yaml_path`, so there is nothing to restore. Rows seeded but no new case still go on to §4: existing cases may reach the branch now.

## 4. Baseline, then test

1. `walk_run(op="capture")`. Vacuous new rows are fine; a capture that fails (a new row's inputs made the source raise) → restore the copy, `walk(action="done", failed="infra", reason=<the capture error>)`.
2. `walk_run(op="test")`. Its full run writes the coverage report again.
   - **Passes** → back to §1: `walk_run(op="coverage")` decides whether another round helps.
   - **Only new rows fail** (the ones under `# coverage_specialist:`) → an AI-written case can fail for reasons that are no conversion bug: a wrong expectation, output that is not deterministic, rows a reload dropped. Keep the rows (RESULTS already scores their hashes, so removing them cannot clear the run) and launch one foreground `test_case_verifier` for those hashes, as `run-tests.md` §3 does. Every case `accepted` → `walk(action="done")`. A `rejected` one is a real conversion bug the old cases missed → `walk(action="goto", task="runTests", reason="coverage case <params_hash> fails: <error>")`.
   - **An existing case fails** → the old cases no longer pass, which is the fix loop's to take: `walk(action="goto", task="runTests", reason="case <params_hash> fails after coverage cases were added: <error>")`.

## 5. Failures

A tool here failing (the op, capture, the specialist) → restore the copy if rows were added and not yet tested, then `walk(action="done", failed="infra", reason=…)`: the walk notes the skip and the object moves on. Never escalate for coverage alone, never edit the converted SQL here, never delete or rewrite a case that has run.
