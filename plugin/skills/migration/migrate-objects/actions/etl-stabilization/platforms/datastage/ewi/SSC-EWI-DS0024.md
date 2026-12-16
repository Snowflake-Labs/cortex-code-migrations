# SSC-EWI-DS0024 — Update-Then-Insert Write Not Parsed

A target connector uses `WriteMode 4` (update then insert) with user-defined SQL. The converter could not read the `UPDATE` statement into a merge key and update columns, so it generated a plain append. An append drops the update: a re-run inserts duplicates. The `!!!RESOLVE EWI!!!` marker **breaks compilation**.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | `!!!RESOLVE EWI!!!` (compilation-breaking) |
| Breaks compilation? | **Yes** |
| Frequency | Occasional (once per such connector) |
| Common action | Turn the model into a dbt incremental `merge` from the `UPDATE` statement |

## Identification

```sql
{{ config(
    materialized='table',
    incremental_strategy='append',
    tags=['Job_FLT_Faults'],
    alias='FLDC_FLT_FAULT_04'
) }}
!!!RESOLVE EWI!!! /*** SSC-EWI-DS0024 - CONNECTOR WRITE TARGET 'Ora_FLT_FAULT' USES WRITEMODE=4 (UPDATE THEN INSERT) WITH USER-DEFINED SQL, BUT ITS UPDATE STATEMENT COULD NOT BE PARSED INTO A MERGE MATCH KEY AND UPDATED COLUMNS. THE MODEL WAS GENERATED AS A PLAIN APPEND INSTEAD, DROPPING UPDATE SEMANTICS. MANUAL REVIEW REQUIRED. ***/!!!
WITH Tf_Audit_Column_22 AS
(
   …
```

`incremental_strategy='append'` in the `config` block is the sign.

## Decision Tree

1. **Find the `UpdateStatement`** in the connector's properties (`XMLProperties` of the target stage in the `.dsx`), and the `InsertStatement` next to it.
2. **Columns in the `WHERE` of the update** are the match key (`unique_key`).
3. **Columns in the `SET`** are `merge_update_columns`.
4. **Placeholders** such as `:COL` map to the model's columns of the same name. A literal in the `SET` (`ETL_PROCESS_STS_CD='R'`) is a value the update writes that the insert may write differently: the model must output the value that fits each case.
5. **Statement not in the export?** Mark the element `needs-user`: without it the key is a guess.

The recipe is in `parallel-job-guide.md`, section "Connector Write Modes".

## Fix Patterns

### Pattern 1: Merge from the update statement

```sql
-- UPDATE FLDC_FLT_FAULT_04 SET ACFT_ID=:ACFT_ID, MAINT_EVENT_ID=:MAINT_EVENT_ID,
--   ETL_PROCESS_STS_CD='R' WHERE EQP_EVENT_ID=:EQP_EVENT_ID

-- Before (breaks compilation)
{{ config(materialized='table', incremental_strategy='append', alias='FLDC_FLT_FAULT_04') }}
!!!RESOLVE EWI!!! /*** SSC-EWI-DS0024 - … ***/!!!

-- After
{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key=['EQP_EVENT_ID'],
    merge_update_columns=['ACFT_ID', 'MAINT_EVENT_ID', 'ETL_PROCESS_STS_CD'],
    alias='FLDC_FLT_FAULT_04'
) }}
```

Keep the model body. The columns the insert statement lists must be the model's output columns. Keep the `alias` so the target table name does not change.

### Pattern 2: The insert and the update write different literals

When a column gets one value on insert and another on update (a status code or a process id), decide it per row. `is_incremental()` is true for the whole run, so it cannot tell a new key from an existing one: a branch on it alone gives every row of an incremental run the update literal, new keys included. Look the key up in the target instead:

```sql
-- UPDATE ... SET ETL_PROCESS_STS_CD='R' ...   INSERT ... VALUES(... 'N' ...)
SELECT
   src.*,
   {% if is_incremental() %}
   CASE WHEN tgt.EQP_EVENT_ID IS NULL THEN 'N' ELSE 'R' END AS ETL_PROCESS_STS_CD
   {% else %}
   'N' AS ETL_PROCESS_STS_CD
   {% endif %}
FROM src
{% if is_incremental() %}
LEFT JOIN {{ this }} AS tgt
   ON tgt.EQP_EVENT_ID = src.EQP_EVENT_ID
{% endif %}
```

Join on the same columns as `unique_key`. Keep the column in `merge_update_columns` so the update value is written on matched rows. The first run, and a full refresh, are not incremental, so every row is new and takes the insert literal. Add a comment naming both literals and where they came from.

## Key Points

- **Must** remove the marker — it breaks compilation. Change `incremental_strategy` and `unique_key`, not only the marker.
- The model must be `materialized='incremental'`. A `table` materialization rebuilds the target on every run.
- Two source rows with the same key fail a Snowflake merge. De-duplicate with `QUALIFY ROW_NUMBER()` first, ordered as DataStage applied the rows (`SSC-FDM-DS0016` in the engine catalog).
- Compare row counts after two runs: the second must not add rows.
