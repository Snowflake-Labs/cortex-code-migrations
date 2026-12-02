# Prior period and growth (ParallelPeriod)

## SSAS behaviour
`([Measures].[X], ParallelPeriod([Date].[Calendar].[Year], 1, [Date].[Calendar].CurrentMember))`
returns `X` at the member in the same position under the previous year's ancestor. It is
*positional*: the cousin is found by child position, not by subtracting from a key, so a
missing month or year shifts nothing. Growth members are usually `current - prior`, and SSAS
treats an empty side as 0 there. At All there is no parallel member.

## Snowflake mapping
Two routes, chosen per member:
1. **Positional prior-period family** (default when hierarchy metadata proves the order):
   member views rank each period under its year ancestor and map it to its cousin; a
   contribution view relabels each fact to the period it is the prior of. A plain `SUM` at a
   member then returns its prior value; growth is `current - prior` with empty as zero.
2. **Encoded-key window** on the fact view, only when `--period-key-step DIMENSION/LEVEL=N`
   records a reviewed key distance; a proof query is added to `validation.sql`.

Missing prior measures stay NULL. Unproven ordering stays a gap.

## Generated objects
- Prior-period member and contribution views in `deploy_all.sql`, and one semantic view per
  family in `manifest.json` `semantic_views`.
- `V_PERIOD_*_PRIOR_n` member-mapping views in `deploy_all.sql` for members without a proven key
  step, with their mapping checks in `validation.sql`.
- Year, quarter (only when the hierarchy has one) and month level metrics.

## Edge cases
- **Missing month/year:** positional, so the cousin is the member at the same position.
- **Prior-only member:** a month with prior facts but no current facts gets a row (negative growth).
- **Unknown member:** the prior of Unknown is the cousin under the last year; a visible Unknown
  member adds an Unknown prior row; current at Unknown includes null-key facts.
- **AutoExists:** a prior row outside another hierarchy's slicer is absent, as in SSAS.
- **All:** prior and growth are NULL at All; SSAS shows "NA". Recorded as a deviation.

## Code
- `scripts/ssas_semantic_view_converter/read/mdx_kinds.py`: `_prior_period`, `_growth`.
- `scripts/ssas_semantic_view_converter/compile/measures_windows.py`: `add_period_shift`; `compile/period_keys.py`: `proven_step`;
  `compile/period_shift.py`: `_shift_level`, `_growth_rule`, `_all_level_metric`.
- `scripts/ssas_semantic_view_converter/families/periods/`: `planner.py` (`PeriodPlanner`), `selection.py` (`calendar_levels`),
  `mapping.py` (`mapping_view`).
- `scripts/ssas_semantic_view_converter/families/period_domain.py`: `PeriodDomains`, `build`; `period_queries.py`, `period_tables.py` and `period_meta.py` hold its SQL, tables and proofs.

## Tests
`tests/ssas/test_prior_growth_domain.py`, `test_prior_growth_levels.py`, `test_prior_family_closure.py`,
`test_prior_cross_hierarchy_exists.py`, `test_periods.py`.

## Parity and known deviations
Reference cube: prior 2,433/2,435 and growth 2,418/2,420. The four mismatches were Calendar
prior/growth at the Unknown member (SSAS 0, target no row); the Unknown prior row was added
afterwards and is pinned by `test_unknown_member_takes_the_cousin_under_the_last_year`.
Growth "NA" at All is excluded from parity and returned as NULL.
