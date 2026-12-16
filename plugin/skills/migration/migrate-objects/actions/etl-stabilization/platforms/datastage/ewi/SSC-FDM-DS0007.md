# SSC-FDM-DS0007 — Remove Duplicates Survivor Not Defined

A `PxRemDup` stage keeps one row per key. The converter orders the rows of each key to pick the survivor. When it found no sort (link sort, SortMerge partitioner, upstream `PxSort`), it falls back to the dedup keys ascending. The row count is right; which row of a tied group survives may not be.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | Inline FDM comment (not `!!!RESOLVE EWI!!!`) |
| Breaks compilation? | **No** |
| Frequency | Common (once per `PxRemDup` without a sort) |
| Common action | Check whether the survivor matters; if it does, order by the column that defines it |

## Identification

```sql
QUALIFY
   --** SSC-FDM-DS0007 - PXREMDUP SURVIVOR ORDERING FALLS BACK TO THE DEDUP KEYS ASCENDING BECAUSE NO LINK SORT, SORTMERGE PARTITIONER, OR UPSTREAM PXSORT WAS FOUND. … **
   ROW_NUMBER()
   OVER (
   PARTITION BY
      PARNT_INV_ID, AD_MRO_TASK_ID, REQ_ID
   ORDER BY
      PARNT_INV_ID, AD_MRO_TASK_ID, REQ_ID) = 1
```

The `ORDER BY` repeats the `PARTITION BY` columns, so every row of a group ties.

## Decision Tree

1. **Do the surviving row's other columns reach a target?** If only the key columns are output, the survivor does not matter. Keep the comment.
2. **Which row did DataStage keep?** The stage property `Duplicate To Retain` is `First` or `Last`. Without a sort, "first" is the first to arrive, which is not defined. Ask the user which row is right (latest by a date, highest version).
3. **Is there a column that says so?** A timestamp or a sequence is the usual answer.

## Fix Patterns

### Pattern 1: The survivor matters

```sql
-- Before
ROW_NUMBER() OVER (PARTITION BY PARNT_INV_ID, REQ_ID ORDER BY PARNT_INV_ID, REQ_ID) = 1

-- After: keep the latest
ROW_NUMBER() OVER (PARTITION BY PARNT_INV_ID, REQ_ID ORDER BY LAST_UPDATE_TS DESC) = 1
```

### Pattern 2: The survivor does not matter

Keep the model as is and keep the FDM comment. Add a note that the tie order was reviewed.

```sql
-- (Trace: DataStage Remove_Duplicates/PxRemDup → no sort upstream; only key columns are output → survivor irrelevant)
```

## Key Points

- This FDM does **not** break compilation.
- When the survivor is not stable, results change between runs. That is the risk to name for the user.
- Do **NOT** remove the FDM comment unless the order was set to a real column.
