# SSC-EWI-DS0002 — DataStage Stage Not Supported

The converter does not convert this parallel job stage. The model file holds the marker and the original `DSRECORD` as comments, and no `SELECT`. The `!!!RESOLVE EWI!!!` marker **breaks compilation**.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | `!!!RESOLVE EWI!!!` (compilation-breaking) |
| Breaks compilation? | **Yes** |
| Frequency | Common (once per unsupported stage; connectors with blobs, XML and Java stages dominate) |
| Common action | Read the stage type, then rewrite the model by hand with the same name and columns |

## Identification

```sql
{{ config(
    materialized='view',
    tags=['Job_Demo_Extract']
) }}
!!!RESOLVE EWI!!! /*** SSC-EWI-DS0002 - IBM DATASTAGE STAGE IS NOT SUPPORTED BY SNOWCONVERT ***/!!!
--BEGIN DSRECORD
--Identifier "V7S4"
--  OLEType "CCustomStage"
--  Name "Ext_evt_attach_blob"
--  StageType "OracleConnectorPX"
--  …
--END DSRECORD
```

The stage type is the `StageType` line in the commented record.

## Decision Tree

1. **Read `StageType`** in the record.
2. **Look it up** in `parallel-job-guide.md`, section "Unsupported Stages". It has a recipe for `PxPeek`, `PxColumnGenerator`, `OracleConnectorPX`, `XMLStagePX` and `JavaStagePX`.
3. **Read the output pins' `Columns`.** They are the contract: downstream models `ref()` this model and use these names.
4. **Not in the table?** Read the stage's properties from the record, write the equivalent query, and add a `-- (Trace: …)` comment.
5. **The export lacks what is needed** (Java code, an assembly, a custom SQL file)? Mark the element `needs-user` and say which input is missing.

## Fix Patterns

### Pattern 1: Stage with no effect on data (`PxPeek`)

```sql
-- Before
!!!RESOLVE EWI!!! /*** SSC-EWI-DS0002 - IBM DATASTAGE STAGE IS NOT SUPPORTED BY SNOWCONVERT ***/!!!
--BEGIN DSRECORD … StageType "PxPeek" … --END DSRECORD

-- After: delete the model, point its consumers at the stage's input.
-- In the consumer:
--   FROM {{ ref('int_Previous_Stage') }}   -- was ref('int_Peek_3'); PxPeek removed
```

### Pattern 2: Connector with settings the converter does not read

```sql
-- After (staging model, same name and columns as before)
{{ config(materialized='view', tags=['Job_Demo_Extract']) }}
SELECT
   EVT_ATTACH_ID,
   BLOB_ID,
   FILE_NM
FROM {{ source('demo', 'EVT_ATTACH') }}
-- (Trace: DataStage Job_Demo_Extract/Ext_evt_attach_blob → SelectStatement → same columns)
```

Take the table or query from the stage's `SelectStatement`. Replace `#Param#` values with `{{ var('Param') }}`.

## Key Points

- **Must** remove the marker — it breaks compilation. A model with only comments is not a fix.
- Never replace the stage with an empty `SELECT` or `SELECT NULL`: downstream models would run on nothing and hide the gap.
- Keep the model name and the column list. Downstream `ref()` calls depend on them.
- Keep the original `DSRECORD` comment until the replacement is checked.
