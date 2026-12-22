# Extract Rules from an ETL unit

Interactive `extractRules` for a validated `kind=etl` unit. Turn the fixes
made to this package's converted files into reusable rules, or decide there
is nothing new. A walker follows `walkers/shared/fix-loop/etl-extract-rules.md`
instead; its steps 1 to 6 are the method here too.

At entry:

```text
transition_status(status="started", task="extractRules", where="id = '<ETL_ID>'")
```

## Step 1: Find the fixes

Read `<files.artifacts.path>/repair/attempt-*.json`. The changed files are the
`files[]` of attempts with `action: "model"` and `status: "ready-for-validation"`.
No such attempt means nothing to extract: go to Step 3. A YAML-only fix
(`action: "yaml"`) is test data, never a rule.

## Step 2: Propose and create rules

For each changed file:

1. Its format: a file under a part whose `target.format` is `dbt` is
   `dbt_model`; the `snowflakeSQL` part's file is `orchestration_sql`. A file
   of no part is skipped.
2. Its diff from read-only git (`git diff` / `git log -p` on the file). No
   history means skip the file.
3. Each distinct fix pattern another package could hit (not a one-off name or
   a data edit) becomes a candidate: `regex` for a mechanical find/replace,
   `ai` for a context-dependent fix. `match_pattern` runs in Snowflake's
   `REGEXP_INSTR` with flags `is`: no inline flags, no `(?:…)`, lookarounds or
   backreferences.
4. Check duplicates with `find_similar_rules(query=<pattern description>, artifact_format=<format>)`.
   A match means no new rule.

Show the person each candidate with its before and after. For each one they
accept, call `create_rule(..., artifact_format=<format>, examples_json='[{"before": "…", "after": "…"}]')`
with examples from the actual diff. `status: "duplicate"` means no new rule.

Never edit code or deploy here.

## Step 3: Advance

```text
transition_status(status="advance", task="extractRules", outcome="completed", where="id = '<ETL_ID>'")
```

Advance this way even when nothing was extracted or the rule tools failed:
the task feeds later conversions, not this package's verdict. Tell the person
which rules could not be created and why.
