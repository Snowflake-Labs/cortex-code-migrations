# SSC-EWI-DS0019 — Self-Updating Stage Variable Uses ORDER BY 1

A Transformer stage variable reads its own previous value (`svCounter = svCounter + 1`). The converter wrote a window function, but it found no upstream `PxSort`, so the window orders by the constant `1`. The result is valid SQL with no defined row order. The `!!!RESOLVE EWI!!!` marker **breaks compilation**.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | `!!!RESOLVE EWI!!!` (compilation-breaking) |
| Breaks compilation? | **Yes** |
| Frequency | Occasional (once per self-updating stage variable) |
| Common action | Find the row order DataStage used and replace `ORDER BY 1` |

## Identification

```sql
results_with_locals AS
(
   SELECT
      !!!RESOLVE EWI!!! /*** SSC-EWI-DS0019 - CTransformerStage self-updating variable uses ORDER BY 1 because no upstream PxSort keys were found. ***/!!!
      SUM(1)
      OVER (
      ORDER BY
         1
      ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS svCounter,
      MOD(svCounter, 5) AS svCountGrp,
      …
```

Other columns of the same `SELECT` may read the variable (`svCountGrp`, `INV_NUMB`). They stay correct when the counter is fixed.

## Decision Tree

1. **Find the upstream `PxSort`** by following the input link back (`Partner`). Its key columns, in order, with ascending or descending, are the row order.
2. **Is there a key-change column** (`keyChange`) tested in the variable (`IF Lnk.keyChange = 1 THEN 1 ELSE svN + 1`)? Use `PARTITION BY` the sort keys that define the group.
3. **No upstream sort?** DataStage defined no order either. Ask the user whether the value is visible downstream (a counter written to a target column is). If it is, choose the order together. If not, use any stable column.
4. **Did the stage run in several partitions?** Then the counter was per partition in DataStage. Confirm the result the user expects.

The pattern table (`svCounter + 1`, running total, previous value) is in `parallel-job-guide.md`, section "Stage Variables and Row Order".

## Fix Patterns

### Pattern 1: Counter ordered by the upstream sort keys

```sql
-- Before (breaks compilation)
!!!RESOLVE EWI!!! /*** SSC-EWI-DS0019 - … ***/!!!
SUM(1) OVER (ORDER BY 1 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS svCounter,

-- After
ROW_NUMBER() OVER (ORDER BY REGO ASC, EQP_ID ASC) AS svCounter,
```

### Pattern 2: Counter that restarts per key

```sql
-- After
ROW_NUMBER() OVER (PARTITION BY ORDER_ID ORDER BY LINE_NO ASC) AS svN,
```

### Pattern 3: No sort exists and the value does not leave the job

```sql
-- After (a deterministic order, recorded)
-- (Trace: DataStage Tr_Count/svCounter → no PxSort upstream → ordered by REGO for determinism)
ROW_NUMBER() OVER (ORDER BY REGO) AS svCounter,
```

## Key Points

- **Must** remove the marker — it breaks compilation.
- `ORDER BY 1` is a constant: removing only the marker leaves a counter that changes between runs.
- Keep columns that read the variable in the same `SELECT`, in the same order.
