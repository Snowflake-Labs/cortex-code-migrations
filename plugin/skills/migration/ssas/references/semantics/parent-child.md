# Parent-child attributes

## SSAS behaviour
A parent attribute turns a self-referencing key into a ragged hierarchy; members roll up to
their ancestors, with levels named by depth.

## Snowflake mapping
When the key, parent and name columns share one table, a recursive view computes depth, path
and level columns, and the dimension joins it on its key. `--hierarchy-levels` (default 8) sets
how many level columns are exposed.

## Generated objects
The recursive view in `deploy_all.sql`, level attributes in the semantic YAML, structural checks
in `validation.sql`.

## Edge cases
- **NULL parent:** a row whose composite parent is only partly NULL is not a root.
- **Same captions:** composite ancestors with equal captions do not merge.
- **Unary operators / custom rollups:** rollup metadata is read and blocks flattening (gap).
- **Role joined above the key**, or columns in different tables: a person gap.

## Code
`scripts/ssas_semantic_view_converter/compile/parent_child.py`: `ParentChildBuilder`, `validation_sql`, `flattened_ddl`.

## Tests
`tests/ssas/test_parent_child.py`.

## Parity and known deviations
Not present in the reference cube; pinned by tests only.
