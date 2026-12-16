# SSC-FDM-DS0014 — Job Activity Selects a Parameter-Set Value File

A Job activity picks a named value file (for example `DEV`) of a parameter set. The values in that file are used instead of the set's defaults. The conversion does not carry the selection, so the converted run may use different values.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | Inline FDM comment (not `!!!RESOLVE EWI!!!`) |
| Breaks compilation? | **No** |
| Frequency | Occasional (once per Job activity that selects a value file) |
| Common action | Confirm which environment the values belong to and set the config accordingly |

## Identification

```sql
BEGIN
   CALL public.SetRunContext();
   --** SSC-FDM-DS0014 - DATASTAGE JOB ACTIVITY SELECTS VALUE FILE 'DEV' OF PARAMETER SET 'DemoParameterSet'. ITS VALUES ARE USED INSTEAD OF THE SET'S DEFAULTS. **
   !!!RESOLVE EWI!!! /*** SSC-EWI-DS0005 - Conversion for DataStage expression not supported: DemoParameterSet = "(As pre-defined)" . ***/!!!
   LET dbt_vars_json VARCHAR := public.BuildDbtVarsJsonUDF('Seq_Demo_Load');
```

The marker is next to the `SSC-EWI-DS0005` binding of the same set.

## Context

A parameter set has default values and optional value files (DEV, TEST, PROD). A Job activity can choose one. In the converted graph the set is stored once in the root task `CONFIG`. If the file selected here is not the one that `CONFIG` holds, the dbt run reads the wrong values.

## Fix Patterns

### Pattern 1: The selected file is the target environment's

Make `CONFIG` and `dbt_project.yml` hold the values of that file. Check by comparing one value that differs between environments (a schema or a connection name).

### Pattern 2: The selected file is a development value that must not ship

A value file named `DEV` in a production sequence is often a leftover. Do not carry it over. Ask the user which environment the migration targets, and use the values of that environment.

```sql
-- After (values from the confirmed environment)
CONFIG = $${
   "DemoParameterSet": {
      "pDbSchema": "DEMO_PROD"
   }
}$$
```

### Pattern 3: Different activities choose different files

Give each its own scope, or pass the value by variable. Do not merge two value files into one set.

## Key Points

- This FDM does **not** break compilation.
- The question to answer is "which values does this run use", not "how do I express a value file".
- Remove the paired `SSC-EWI-DS0005` binding marker as described in that guide; keep this comment.
- Do **NOT** remove the FDM comment — it documents a behavioral difference.
