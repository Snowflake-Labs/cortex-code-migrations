# Audit dbt quality (`auditDbtQuality`)

One dbt-quality run over every dbt project of the migration and its converted table DDL, before
deploy. `next_task` offers it once every in-scope ETL unit with a dbt part has reached it.

## Workflow

1. Call the tool once with the batch args `next_task` gave:

   ```
   dbt_quality_audit(where="id IN (...)")
   ```

   It reads its inputs from the project (registry dbt targets, table DDL, `snow:` bindings,
   `.dbt-quality.yml`), audits all projects together, checks model columns against the DDL (or the
   table a post-hook `INSERT ... SELECT ... FROM {{ this }}` loads), writes `{# SSC-...DBT... #}`
   markers above warnings, errors and deploy-blocking findings, writes the HTML and findings JSON to
   `reports/`, and stamps each unit. Do not stamp `auditDbtQuality` yourself. A walker runs the
   step's `run` (`walk_run op=dbt_quality_audit`) instead; it audits and stamps its one unit.
   Its one other input is `include_models` (default `false`): `true` embeds each model's source
   text in the HTML report, for its Source view, so sharing the report shares that source. Pass it
   only when the user approves source inclusion.
2. Read level 0 (`totals`, `rules`, `effort`). Go deeper only through
   [findings levels](../../dbt-quality/references/findings-levels.md). An unchanged estate returns
   `cached: true`.
3. Route on the unit verdict:

   | Unit verdict | Next |
   | --- | --- |
   | `completed` | Empty `repairable`: go to `deploy`. Otherwise run the reviewed flow in [repair/SKILL.md](../../dbt-quality/repair/SKILL.md) for each issue, then call `dbt_quality_audit` again with the same `where`. Only that second passing audit unlocks deploy. |
   | `failed`, error `dbtQuality` | The fix loop: error findings, or column-contract findings (`SSC-EWI-DBTCOL0002`–`0006`) on `table`/`incremental` models or a post-hook-loaded table, would break deploy or a full refresh. |
   | `failed`, error `dbtQualityInputs` | **⚠️ STOP** and tell the user: a dbt project the registry names does not exist, so no model fix helps. |

4. Tell the user every line of `gaps`, the `estateAdvisory` count (cross-project findings with no
   `project_path`; they do not block deploy), and `delta` after a second audit (`null` on a first).

`SSC-EWI-DBTINC0010` (a hook writes another table) is critical: its readers in `context.readers`
do not depend on the writer. Fix it before projects are consolidated.

## Stopping Points

- ✋ Each repair diff, as in [repair/SKILL.md](../../dbt-quality/repair/SKILL.md)
- ✋ `dbtQualityInputs` failure

## Output

The unit verdicts, gaps, `estateAdvisory`, and the post-repair `delta`.
