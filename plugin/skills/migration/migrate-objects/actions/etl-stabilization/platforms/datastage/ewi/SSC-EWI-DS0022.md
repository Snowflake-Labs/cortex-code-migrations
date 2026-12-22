# SSC-EWI-DS0022 — PxPivot Uses ORDER BY 1

A vertical `PxPivot` turns several input rows of one key into columns of one output row. The converter numbers the rows of each key with `ROW_NUMBER()` and puts row 1 in the first column group, row 2 in the second, and so on. It found no upstream `PxSort`, so it ordered by the constant `1`. Which row lands in which column is then undefined. The `!!!RESOLVE EWI!!!` marker **breaks compilation**.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | `!!!RESOLVE EWI!!!` (compilation-breaking) |
| Breaks compilation? | **Yes** |
| Frequency | Rare (once per vertical pivot) |
| Common action | Replace `ORDER BY 1` with the order DataStage received the rows in |

## Identification

```sql
Pivot_Enterprise_3_4 AS
(
   SELECT
      SRCE_TASK_CD,
      SERLD_ITEM_ID,
      MAX(IFF(rn = 1, MAINT_EVENT_ID, NULL)) AS MAINT_EVENT_ID,
      MAX(IFF(rn = 1, EVENT_STS_ID, NULL)) AS EVENT_STS_ID,
      MAX(IFF(rn = 2, MAINT_EVENT_ID, NULL)) AS MAINT_EVENT_ID_1,
      MAX(IFF(rn = 2, EVENT_STS_ID, NULL)) AS EVENT_STS_ID_1
   FROM
      (
         SELECT
            *,
            !!!RESOLVE EWI!!! /*** SSC-EWI-DS0022 - PxPivot vertical pivot uses ORDER BY 1 because no upstream PxSort keys were found. ***/!!!
            ROW_NUMBER() OVER (
            PARTITION BY
               SRCE_TASK_CD, SERLD_ITEM_ID
            ORDER BY
               1) AS rn
         FROM
            {{ ref('stg_raw__events') }}
      ) AS src
   GROUP BY
      SRCE_TASK_CD,
      SERLD_ITEM_ID
)
```

The `MAX(IFF(rn = n, …))` columns are the pivot's output. The `PARTITION BY` columns are the key.

## Decision Tree

1. **Find the order of the rows within a key.** Follow the input link back to the nearest `PxSort`. If it exists, its keys (after the partition keys) are the order. An order set on the link itself (link sort) counts too.
2. **No sort at all?** DataStage then used arrival order, which is not stable. Ask the user whether row 1 and row 2 have a meaning (latest and previous, first and second). If they do, choose a column that defines it (a date or a sequence).
3. **Check how many rows per key the pivot expects.** The pivot has one column group per row. A key with more rows than groups loses the extra rows, and a key with fewer fills the later groups with NULL.

## Fix Patterns

### Pattern 1: The rows have a meaning (latest first)

```sql
-- Before
ROW_NUMBER() OVER (PARTITION BY SRCE_TASK_CD, SERLD_ITEM_ID ORDER BY 1) AS rn

-- After
ROW_NUMBER() OVER (PARTITION BY SRCE_TASK_CD, SERLD_ITEM_ID ORDER BY EVENT_STS_END_DTTM DESC) AS rn
```

### Pattern 2: There is an upstream sort

```sql
-- After: same keys and directions as the PxSort, without the partition keys
ROW_NUMBER() OVER (PARTITION BY SRCE_TASK_CD, SERLD_ITEM_ID ORDER BY EVENT_ID ASC) AS rn
```

### Pattern 3: The order has no meaning and no consumer reads the position

```sql
-- After (record it)
-- (Trace: DataStage Pivot_Enterprise/vertical pivot → no PxSort upstream → ordered by EVENT_ID for determinism)
ROW_NUMBER() OVER (PARTITION BY SRCE_TASK_CD, SERLD_ITEM_ID ORDER BY EVENT_ID) AS rn
```

## Key Points

- **Must** remove the marker — it breaks compilation.
- Do not change the `PARTITION BY` or the `MAX(IFF(rn = n, …))` columns. Only the order is missing.
- When downstream logic tests the pivoted columns (`EVENT_STS_ID = 120` in the first or second group), the order decides the result. Confirm it with the user.
