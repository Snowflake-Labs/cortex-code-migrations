# Apply Rules to an ETL unit

Interactive `applyRules` for a `kind=etl` unit on `etl_flow: validate` (or an
AI-First unit). A walker follows `walkers/shared/fix-loop/etl-apply-rules.md`
instead. A rule applies only to files of its own `artifact_format`.

At entry:

```text
transition_status(status="started", task="applyRules", where="id = '<ETL_ID>'")
```

## Step 1: Search each part file

Read the unit's `parts[]`. Search every file with the format its part gives it:

| Part `target.format` | Files | `artifact_format` |
|---|---|---|
| `dbt` | `<target.path>/models/**/*.sql` and `<target.path>/macros/**/*.sql` (never `target/` build output) | `dbt_model` |
| `snowflakeSQL` | the file at `target.path` | `orchestration_sql` |

```text
search_rules(file_path="<project-relative file>", artifact_format="<format>")
```

A `search_rules` reply with `error` and no `rules` is a failed search, not
"nothing to apply":

```text
transition_status(status="advance", task="applyRules", outcome="failed", error="infra", where="id = '<ETL_ID>'")
```

## Step 2: Apply

An AI-First unit (`files.source.path` under `source/_etl_aifirst/`): the tier
of each `dbt_model` file decides, as
[etl-comparison.md §3](../../../walkers/shared/fix-loop/etl-comparison.md#3-ai-first-the-layer-a-code-fix-belongs-to)
says.

- A tier-1 model with a `conversion_emitter` or `conversion_ir` brief item:
  apply no rule to it (`return-to-convert` is `fixCode`'s call).
- A tier-2 or tier-3 model a rule changed: after its last rule, run the §3
  Gate B recheck on it, with `--bundle "reports/AiFirstGates/<unit>/gateB-recheck-rules"`,
  before Step 3. Keep a tier-3 model's header. A failing recheck: revert
  the model to before the rules, record `outcome="failure"` for each of its
  rules, and tell the person the undischarged obligations from `recheck.json`.

Per file, apply its rules as [SKILL.md](SKILL.md) Steps 1 onward say: ascending
`priority`, re-read the file before each rule, `regex` rules mechanically and
`ai` rules shown to the person for review. Edit only the file the rule was
matched to. After each rule that changed a file:

```text
record_rule_application(rule_id=<id>, outcome="applied", code_unit_name=<unit>, file_path=<file>)
```

Do not deploy here. `fixCode` pushes the change.

## Step 3: Advance

When every file is done, or nothing matched:

```text
transition_status(status="advance", task="applyRules", outcome="completed", where="id = '<ETL_ID>'")
```

The machine routes to `fixCode`. Follow the advance result's `skillPath`.
