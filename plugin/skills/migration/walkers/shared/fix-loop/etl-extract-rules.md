# Extract Rules from an ETL unit

`extractRules` for a validated `kind=etl` unit. Turn the fixes made to this
package's converted files into reusable rules, or decide there is nothing
new; either way `walk(action="done")`.

1. **What changed.** Read `<files.artifacts.path>/repair/attempt-*.json`. The
   changed files are the `files[]` of attempts with `action: "model"` and
   `status: "ready-for-validation"`. No such attempt → nothing to extract.
   A YAML-only fix (`action: "yaml"`) is test data, never a rule.
2. **Each file's format.** A file under a part whose `target.format` is `dbt`
   is `dbt_model`. The part file whose `target.format` is `snowflakeSQL` is
   `orchestration_sql`. Every rule from that file gets that format. A file of
   no part (test YAML, build output) → skip it.
3. **Diff.** After = the file now. Before = its previous version from
   read-only git (`git diff` / `git log -p` on the file). No history → skip
   the file. Extract only what the diff shows: an attempt's change that is no
   longer in the file was undone by a later one.
4. **Patterns.** For each distinct fix pattern another package could hit (not
   a one-off table, column or package name, or a data edit), name what changed
   and which Snowflake incompatibility it fixes:
   - Mechanical find/replace → `replacement_mode="regex"`, `match_pattern`
     (detection regex), `replacement_find`, `replacement_replace`.
   - Context-dependent → `replacement_mode="ai"`, `match_pattern`, `ai_context`
     (what to look for, how to fix, edge cases).

   `match_pattern` runs in Snowflake's `REGEXP_INSTR` with flags `is`
   (case-insensitive, `.` matches newlines) already applied: no inline flags
   such as `(?i)`/`(?is)`, no `(?:…)`, lookarounds or backreferences.
5. **Duplicates.** `find_similar_rules(query=<pattern description>, artifact_format=<format>)`,
   or `list_rules(detailed=true)` when it errors (an ETL rule's `id` starts
   with its format and `--`). A match → no new rule. Both erroring → no new
   rule: an empty `rules` beside an `error` is not "none".
6. **Create.** `create_rule(name=…, match_pattern=…, replacement_mode=…, …,
   artifact_format=<format>, examples_json='[{"before": "…", "after": "…"}]')`
   with examples taken from the actual diff. Optional: `description`,
   `category`, `priority` (default 50; lower runs first), `source_platforms`
   (JSON array string), `source_object` (this package's name). The format
   sets `object_types`: do not pass it.
   `status: "duplicate"` names the rules of this format already matching it:
   no new rule. An error saying `match_pattern` is not a valid Snowflake
   regular expression → rewrite the pattern as it says and call
   `create_rule` again.

Never edit code or deploy here. The rule tools failing →
`walk(action="done", failed="infra"|"sql", reason=…)`: the walk records the
skip and the package still finishes. A step saying it failed earlier is a re-run.
