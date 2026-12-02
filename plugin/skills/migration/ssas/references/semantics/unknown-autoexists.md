# Unknown member, AutoExists and All

## SSAS behaviour
- **Unknown member:** facts whose key has no dimension row roll up to Unknown when the
  dimension's UnknownMember is visible.
- **AutoExists:** attributes of one dimension only combine in tuples that exist in the
  dimension, so slicing one hierarchy restricts another.
- **All:** every attribute hierarchy has an All member that aggregates everything.

## Snowflake mapping
- Unknown: base views keep facts with unmatched keys; the prior-period domain adds an Unknown
  member row when the dimension's Unknown member is visible. YTD treats Unknown/orphan dates as
  a failed support check.
- AutoExists: prior-period contributions join the role date dimension, so a row outside another
  hierarchy's slicer is absent; the slicer still restricts facts to their own date.
- All: the semantic view's ungrouped query. Prior/growth return NULL there.

## Generated objects
Unknown rows in prior-period member views; support and orphan checks in `validation.sql`.

## Edge cases
- Unknown with an empty last year and no null keys shows no value.
- An Unknown row does not change real members.
- Same-date AutoExists inside YTD families is an open gap.

## Code
`scripts/ssas_semantic_view_converter/families/period_queries.py`: `_unknown_member_row`, `_unknown_prior`, `exists_shape`;
`scripts/ssas_semantic_view_converter/families/periods/mapping.py`: `_unknown_row`;
`scripts/ssas_semantic_view_converter/families/ytd_proofs.py`: `_orphan_check`, `key_not_found`.

## Tests
`tests/ssas/test_prior_growth_domain.py`, `test_prior_cross_hierarchy_exists.py`,
`test_supported_paths.py` (`test_visible_unknown_member_adds_an_unknown_prior_row`),
`test_ytd_contributions.py` (`test_unknown_and_orphan_dates_fail_generated_support_check`),
`test_prior_growth_levels.py` (`test_all_level_is_null_and_records_na_deviation`).

## Parity and known deviations
The only reference-cube mismatches (4 cells) were prior/growth at Unknown, since addressed.
Growth "NA" at All is a documented deviation.
