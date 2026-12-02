# Calculated members

## SSAS behaviour
`CREATE MEMBER CURRENTCUBE.[Measures].[X] AS <MDX>` in the cube's MDX script.

## Snowflake mapping
The script is split into members and each expression is classified by shape:

| Kind | Shape | Becomes |
|---|---|---|
| `alias` | one measure, optionally `SUM(...)` | derived metric |
| `arithmetic` | measures and numeric operators | derived metric |
| `safe_divide` | `IIF(d = 0, NULL, n / d)` | derived metric with a guarded divide |
| `ytd` | `YTD` / `PeriodsToDate` | YTD family ([ytd.md](ytd.md)) |
| `prior_period`, `growth` | `ParallelPeriod` | prior-period family ([parallel-period.md](parallel-period.md)) |
| `prior_ytd` | `YTD(ParallelPeriod(...))` | gap: no single-window equivalent |
| `other` | anything else | gap |

Hidden members become private metrics. Cross-fact members and KPIs are not converted. A
`NON_EMPTY_BEHAVIOR` is recorded as unverified.

## Generated objects
Metrics in the semantic YAML; gaps in `manifest.json` `gaps` for `other` and cross-fact members.

## Edge cases
- **NULL vs 0:** derived arithmetic follows SQL NULL propagation; SSAS treats an empty measure
  as 0 in `+`/`-`. Growth applies empty-as-zero explicitly.
- Named sets, SCOPE, default members are not calculated members and stay gaps.

## Code
- `scripts/ssas_semantic_view_converter/read/mdx.py`: `parse_script`, `CalcMember`.
- `scripts/ssas_semantic_view_converter/read/mdx_kinds.py`: `classify`, `classify_member`, `RULES`.
- `scripts/ssas_semantic_view_converter/compile/measures_aggregate.py`: `add_calculated`, `CALCULATED_FAMILIES` (kind -> handler), `_derived`.

## Tests
`tests/ssas/test_units.py` (`test_mdx_classification`, `test_mdx_prior_period_reads_level_and_offset`,
`test_mdx_ytd_without_hierarchy_is_noted_as_ambiguous`), `test_bank.py`
(`test_cross_fact_metrics_stay_open_gaps`), `test_package.py`.

## Parity and known deviations
Derived members matched on the reference cube within the base family.
