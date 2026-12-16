# SSC-FDM-DS0006 — Job Parameter Has No Declared Value

A model uses a DataStage job parameter that had no value when the project was converted. The converter declares it empty under `vars:` in `dbt_project.yml`. The model compiles, but it runs with an empty value until one is supplied. `SSC-FDM-DS0002` and `SSC-FDM-DS0005` are the same cause seen from a connector target or source.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | Inline FDM comment (not `!!!RESOLVE EWI!!!`) |
| Breaks compilation? | **No** (the run uses an empty value) |
| Frequency | Very common (once per parameter use in a model) |
| Common action | Supply the value under `vars:` once, for the whole project |

## Identification

```sql
--** SSC-FDM-DS0006 - DATASTAGE JOB PARAMETER 'OPERATOR_NAME' HAS NO DECLARED VALUE AT CONVERSION TIME; IT IS DECLARED EMPTY IN dbt_project.yml. SUPPLY A VALUE UNDER vars: BEFORE RUNNING. **
WHERE OPERATOR = {{ var('OPERATOR_NAME', 'OPERATOR_NAME') }}
```

In `dbt_project.yml`:

```yaml
vars:
  OPERATOR_NAME: ''
  FLYDOCSDBConn.$pFLYDOCSOwner: ''
```

The second form is a parameter of a parameter set: `<Set>.$<param>` (here `FLYDOCSDBConn`).

## Decision Tree

1. **Collect the names.** Every distinct parameter in the marker text, across all models. One value serves all models.
2. **Get the values** from the DataStage parameter set value files (DEV, TEST, PROD), the job's defaults, or the user. Ask which environment applies (`SSC-FDM-DS0014`).
3. **Classify each parameter:**
   - Database owner or schema: a Snowflake schema name.
   - Connection name, user, remote server: not needed in Snowflake. Remove the parameter's use.
   - Password or secret (`{iisenc}…`): never carry it. See below.
   - Directory or file path: becomes a stage path or is unused. See `sequence-job-guide.md`.
   - Business value (a batch id, a date, a name): keep it as a dbt variable.
4. **Do the variables in `vars:` use the same name the model reads?** The model reads `var('<name>', '<name>')`. The default is the name itself, so a missing value is visible in the output.

## Fix Patterns

### Pattern 1: Supply the value

```yaml
# After
vars:
  OPERATOR_NAME: 'QANTAS'
  FLYDOCSDBConn.$pFLYDOCSOwner: 'FLYDOCS'
```

The variable name must match exactly, including the `$`.

### Pattern 2: Override at run time

```bash
uv run --project {SKILL_DIR}/dbt-runtime dbt build --vars '{"OPERATOR_NAME": "QANTAS"}' --project-dir {DBT_PROJECT_PATH} --profiles-dir ~/.dbt
```

The sequence-job task passes its variables the same way (`BuildDbtVarsJsonUDF`).

### Pattern 3: Encrypted password in `vars:`

A value that starts with `{iisenc}` is a DataStage-encrypted password. It is not usable in Snowflake and must not stay in the repository.

```yaml
# Before
  FLYDOCSDBConn.$pFLYDOCSPwd: '{iisenc}eHG47YUwCsilbsYLdMUwUw=='

# After
  FLYDOCSDBConn.$pFLYDOCSPwd: ''
```

If nothing reads the variable (Snowflake connections do not use it), delete the entry. Report it in the fix log without printing the value.

## Key Points

- This FDM does **not** break compilation.
- An empty schema or owner makes `source()` point to a wrong or missing location. Check the target and source names after supplying values.
- Do **NOT** remove the FDM comment until the parameter has a value or the use is removed.
- Never print or copy an `{iisenc}` value.
