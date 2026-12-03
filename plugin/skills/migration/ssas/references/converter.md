# SSAS Converter Reference

The skill-local package `scripts/ssas_semantic_view_converter` converts an SSAS Multidimensional
project (`.dwproj`, a project directory, a scripted `.xmla` or an `.asdatabase`) into
Snowflake views and semantic-view YAML. It is deterministic: the same cube produces the same
output, and anything it can't convert exactly becomes a gap instead of a guess. How each SSAS behaviour maps to Snowflake: [semantics/](semantics/README.md);
adding one: [extending.md](extending.md).

## Quick start

Run it from this skill directory, with no Snowflake connection needed to convert:

```bash
uv run --project "<SSAS_SKILL_DIR>" python -m ssas_semantic_view_converter convert "<project>" \
  --out ./out --name SALES --source-database RAW --source-schema DBO \
  --target-database ANALYTICS --target-schema SEMANTIC
```

Read `out/conversion_report.md` first, run `out/deploy_all.sql` then `out/validation.sql` in Snowflake,
then `validate --out ./out --snowflake-verified`. `convert --help` lists every option and the exit codes.

## Running validation.sql

Run it with `run-validation`, which needs the `execution` extra (snowflake-connector-python):

```bash
uv run --project "<SSAS_SKILL_DIR>" --extra execution python -m ssas_semantic_view_converter run-validation \
  --out ./out --connection <connections.toml name> [--parallel 8] [--warehouse WH] [--results <file>]
```

It refuses any statement that is not `SELECT`/`WITH` before connecting, runs the checks on `--parallel`
sessions (one connection each, `QUERY_TAG='ssas_validation'`), heaviest first, and writes
`out/validation_results.json`: per check the index, SQL hash, preceding comment, columns, rows,
status, elapsed ms and error. Each check is `pass`, `fail` (a column in `MUST_BE_ZERO_CHECKS` of
`model/vocabulary.py` is non-zero), `info` (only informational columns such as
`trailing_space_merges` and `row_count`) or `error` (Snowflake rejected it; the run continues).
It prints the summary and exits 0 only with no `fail` and no `error`. `validation.sql` itself is
unchanged, so `snow sql -f out/validation.sql` still runs it sequentially.

Tuning:
- On a 745-check cube, sequential execution took over 25 minutes; 8 parallel sessions took about 3 minutes.
- `--parallel` is bounded by the warehouse size and its multi-cluster settings: beyond that, queries queue.
- Each check reads its views afresh, so the cost of a check is the cost of rebuilding those views;
  the runner does not materialize them.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Done. |
| 1 | An error (unreadable input, a bad option, an invalid manifest), or `validate` found the output `blocked`. |
| 2 | `convert --fail-unless-complete` only: the conversion finished but its status is not `complete`. |

## Commands

| Command | Does |
|---|---|
| `convert <input> --out <dir> ...` | Converts the cube and writes the output directory. |
| `validate --out <dir> [--snowflake-verified]` | Recomputes the status from the manifest's `gaps` and `errors` and stamps `manifest.json`. Exit 1 when the status is `blocked`. |

`convert` options: `--source-database`, `--source-schema`, `--target-database`,
`--target-schema`, `--mapping`, `--name`, `--cube`, `--view-prefix`,
`--flatten-attribute "<Dimension>.<Attribute>"` (repeatable), `--period-key-step`,
`--calculated-hierarchy`, `--hierarchy-levels`, `--stub-tables`,
`--fail-unless-complete`. Every many-to-many dimension is bridged.

The database, schema and `--view-prefix` values must be plain identifiers (letters, digits, `_` and `$`,
not starting with a digit), whether passed or read from `--mapping`. A DSV named query must be one
`SELECT` or `WITH` query, as SSAS itself requires; any other named query stops the conversion.

The `--mapping` JSON may also carry `source_types`, which maps `DbTableName.DbColumnName` to the
relational type of the source column (for example `"DimPolicy.ExposureBase": "money"`). Member captions
are rendered from that type; see [semantics/member-captions.md](semantics/member-captions.md).

## Package layout

Packages are layered. A package imports only from the packages above it in this table; `test_layers.py` enforces it.

| Package | Holds |
|---|---|
| `model/` | Source model, options and target mapping, semantic-view document, naming, compile state and the relationship graph. |
| `tsql/` | T-SQL scalar expressions and named queries, translated to Snowflake SQL; functions are registered in `calls.py` and `tokens.py`. |
| `read/` | XMLA/project reader, DSV, cube and role readers, MDX script parsing. |
| `link/` | Physical views, dimension and attribute joins, many-to-many bridges (`bridges.py`, `bridge_keys.py`, `bridge_paths.py`), member text (`member_text.py`, `member_folds.py`, `member_checks.py`) and descriptions. |
| `families/` | YTD contribution families (`ytd_*.py`) and positional prior-period families (`period_*.py`, `periods/`), with their shared SQL helpers. |
| `compile/` | Measures, window metrics (`measures_windows.py`, `ytd_binding.py`, `ytd_emit.py`, `period_shift.py`, `period_keys.py`), parent-child, flattening, assembly, gaps, and the compiler that drives the stages. |
| `emit/` | Output directory, DDL rendering, YAML I/O. |
| `validate/` | The `validate` stamp and verification evidence. |

`python -m ssas_semantic_view_converter` runs `cli.py`.

## Output

| File | Content |
|---|---|
| `semantic_views/<name>.yaml` | The semantic model; `deploy_all.sql` renders its `CREATE SEMANTIC VIEW` from the same model. |
| `deploy_all.sql` | One script: one view per DSV table (named calculations and named queries translated from T-SQL), grain, bridge and prior-period mapping views, the YTD and prior-period family views, then every semantic view. |
| `validation.sql` | Read-only: key uniqueness, relationship orphans, row counts, metric parity and the family proofs. |
| `00_stub_tables.sql` | With `--stub-tables`: empty source tables for test schemas. |
| `conversion_report.md` | Summary counts, open gaps and every issue by severity and category. |
| `manifest.json` | The contract: status, semantic views (`name`, `fqn`, `yaml`), `gaps` and `gap_counts`, `issue_counts` and the structural `errors`, the `bridges` to review, `flattened_views`, `bridged_dimensions`, and the verification stamp. |

## Generated YTD contribution families

Normal conversion also generates member and contribution views for supported additive,
key-ordered YTD plans; `deploy_all.sql` creates them after the physical views and before the
semantic views.
Their family YAML uses one named YTD metric at the source hierarchy levels;
the original base sums, counts and window definitions are not replaced.
Full dimension members define anchors, including members without facts. Anchors
are ranked within each source year and normalized to terminal zero so All does
not select only the latest year. Raw fact identities and relationship keys stay
intact; the metric sums raw eligible contributions, not completed YTD answers.

A YTD member's hierarchy is resolved from cube evidence, with no flag:
R1, an explicit hierarchy in the MDX, keeps its path, and the year is that hierarchy's first level;
R3, when `YTD()` names only a dimension, uses the one hierarchy that every other member of its
`DISPLAY_FOLDER` uses on that dimension, provided its first level is a year. Such a member is
rewritten in memory to an explicit `PeriodsToDate` over that year. Its plan records
`hierarchy_rule: "R3"`, `semantics: "resolved"` and `all_behavior: "base_total"`. The original MDX
script is not altered. Anything else, including a dimension with only one hierarchy, conflicting
folder siblings, or no siblings, stays a gap that lists the candidate hierarchies; bind it with
`--calculated-hierarchy`. Generated family metadata remains `replacement_eligible: false` and
`live_verified: false`. Unknown/null/orphan processing, same-date AutoExists,
independent hierarchy metric coordination, multiselect, empty-cell/type parity
and backend dispatch remain exact open gaps. Helper proof queries must pass
before deployment acceptance. String/Name/attribute-ordered or unbound member
shapes are diagnosed rather than inferred as calendar months.

## Status

| Status | Meaning |
|---|---|
| `blocked` | A structural error or a `rerun` gap: fix the input or re-run with an option. |
| `needs_review` | Only `human` gaps are open, or a gap was marked `unresolvable`. |
| `complete` | No gaps left. |

`production_ready` requires `complete`, successful validation, and artifact-bound evidence in
`verification_evidence.json` for data checks, deployed object identity, numerical parity, and
security migration or an explicitly documented exclusion, so it stays false after conversion. `--snowflake-verified` alone cannot
establish production readiness. Evidence is invalidated when generated SQL or validation proof SQL
changes. Deployment evidence must cover every emitted semantic view. The converter never
attests numerical parity: compare against the source cube separately and record that review.

## Reviewed options

Use `--calculated-hierarchy 'MEMBER=DIMENSION/HIERARCHY'` only for a reviewed hierarchyless
YTD binding. `NON_EMPTY_BEHAVIOR` remains separately unverified; a folder name is not proof.
`--period-key-step DIMENSION/LEVEL=N` records a reviewed year distance in a stored period key and
emits a proof query in `validation.sql`.

## Mapping file

```json
{
  "target_database": "MIGRATED_DB",
  "target_schema": "DBO",
  "tables": {"dbo_FactSales": "FACT_SALES"},
  "target_objects": ["FACT_SALES", "DIM_DATE"],
  "target_columns": {"FACT_SALES": ["SALES_ID", "AMOUNT"]},
  "uppercase": true
}
```

`target_database` and `target_schema` locate the migrated tables the views read from; they
default `--source-database` and `--source-schema` and never move the generated views, which
always go to `--target-database`.`--target-schema`.

`tables` maps a DSV table id or physical name to the migrated table name. With
`target_objects` or `target_columns`, a source table or column missing in the target is an
error, since the views would not compile.

## When something is wrong

| You see | Likely cause | Do |
|---|---|---|
| `error: Expected one .dwproj under ...` or `... is not well-formed XML` | The path is not a project, or a file in it is damaged | Point at the project folder or its `.dwproj`, or repair the named file. |
| `error: ... has no Multidimensional cubes or dimensions (Tabular models use .bim/.tmdl)` | A Tabular model | This converter reads Multidimensional cubes only. |
| Status `blocked` with `rerun` gaps | Something the converter can resolve with an option | Re-run `convert` with the option the gap names. |
| Status `needs_review` | Only `human` gaps are open | A person reviews each gap in the report; nothing is wrong with the run. |
| `Function X(...) has no known Snowflake mapping` | A T-SQL function in a named calculation or query | Replace it in the source, or add the mapping ([extending.md](extending.md)). |
| A deployment error naming a view | A source table or column is missing in the target | Check the `--mapping` file's `tables` and `target_columns`. |
| `validate` exits 1 | The manifest is unreadable or `blocked` | Run `convert` again; do not edit the manifest. |

## Not converted

Each of these shows in `conversion_report.md` and `manifest.json` as the issue or gap named here.

| SSAS feature | What the output shows | Workaround |
|---|---|---|
| KPIs | warning `kpi` | Recreate as metrics. |
| Named sets, SCOPE assignments | warning `named_set`, `scope_assignment` | Recreate the logic in a query or view. |
| Perspectives, actions, translations | info | None needed; create a focused semantic view per perspective if wanted. |
| Writeback | warning `writeback` | Not supported by semantic views. |
| Default members | warning `default_member` | Filter explicitly in queries. |
| Unrecognised MDX statements | warning `mdx_statement` | Review the statement; convert by hand. |
| Cross-fact calculated members | gap `cross_fact_metric` | Define the metric over a joined view. |
| Aggregates beyond Sum, Count, DistinctCount, Min, Max and the semi-additive set | gap `unconverted_measure` | Recreate in SQL. |
| Roles, cell and dimension security | info | Recreate roles, grants and row access policies separately. |

## What converts

- Regular, reference (including snowflaked) and many-to-many dimensions. Every many-to-many
  dimension goes through a DISTINCT bridge on (shared key, member key), with a generated row id
  on the fact when it has no key. SSAS only returns members present in the bridge, so the
  generated instructions and `manifest.json` `bridged_dimensions` tell callers to filter those
  dimensions `IS NOT NULL`.
- Granularity above the key: a DISTINCT grain view with the attributes that depend on it.
- Member text: DataItem `Trimming` becomes `RTRIM`/`LTRIM`/`TRIM` in the semantic view. Under a
  case-insensitive collation (the DataItem's, else the dimension's, else the database's; SSAS
  treats an absent one as case-insensitive), a non-key text attribute keyed by its own caption
  column shows one spelling per member: the dimension view exposes
  `MIN(trimmed) OVER (PARTITION BY UPPER(trimmed))` under the column's name. Surrogate,
  composite, granularity and join columns are untouched. `validation.sql` checks each folded
  column with `case_collisions` (must be 0) and reports raw values that trimming folds as
  `trailing_space_merges`, information only.
- Measures: Sum, Count, DistinctCount, Min, Max; LastNonEmpty, LastChild, FirstNonEmpty and
  FirstChild as semi-additive metrics.
- Semi-additive metrics over a bridged dimension: Snowflake refuses `NON ADDITIVE BY` through a
  many-to-many path, so each bridged attribute gets a flattened fact (the fact joined to
  `SELECT DISTINCT shared key, attribute`) and its own semantic view, listed in
  `manifest.json` `flattened_views`. The DISTINCT is at the attribute grain, as SSAS counts a
  fact row once per distinct attribute value. Restrict them with `--flatten-attribute`.
- Calculated members: measure aliases, arithmetic, year-to-date (YTD families) and prior-year /
  growth (prior-period families, positional ParallelPeriod; proven encoded-key windows on the fact
  view otherwise). Missing prior measures stay NULL. Unproven ordering stays a gap.
- Parent-child attributes whose key, parent and name columns share one table: a recursive view
  of depth, path and level columns, joined from the dimension on its key. `--hierarchy-levels`
  (default 8) sets how many level columns are exposed. A role joined above the key, or columns
  that do not share one table, stays a person gap.
- Cross-fact calculated members and KPIs are not converted; they stay open gaps.
- Hidden measures and calculated members become private metrics; key columns stay out of the
  facts.

SSAS roles, cell security and dimension security are reported as info and are not gaps. A
semantic view cannot carry them. Security conversion is not implemented: the converter emits no
Snowflake roles, grants or row access policies, so recreate them separately.

Everything else is a gap or an issue in the report: other MDX, named sets, SCOPE, default
members, translations, actions, perspectives and writeback.

Accepted differences: SSAS can show a carried year-to-date value in a month with no facts;
a semantic view returns no row for that month.
