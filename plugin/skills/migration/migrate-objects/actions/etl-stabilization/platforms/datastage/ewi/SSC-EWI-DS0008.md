# SSC-EWI-DS0008 — Table Definition Not Converted

A DataStage table definition (a reusable set of column metadata) has no output of its own. The converter reports it and moves on. The column lists a job uses are already carried on the stage pins.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | Issue report entry (`ETL.Issues.csv`); it may have no inline marker in a model |
| Breaks compilation? | **No** |
| Frequency | Rare (once per table definition in the source) |
| Common action | Confirm no model needs it, then mark the element `no-fix-needed` |

## Identification

The issues report has a row like:

```
SSC-EWI-DS0008, IBM DATASTAGE TABLE DEFINITION a849_flydocs_prod.Lnk_Out IS NOT CONVERTED.
```

The name is `<project>.<definition>`. In the export, the definition is a `DSRECORD` with `OLEType "CMetaTable"` in `catalogs/table-definitions/<project>.dsx`, inside a `BEGIN DSTABLEDEFS` block. Its `Identifier` looks like `Saved\Lnk_Out\Lnk_Out`: a column set that a Designer user saved from a link, with one `DSSUBRECORD` per column.

## Decision Tree

1. **Search the converted project for the definition name.** A match in a model means a job references it by name.
2. **No match?** The definition is metadata only. Mark the element `no-fix-needed`.
3. **A model refers to it** (a column list, a schema name)? Take the columns from the definition record and write them where the model needs them (an explicit `SELECT` list, or a `columns:` entry in a `schema.yml`).

## Fix Patterns

### Pattern 1: Metadata only

No change. Record the decision:

```
element: a849_flydocs_prod.Lnk_Out    status: no-fix-needed
reason: table definition; its columns are carried by the stage pins that use it
```

### Pattern 2: A model needs the columns

```yaml
# After: models/<Job>/schema.yml
models:
  - name: stg_raw__orders
    columns:
      - name: ORDER_ID
        data_tests: [not_null]
      - name: STATUS
```

## Key Points

- This is not a compilation error. Do not create an empty model to clear it.
- Link names such as `Lnk_Out` are job links, not tables. A definition saved from a link is a column set a developer kept for reuse; the jobs that use it carry their own copy of the columns.
