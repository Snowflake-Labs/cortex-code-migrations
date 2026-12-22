# SSC-EWI-DS0005 — DataStage Expression Not Supported

The converter met a DataStage expression it does not translate. The marker has two common forms: a **parameter-set binding** in a Job activity (in a sequence job task), and an **unsupported function** in a Transformer derivation or constraint (in a dbt model). The `!!!RESOLVE EWI!!!` marker **breaks compilation**.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | `!!!RESOLVE EWI!!!` (compilation-breaking) |
| Breaks compilation? | **Yes** |
| Frequency | Very common (one per bound parameter set per Job activity, and one per untranslated function call) |
| Common action | Parameter-set binding: remove the marker, keep the set in the graph config. Function: translate the call. |

## Identification

### Form 1 — parameter-set binding (task in a sequence job)

```sql
CREATE OR REPLACE TASK public.seq_demo_load_v184s11
WAREHOUSE=DUMMY_WAREHOUSE
AFTER public.seq_demo_load
AS
BEGIN
   CALL public.SetRunContext();
   !!!RESOLVE EWI!!! /*** SSC-EWI-DS0005 - Conversion for DataStage expression not supported: DemoParameterSet = "(As pre-defined)" . ***/!!!
   LET dbt_vars_json VARCHAR := public.BuildDbtVarsJsonUDF('Seq_Demo_Load');
   …
   EXECUTE DBT PROJECT public.demo_project ARGS=:full_args;
END;
```

The text after `Function:` is missing. The marker names `<ParameterSet> = "(As pre-defined)"` instead. A Job activity binds every parameter of the job it runs; a parameter set is bound as a unit and the value `"(As pre-defined)"` means "use the set as it is defined".

### Form 2 — unsupported function (dbt model)

```sql
   !!!RESOLVE EWI!!! /*** SSC-EWI-DS0005 - Conversion for DataStage expression not supported: Function: TimestampToString . ***/!!!
   TimestampToString(Lnk_In.CREATED_ON, '%dd-%(mmm,u)-%yyyy %hh:%nn') AS CREATED_ON,
```

The marker names the function. The untranslated call follows on the next line.

## Decision Tree

1. **Does the marker say `= "(As pre-defined)"`?** It is Form 1. Go to Pattern 1.
2. **Does the marker say `Function: <name>`?** It is Form 2. Look the function up in `parallel-job-guide.md`, section "Expression Translation". Go to Pattern 2.
3. **Does a Form 1 marker bind something else** (`GetBatchId.Batch_Id`, a quoted literal, `Set.field`)? It is a real value. It must reach the dbt run as a variable. Go to Pattern 3.

## Fix Patterns

### Pattern 1: "(As pre-defined)" — remove the marker

The parameter set is already in the task graph `CONFIG` on the root task and is passed through `BuildDbtVarsJsonUDF`. Nothing else is needed.

```sql
-- Before (breaks compilation)
   !!!RESOLVE EWI!!! /*** SSC-EWI-DS0005 - Conversion for DataStage expression not supported: DemoParameterSet = "(As pre-defined)" . ***/!!!
   LET dbt_vars_json VARCHAR := public.BuildDbtVarsJsonUDF('Seq_Demo_Load');

-- After
   LET dbt_vars_json VARCHAR := public.BuildDbtVarsJsonUDF('Seq_Demo_Load');
```

Check that the set exists in `CONFIG` on the root task (`"DemoParameterSet": { … }`). If it does not, the set was not in the converted source: see `SSC-FDM-DS0011`.

A task can carry several of these markers back to back on one line. Remove each one.

### Pattern 2: Unsupported function — translate the call

```sql
-- Before
   !!!RESOLVE EWI!!! /*** SSC-EWI-DS0005 - Conversion for DataStage expression not supported: Function: TimestampToString . ***/!!!
   TimestampToString(Lnk_In.CREATED_ON, '%dd-%(mmm,u)-%yyyy %hh:%nn') AS CREATED_ON,

-- After
   UPPER(TO_CHAR(Lnk_In.CREATED_ON, 'DD-MON-YYYY HH24:MI')) AS CREATED_ON,
```

Keep the column alias and the rest of the SELECT. Translate the format string, not only the function name.

### Pattern 3: A bound value — put it in the dbt variables

```sql
-- The Job activity binds pBatchId = GetBatchId.Batch_Id
-- The value is a control variable set by an earlier task, in the same scope:
CALL public.InsertControlVariable('pBatchId', 'Seq_Demo_Load', GetControlVariableUDF('GetBatchId.Batch_Id', 'Seq_Demo_Load'), 'VARCHAR');
CALL public.UpdateControlVariable('pBatchId', 'Seq_Demo_Load', GetControlVariableUDF('GetBatchId.Batch_Id', 'Seq_Demo_Load'));
LET dbt_vars_json VARCHAR := public.BuildDbtVarsJsonUDF('Seq_Demo_Load');
```

`BuildDbtVarsJsonUDF(scope)` passes every variable in the scope to the dbt run. A model reads it with `{{ var('pBatchId', 'pBatchId') }}`. A bound literal (`'Seq_Demo'`) is stored the same way.

Call both procedures. `InsertControlVariable` creates the row only if it is missing, and `UpdateControlVariable` only updates an existing row. Two Job activities of one sequence often bind the same parameter to different values (`pSource = 'A'` for one job, `'B'` for the next). With the insert alone, the second activity would find the first one's row and the dbt run would receive `'A'`. Put the pair in each activity's own task, directly before its `BuildDbtVarsJsonUDF` call.

## Key Points

- **Must** remove or resolve the marker — it breaks compilation.
- Form 1 is a parameter set bound "as defined". It is almost always safe to remove the marker. Do not copy the set's values into the task by hand.
- A Form 1 binding of a real value is not noise. If it is not passed on, the model reads its default.
- Never delete a column to clear a Form 2 marker.
- If a Routine activity is removed (see `SSC-EWI-DS0001`), the bindings only it used (database name, user, password, owner) can go too. Do not carry its credentials forward.
