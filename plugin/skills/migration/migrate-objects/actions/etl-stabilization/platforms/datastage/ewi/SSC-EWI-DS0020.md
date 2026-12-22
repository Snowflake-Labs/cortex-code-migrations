# SSC-EWI-DS0020 — Self-Referencing Stage Variable Not Converted

A Transformer stage variable reads itself in a pattern the converter does not recognize (for example string accumulation by key). The variable is emitted as `NULL` and the original expression is kept as a comment. The `!!!RESOLVE EWI!!!` marker **breaks compilation**.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | `!!!RESOLVE EWI!!!` (compilation-breaking) |
| Breaks compilation? | **Yes** |
| Frequency | Occasional (once per unrecognized self-referencing variable) |
| Common action | Rewrite the variable as a window function or an aggregate over the key |

## Identification

```sql
SELECT
   !!!RESOLVE EWI!!! /*** SSC-EWI-DS0020 - Self-referencing variable could not be converted - pattern not yet supported. ***/!!!
   -- svLinkedRef Expression:
   -- if Ln_Req_Sort_details.keyChange=1 then Ln_Req_Sort_details.LINKED_REF else if Ln_Req_Sort_details.AD_MRO_TASK_ID = Ln_Req_Sort_details.REF_ID then svLinkedRef else svLinkedRef :', ': Ln_Req_Sort_details.LINKED_REF
   NULL AS svLinkedRef,
```

The comment shows the DataStage expression. Every column that uses the variable now gets `NULL`.

## Decision Tree

1. **Read the expression.** `IF keyChange = 1 THEN <start> ELSE <accumulate>` is a running value restarted per group.
2. **Find the row order** as in `SSC-EWI-DS0019` (upstream `PxSort` keys and key-change column).
3. **Pick the shape:**
   - String built up across rows of a key (`svX : ', ' : Lnk.COL`) is `LISTAGG` over the group.
   - Running sum or count is a windowed `SUM` or `ROW_NUMBER`.
   - A value carried from an earlier row until a condition changes is `LAST_VALUE(... IGNORE NULLS)` or `LAG`.
4. **Check the output columns** that read the variable. They define what the model must return.

## Fix Patterns

### Pattern 1: Strings accumulated per key

```sql
-- Before
-- svLinkedRef Expression: if keyChange=1 then LINKED_REF else svLinkedRef : ', ' : LINKED_REF
NULL AS svLinkedRef,

-- After: number the rows of each key, then rebuild the list as it stood at each row
WITH numbered AS (
   SELECT *, ROW_NUMBER() OVER (PARTITION BY KEY_COL ORDER BY SORT_KEY) AS rn
   FROM source_data
)
SELECT
   n.*,
   (SELECT LISTAGG(b.LINKED_REF, ', ') WITHIN GROUP (ORDER BY b.rn)
    FROM numbered b
    WHERE b.KEY_COL = n.KEY_COL
      AND b.rn <= n.rn
      AND (b.rn = 1 OR b.AD_MRO_TASK_ID <> b.REF_ID)) AS svLinkedRef
FROM numbered n
```

The filter follows the expression: the first row of a key (`keyChange = 1`) starts the list, and a later row is appended only when the `ELSE` branch that concatenates is taken. Snowflake `LISTAGG` as a window function accepts only `PARTITION BY`, so it cannot build a running list; hence the subquery.

If the target keeps only the last row of each key (a `PxRemDup` after the Transformer), compute the list once per key instead: `LISTAGG(...) WITHIN GROUP (ORDER BY SORT_KEY)` with `GROUP BY KEY_COL`, and drop the per-row subquery.

### Pattern 2: Value carried forward until a condition

```sql
-- After
LAST_VALUE(CASE WHEN keyChange = 1 THEN REF_ID END IGNORE NULLS)
   OVER (PARTITION BY KEY_COL ORDER BY SORT_KEY ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS svLinkedRefID,
```

### Pattern 3: Cannot be derived — needs-user

If the expression depends on partition behavior or on a routine, keep the comment and the `NULL`, replace the marker with a `NEEDS-USER` comment naming what is unknown, and mark the element `needs-user`. Do not leave a bare `NULL`.

## Key Points

- **Must** remove the marker — it breaks compilation.
- The `NULL` it emits flows into target columns. Check every consumer of the variable.
- Compare the result with a DataStage output for one key with several rows before marking the fix verified.
