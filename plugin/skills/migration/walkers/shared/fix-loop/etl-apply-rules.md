# Apply Rules to an ETL unit

`applyRules` for a `kind=etl` unit. Apply the step's `rules`, then
`walk(action="done")`. The server already searched every part file: do not
search again. (When nothing matches it records this task itself and hands
out `fixCode`.)

Each rule names its `file` (project-relative) and its `artifact_format`:
`dbt_model` for a file of a dbt part, `orchestration_sql` for the package's
Snowflake SQL. A rule is only ever matched to a file of its own format.

No `rules` on the step means the search failed. Do not search the package
folder yourself: `walk(action="done", failed="infra", reason="rule search failed")`.

An AI-First unit (`files.source.path` under `source/_etl_aifirst/`): the tier
of each `dbt_model` file decides, as
[etl-comparison.md §3](etl-comparison.md#3-ai-first-the-layer-a-code-fix-belongs-to)
says.

- A tier-1 model with a `conversion_emitter` or `conversion_ir` brief item:
  apply no rule to it (`return-to-convert` is `fixCode`'s call).
- A tier-2 or tier-3 model a rule changed: after its last rule, run the §3
  Gate B recheck on it, with `--bundle "reports/AiFirstGates/<unit>/gateB-recheck-rules"`,
  before `walk done`. Keep a tier-3 model's header. A failing recheck: revert
  the model to before the rules, record `outcome="failure"` for each of its
  rules, and `note` the undischarged obligations from `recheck.json`.

Per file, process its rules in ascending `priority`. Re-read the file before
each rule: an earlier fix may change later matches. Write every change to
the file. Edit only the rule's `file`.

| `replacement_mode` | Apply |
|---|---|
| `regex` | Replace every `replacement_find` match with `replacement_replace`. No match (the `match_pattern` hit was already fixed) → skip. |
| `ai` | Use `ai_context` and `examples` to fix every instance of the pattern. Skip a rule whose `ai_context` does not fit this file. `note` a fix that chose among meanings. |

After each rule that changed a file:
`record_rule_application(rule_id=<id>, outcome="applied", code_unit_name=<object>, file_path=<file>)`.
When the retried task later passes, record `outcome="success"` for those rules
(valid outcomes: `applied` / `success` / `failure`).

Do not deploy here. The fix loop's `fixCode` step pushes the change
([etl.md](etl.md) "Push").
