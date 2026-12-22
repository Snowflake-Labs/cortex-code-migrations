# SSC-FDM-DS0002 — Target Location Comes From an Empty Job Parameter

The schema (or table) of a target connector is read from a DataStage job parameter that had no value at conversion time. The model's `config(schema=…)` holds the parameter name as its default, so the target lands in a schema that is not the intended one.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | Inline FDM comment (not `!!!RESOLVE EWI!!!`) |
| Breaks compilation? | **No** (the target location is wrong until fixed) |
| Frequency | Common (once per target connector that uses a parameter) |
| Common action | Supply the parameter value, then check the generated schema |

## Identification

```sql
{{ config(
    materialized='table',
    schema=var('FLYDOCSDBConn__pFLYDOCSUserName', 'FLYDOCSDBConn.$pFLYDOCSUserName'),
    alias='FLDC_ARFRM_HT_INV_EVENT_09'
) }}
--** SSC-FDM-DS0002 - THE TARGET 'Ora_fldc_arfrm_ht_inv_event_09' SCHEMA RESOLVES FROM DATASTAGE JOB PARAMETER 'FLYDOCSDBConn.$pFLYDOCSUserName', WHICH HAS NO DECLARED VALUE AT CONVERSION TIME. VERIFY THE GENERATED LOCATION BEFORE RUNNING. **
```

The `schema=var(…)` default is the parameter name. dbt then uses the name as the schema, prefixed with the target schema.

## Decision Tree

1. **Which key does the model read?** Compare the `var('…')` key in the model's `config` with the keys under `vars:` in `dbt_project.yml`. The converter may declare `FLYDOCSDBConn.$pFLYDOCSUserName` while the `config` reads `FLYDOCSDBConn__pFLYDOCSUserName`. A key that is not declared makes the model use its default. Supply the key the model reads (see `SSC-FDM-DS0006` for the values).
2. **What does the parameter mean?** A user name used as a schema (`$pFLYDOCSUserName`) is a schema choice. Ask which Snowflake schema holds the table.
3. **Did the project use `generate_schema_name`?** The default dbt macro joins the target schema and the custom schema (`<target>_<custom>`). Check `macros/` for an override so the schema is exactly what the user wants.
4. **Do `sources.yml` and the `config` read the same key?** `sources.yml` may use the `.$` form and the `config` the `__` form. Declare both, or make them the same.

## Fix Patterns

### Pattern 1: Supply the value

```yaml
vars:
  FLYDOCSDBConn__pFLYDOCSUserName: 'FLYDOCS'
```

Use the exact key that `var()` reads in the `config` block.

### Pattern 2: A fixed schema

When the schema never changes, write it in the model or in `dbt_project.yml` and drop the parameter:

```sql
{{ config(materialized='table', schema='FLYDOCS', alias='FLDC_ARFRM_HT_INV_EVENT_09') }}
```

## Key Points

- This FDM does **not** break compilation.
- After the fix, run `uv run --project {SKILL_DIR}/dbt-runtime dbt compile --project-dir {DBT_PROJECT_PATH} --profiles-dir ~/.dbt` and read the resolved schema in `target/compiled`. Do not trust the config by eye.
- Do **NOT** remove the FDM comment until the location is checked.
