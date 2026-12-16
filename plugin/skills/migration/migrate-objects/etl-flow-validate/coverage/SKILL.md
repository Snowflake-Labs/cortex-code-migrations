---
name: validate-etl-coverage
description: After a passing validate-flow ETL comparison, send the package branches no testbed row reached back to the testbed generator once, re-arrange, and revalidate.
parent_skill: migrate-objects
license: Proprietary. See License-Skills for complete terms
---

# Validate ETL Coverage

The `validateEtlCoverage` executor. A comparison can pass while a Conditional Split output, a
Lookup no-match output, an error output or a precedence constraint never ran. The testbed run
reports, per package, which branches got rows. The machine dispatches this skill only when that
report names a `not_covered` branch and no pass is recorded yet: a package without a report,
or with nothing uncovered, never reaches it. This skill asks the user nothing.

One pass per package. Whatever it achieves, advance the task `completed` once (Step 5): the
server records the pass, and the machine never dispatches it again for this unit.

## Step 1: Read the gaps

The task's status context lists them; the file is
`.scai/testbed/branch-coverage/<package>.json` (the package's file name, with or without its
extension):

```json
{"package": "LoadCustomers.dtsx",
 "branches": [{"id": "Data Flow Task/Split Region/Output:West", "kind": "conditional_split",
               "condition": "[Region] == \"W\"", "rows": 0, "status": "not_covered"}]}
```

| `status` | Do |
|---|---|
| `not_covered` | A gap: send it to the generator (Step 2). |
| `unknown` | Report it; never regenerate for it. |
| `covered` | Nothing. |

Never edit the report, the converted code or the ETL test YAML here.

## Step 2: Send the gaps to the read tables' generators

The package's read tables are its CUR table dependencies that are not sinks in the ETL test
YAML's `comparison.tables`. For each one, spawn a foreground
[`testbed_generator`](../../../../../agents/testbed_generator.md) (`run_in_background=false`,
`subagent_type="testbed_generator"`) with `objectId`, `projectDir`, `pluginDir`, the package's
source path and every gap as `branchGaps`: `[{"package", "branch", "condition"}]`, `branch`
being the report's `id`. The helper decides which conditions its table's columns can satisfy.

A helper that returns `busy` gets one more spawn after the others; `escalate`, or `busy`
again, leaves that table as it is: carry on with the rest.

## Step 3: Reset the comparison

Only when at least one helper returned `done`, and before anything is regenerated or loaded:

```text
transition_status(status="reset", task="validateEtl", where="id = '{ETL_ID}'")
```

From here the passing comparison no longer describes the inputs, so it never stands again,
whatever Step 4 achieves. No helper returned `done`: skip Steps 3 and 4; the comparison that
passed stands, since nothing was changed.

## Step 4: Regenerate and reload the changed tables

For every table whose helper returned `done`:

1. `testbed(phase="compile_generate", objectId=<table id>)`.
2. Source side: `setup_sandbox(mode="load_only", where="id = '<table id>'")`.
3. Snowflake side: `migrate_data` on the table's code unit, as the seed loaded it. Never copy
   rows by hand.
4. Read both counts; they must match and be non-zero.

Then put the sinks back the way the seed left them (`etl-flow-validate/etl-seed/SKILL.md`
Step 3): `TRUNCATE` each replace sink on Snowflake and reset its testbed source sink with
`setup_sandbox(mode="load_only", where="id = '<sink table id>'")`. A `target_prestate: source`
sink is left alone. The seed's settings are unchanged, so nothing needs the user's acceptance.

A load that fails, or counts that differ or are zero: run that side's load once more. If it
still fails, carry on and name the table, the side and the error in Step 5's `reason` and in
your report: the revalidation compares the inputs as they now are, so a partial load can never
leave the earlier pass standing.

## Step 5: Record the pass

```text
transition_status(status="advance", task="validateEtlCoverage", outcome="completed",
                  where="id = '{ETL_ID}'", reason="<tables regenerated, or why none was>")
```

The server records `extensions.testing.branchCoverage` (`passes`, the `gaps` the new rows still
miss, `unknown`) from the report as it reads now. After a Step 3 reset the response's next task
is `validateEtl`, which reads the stamp the reset cleared: follow its skill
(`migrate-etl/etl-validate/SKILL.md`) from Step 1; that run is this pass's revalidation.
Without a reset the walk goes on to `extractRules`.

Report the gaps sent, the tables regenerated, the gaps still recorded and the `unknown`
branches. Remaining gaps are not a failure: they appear on the unit and in the wave summary's
`branch_coverage_gaps`; never escalate them.
