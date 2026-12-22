# SSC-FDM-DS0005 — Source Table Identity Comes From an Empty Job Parameter

The schema of a source table read by a database connector comes from a DataStage job parameter that had no value at conversion time. The model reads the table through a dbt `source()` whose schema is that parameter.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | Inline FDM comment (not `!!!RESOLVE EWI!!!`) |
| Breaks compilation? | **No** (the source points to a wrong schema until fixed) |
| Frequency | Common (once per staging model that reads through a parameterized source) |
| Common action | Supply the parameter value and set the source `database` and `schema` |

## Identification

```sql
--** SSC-FDM-DS0005 - IBM DATASTAGE DATABASE CONNECTOR TABLE IDENTITY PARAMETER FLYDOCSDBConn.$pFLYDOCSOwner HAS NO CONVERSION-TIME VALUE. **
SELECT
   PARENT_EVENT_ID,
   DOC_SK
FROM
   {{ source('raw_FLYDOCSDBConn__pFLYDOCSOwner', 'FLDC_ESIG_AW_01_TMP') }} AS FLDC_ESIG_AW_01_TMP
```

In `models/sources.yml`:

```yaml
  - name: raw_FLYDOCSDBConn__pFLYDOCSOwner
    schema: "{{ var('FLYDOCSDBConn.$pFLYDOCSOwner', 'FLYDOCSDBConn.$pFLYDOCSOwner') }}"
    database: YOUR_DB
```

## Decision Tree

1. **Supply the schema variable** under `vars:` (see `SSC-FDM-DS0006`).
2. **Replace `database: YOUR_DB`.** It is a placeholder. Use the Snowflake database that holds the raw tables.
3. **Do the tables exist there?** The source lists table names; compare with what was loaded into Snowflake. A name that differs in case or has a prefix needs the source entry's `identifier:`.
4. **One source for several parameters?** Each parameter makes its own source (`raw_<param>`). If two map to the same schema, they can share one.

## Fix Patterns

### Pattern 1: Supply the schema and database

```yaml
# models/sources.yml (after)
  - name: raw_FLYDOCSDBConn__pFLYDOCSOwner
    schema: "{{ var('FLYDOCSDBConn.$pFLYDOCSOwner', 'FLYDOCS') }}"
    database: FLYDOCS_DB
```

```yaml
# dbt_project.yml (after)
vars:
  FLYDOCSDBConn.$pFLYDOCSOwner: 'FLYDOCS'
```

### Pattern 2: Table names differ in Snowflake

```yaml
    tables:
      - name: FLDC_ESIG_AW_01_TMP
        identifier: FLDC_ESIG_AW_01_TMP_V2
```

## Key Points

- This FDM does **not** break compilation.
- `uv run --project {SKILL_DIR}/dbt-runtime dbt source freshness --project-dir {DBT_PROJECT_PATH} --profiles-dir ~/.dbt` or a `SELECT … LIMIT 1` per table is the quick check that each source resolves.
- Do **NOT** remove the FDM comment until the source resolves.
