# Year-to-date

## SSAS behaviour
`SUM(YTD([Date].[Calendar].CurrentMember), [Measures].[X])` and
`SUM|AGGREGATE(PeriodsToDate([Date].[Calendar].[Year], ...), [Measures].[X])` sum `X` over
every member of the hierarchy from the first member of the current year up to the current
member. Members without facts still exist in the dimension and carry the running total. At All,
SSAS evaluates the expression at the All member; the cube decides what that shows.

## Snowflake mapping
A semantic view cannot express "sum of all earlier siblings within the year". The converter
generates a *YTD contribution family*: each fact row is repeated once for every period member
at or after its own date in the same year, so an ordinary `SUM` over the contribution view at
any period member returns the YTD value. Anchors are ranked within each source year and
normalised so the All level does not select only the latest year. Raw fact identities and
relationship keys are kept, so slicing by other dimensions behaves like the base fact.

The year boundary comes from the hierarchy, resolved by default rules
(see [converter.md](../converter.md)):
- R1: an explicit hierarchy in the MDX keeps the existing path; its first level is the year.
- R3: when `YTD()` names only a dimension, use the one hierarchy that every other member of the
  same `DISPLAY_FOLDER` uses on that dimension, if its first level is a year. The plan records
  `hierarchy_rule: "R3"`, `semantics: "resolved"`, `all_behavior: "base_total"`.
- Otherwise the member is a gap listing the candidate hierarchies. A dimension with one hierarchy
  is not evidence on its own. A reviewed `--calculated-hierarchy` binding resolves it. Ordering must be proven from key metadata;
String/Name/attribute-ordered or unbound member shapes are diagnosed, never inferred as months.

## Generated objects
- Member and contribution views in `deploy_all.sql`, after the physical views and before the
  semantic views.
- One semantic view per family (in `manifest.json` `semantic_views`) with one named YTD metric
  at the source hierarchy levels. Base sums, counts and window definitions are not replaced.
- Proof queries in `validation.sql` (key uniqueness, orphan dates, identity checks).
- A refused plan stays an open gap in `manifest.json` `gaps`, with the builder's reason.

## Edge cases
- **NULL vs 0:** the contributed raw value follows the source measure's NullProcessing
  (see [empty-cells.md](empty-cells.md)).
- **Members without facts:** full dimension members define anchors, so empty months still
  carry the running total inside the family view. The contribution view joins each fact only to
  the members of its own year at or after its own period (an equi-join on the year keys with a
  range filter), so it holds eligible rows only; a member with no eligible fact keeps one
  value-free DOMAIN row and shows a NULL YTD.
- **Business members without eligible facts:** absent, not EMPTY. Under a business filter (a
  channel, a bridged member) a period where that member has no eligible fact returns no row, as
  the base view does. Grouped by a fact-row attribute, DOMAIN rows add one NULL group
  (`YTD_CARRIER_DEGENERATE_GROUP`).
- **Unknown / orphan dates:** facts whose date is Unknown or missing from the dimension fail
  the generated support check rather than being silently dropped.
- **All:** `all_behavior` records the convention (`base_total` or `unverified`).
- **Several date roles / hierarchies:** an omitted hierarchy does not inherit the selected
  family's anchor; same-dimension calendar coordinates that conflict are not zero cells.

## Code
- `scripts/ssas_semantic_view_converter/read/mdx_kinds.py`: `_ytd`, `_periods_to_date` classify the member.
- `scripts/ssas_semantic_view_converter/model/levels.py`: `is_level` (calendar levels by ASSL attribute `Type`, English names as fallback).
- `scripts/ssas_semantic_view_converter/compile/measures_windows.py`: `add_ytd`; `compile/ytd_binding.py`: `resolved_ytd_member` (R3), `ytd_level`; `compile/ytd_emit.py`: `_record_ytd_plan`.
- `scripts/ssas_semantic_view_converter/families/ytd_contributions.py`: `YtdContributions`, `build`; `ytd_members.py`, `ytd_contribution.py`, `ytd_m2m.py`, `ytd_proofs.py` and `ytd_metadata.py` hold the member domain, SQL, bridges, proofs and metadata.

## Tests
`tests/ssas/test_ytd_contributions.py`, `test_ytd_generated_output.py`, `test_ytd_member_domain.py`,
`test_ytd_m2m.py`, `test_ytd_period_end.py`, `test_ytd_role_context.py`, `test_ytd_hierarchy_rules.py`,
`test_ytd_open_items.py`, `test_level_types.py`, `test_periods_to_date.py`, `test_hierarchy_binding.py`.

## Parity and known deviations
On the reference cube every compared YTD cell matched (2,435 of 2,435). Still open by design:
Unknown/null/orphan processing, same-date AutoExists, coordination of independent hierarchies,
multiselect, empty-cell/type parity and backend dispatch. Accepted difference: SSAS can show a
carried YTD value in a month with no facts at the base view; a semantic view returns no row for it.
