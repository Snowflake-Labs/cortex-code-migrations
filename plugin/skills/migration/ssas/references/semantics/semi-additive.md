# Semi-additive measures

## SSAS behaviour
`LastNonEmpty`, `LastChild`, `FirstNonEmpty`, `FirstChild` aggregate normally over every
dimension except time, where the value is taken from the last (or first) period in the slice.

## Snowflake mapping
Semantic-view metrics with `NON ADDITIVE BY` the time dimension, sorted ascending for
Last* and descending for First*. Snowflake refuses `NON ADDITIVE BY` through a many-to-many
path, so for every bridged attribute the converter emits a *flattened fact*: the fact joined to
`SELECT DISTINCT shared key, attribute`, with its own semantic view. The DISTINCT is at the
attribute grain because SSAS counts a fact row once per distinct attribute value.

## Generated objects
- Non-additive metrics in `semantic_views/<name>.yaml`, created by `deploy_all.sql`.
- Flattened fact views in `deploy_all.sql` and their semantic views, listed in
  `manifest.json` `flattened_views`. `--flatten-attribute` restricts them.

## Edge cases
- **NULL vs 0:** *Last/First NonEmpty* skip empty cells; *Last/First Child* do not. The metric
  follows the measure's NullProcessing ([empty-cells.md](empty-cells.md)).
- **All:** the All level takes the last/first period of the whole time range.
- **Bridged dimensions:** filter them `IS NOT NULL` in queries (see [many-to-many.md](many-to-many.md)).

## Code
- `scripts/ssas_semantic_view_converter/compile/measures_aggregate.py`: `SEMI_ADDITIVE`, `_semi_additive`, `measure_expression`.
- `scripts/ssas_semantic_view_converter/compile/flatten.py`: `FlattenBuilder`.

## Tests
`tests/ssas/test_bank.py` (`test_semi_additive_metric_gets_one_flattened_view_per_bridged_attribute`,
`test_flattened_view_deduplicates_at_the_attribute_grain`,
`test_flattened_semantic_view_keeps_non_additive_and_has_no_bridge`,
`test_flatten_attribute_limits_the_flattened_views`), `test_package.py`
(`test_time_intelligence_and_semi_additive_metrics`), `test_golden_output.py`.

## Parity and known deviations
Base measures, semi-additive ones included, matched on every compared reference cell (11,270
of 11,270). FirstNonEmpty vs FirstChild on a period with empty leading children was not
exercised by the reference cube.
