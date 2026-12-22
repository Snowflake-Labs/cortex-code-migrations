# Assessment Routing and Report Reference

Read this file when the user requests one specific analysis, asks for a
nonstandard report input, or needs command invocation details. The ordinary
end-to-end path is fully defined in `SKILL.md`.

## Contents

- Analysis routing
- Script invocation
- Report command
- Readiness-only topics

## Intent Detection & Routing

| Intent | Skill or source |
|---|---|
| Business use cases, migration waves, a wave for an app, process, report or object, questions about a use case found | `business-use-cases/SKILL.md` |
| Size-based waves with a different size, prioritization patterns or mixed types | `waves-generator/SKILL.md` |
| Temporary/staging/deprecated exclusions | `object_exclusion_detection/SKILL.md` |
| Migration effort/hours | `effort-estimate/SKILL.md` |
| Migration risks/anti-patterns | `anti-patterns/SKILL.md` |
| Dynamic SQL patterns | `analyzing-sql-dynamic-patterns/SKILL.md` |
| Conversion issues, EWI report, Jira ZIP | Parent input collection, then `conversion-issues/SKILL.md` |
| SQL Server Extended Events, Teradata DBQL, Redshift SYS_QUERY_HISTORY, or Vertica query_requests discovery | Parent input collection, then `workload-insights/SKILL.md` |
| SSIS packages | `etl-assessment/SKILL.md` |
| Informatica PowerCenter | `informatica-assessment/SKILL.md` |
| IBM DataStage | `datastage-assessment/SKILL.md` |
| Source → pipeline → target → report lineage | Parent input collection, then `data-lineage/SKILL.md` |

Discovery triggers include `discovery`, `workload insights`, `query logs`,
`extended events`, `xel`, `dbql`, `SYS_QUERY_HISTORY`, `query_requests`, and
`querylogs`. It accepts SQL Server `.xel` captures, Teradata DBQL metrics `.csv`,
Redshift `SYS_QUERY_HISTORY` metrics `.csv`, or Vertica `query_requests` metrics
`.csv`; statement text is never a Teradata, Redshift, or Vertica input. With no files, route through the parent input collection so it
offers skip / existing files / later and shows the dialect-specific collection
SQL.

Power BI templates are optional Data Lineage input. Do not confuse assessment
lineage with `../powerbi-repointing/SKILL.md`, which rewrites templates after
migration.

**Data Lineage** always runs `scai assessment data-lineage`; Power BI is
optional reporting-layer input that enriches the graph.

For any requested assessment, still generate the consolidated report with
`scai assessment report`. Never hand-author `multi_report.html` or run an
individual HTML generator as the deliverable.

## Running Scripts

- Run `scai assessment waves` from the SCAI project directory.
- Run `scai assessment report` through the CLI.
- Run every Python script with:

```bash
uv run --project "<directory containing the applicable SKILL.md>" \
  python "<absolute path to script>" ...
```

For `data-lineage/scripts/query_cur_catalog.py`, that `--project` directory is
`assessment_skill_dir` from the 6.7 context block — never `project_dir`. The
helper is not a carve-out: it uses the same `uv run --project` form as staging.
The ETL DAG renderer is the same form: `--project` is `etl_assessment_skill_dir`
(the absolute `etl-assessment` directory under the plugin) and the script is
`<etl_assessment_skill_dir>/scripts/dag_renderer/render_dags.py`.

Do not create custom scripts or bash loops. Follow the selected sub-skill's
commands exactly.

## Report command

The common path is:

```bash
scai assessment report \
  --plugin-version "<plugin_version>" \
  --project-dir "<project_dir>" \
  [--ssis-json "<path>" when SSIS succeeded] \
  [--informatica-json "<path>" when Informatica succeeded: the JSON path `scai assessment etl generate` printed] \
  [--datastage-json "<path>" when DataStage succeeded: the JSON path `scai assessment etl generate` printed]
```

Leave `--output` unset so the CLI writes `assessment/report/index.html`, a zip
at `assessment/assessment-report.zip`, and a snapshot at
`assessment/reports/report_<yyyyMMdd_HHmmss>/`. The command also writes a PDF
of the index beside it (or the `-o` stem with a `.pdf` extension). It needs
Google Chrome, Microsoft Edge, or Chromium on the machine.

`<plugin_version>` is the trimmed text of the plugin's `VERSION` file. It names
the build on the report when `AIM_APP_VERSION` is unset.

Always pass `--project-dir`; its registry is required to enrich UUID-based
waves with names, categories, paths, statuses, and dependencies. The command
auto-discovers:

- `registry/`
- SnowConvert CSVs under `reports/`
- newest waves, exclusion, anti-pattern, effort, and workload-insights
  artifacts
- `assessment/json/sql_dynamic_analysis.json`
- stable `artifacts/assessment/data-lineage.json`
- newest `artifacts/assessment/etl/etl_assessment_analysis_*.json` (SSIS),
  `informatica_assessment_analysis_*.json` (Informatica) or
  `datastage_assessment_analysis_*.json` (DataStage), else the legacy
  `assessment/ssis/` or `assessment/informatica/` file of an older project

Only use explicit source flags to select nonstandard locations:

```bash
scai assessment report \
  --plugin-version "<plugin_version>" \
  --project-dir "<project_dir>" \
  --waves-json "<path>" \
  --exclusion-json "<path>" \
  --dynamic-sql-json "<path>" \
  --workload-insights-json "<path>" \
  --snowconvert-reports-dir "<path>" \
  --ssis-json "<path>" \
  --informatica-json "<path>" \
  --datastage-json "<path>" \
  --output "<path>/report/index.html"
```

An explicitly supplied source overrides discovery. A partial assessment passes
only available sources, but still passes `--project-dir`.

The workload-insights artifact may come from SQL Server Extended Events, a
Teradata DBQL metrics export, a Redshift `SYS_QUERY_HISTORY` metrics export, or
a Vertica `v_monitor.query_requests` metrics export. Statement text is never a
Teradata, Redshift, or Vertica input.

## Readiness-only topics

Data Migration & Validation and Testing have no sub-skill or separate
assessment command. Their report/dashboard sections derive from the Code Unit
Registry:

- Data migration readiness:
  `scripts/snowconvert_reports/data_migration_readiness.py`,
  `data_types_scan.py`, and `type_coverage.py`.
- Testing readiness: `scripts/snowconvert_reports/testing_readiness.py`.

Reviewed inventory SQL exists only for SQL Server and Redshift. Other dialects
receive a gather checklist; do not invent queries. ETL testing readiness ends
at stabilization; other code units end at testing.
