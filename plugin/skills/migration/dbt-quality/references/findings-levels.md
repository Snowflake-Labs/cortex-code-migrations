# Reading findings by level

The full report (`DbtQualityFindings.<ts>.json`, one record per line) can be huge. Never read it
whole, and never read `lint --format json` for a whole project. Both readers below read the latest
result (`.scai/dbt-quality/DbtQualityFindings.json`, or `<path>/.dbt-quality/` outside a migration
project) and never re-audit.

| Level | MCP `dbt_quality_findings` | CLI |
| --- | --- | --- |
| 0: totals, findings per rule, effort | no `target` | `scai dbt-quality findings --json` |
| 1: one rule's findings (`id`, `file`, `line`) | `target: "<rule_id>"`, optional `file`, `limit`, `offset` | `scai dbt-quality findings <rule_id> --json [--file <path>] [--limit N] [--offset N]` |
| 2: one finding with rule text and remediation | `target: "<finding_id>"` | `scai dbt-quality findings <finding_id> --json` |

- One selector per call. Page level 1 with `next_offset` (null on the last page).
- A finding ID is `<rule_id>:<12 hex>` and is stable while its code is, across markers and line shifts.
- After the project changes, the readers refuse the old result: re-audit (with approval) first.
- Quote `summary.findings_total` and `summary.tally_findings` as the number of findings:
  `summary.counts` counts entries, and a grouped portfolio entry stands for `count` findings.
  `audit --no-group` gives one entry per finding.
- For other counts, query `summary`, `remediation` (grouped by rule, ranked by impact over effort)
  and `suppressed` with `jq`, or `rg <finding_id> <file>` for one line. A bare rule code also matches
  other rules whose text names it; search `"rule_id":"<code>"` instead.
