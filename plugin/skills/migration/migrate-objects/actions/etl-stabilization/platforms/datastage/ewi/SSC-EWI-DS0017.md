# SSC-EWI-DS0017 — Transformer Property Pending Translation (Reject Link)

The converter wrote the Transformer's regular outputs but not the property named in the marker. In real projects the property is `Reject`: an output link that receives the rows no other output took. The `!!!RESOLVE EWI!!!` marker **breaks compilation**.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | `!!!RESOLVE EWI!!!` (compilation-breaking) |
| Breaks compilation? | **Yes** |
| Frequency | Occasional (once per Transformer with a reject link) |
| Common action | Add a reject model, or drop the reject link when nothing consumes it |

## Identification

```sql
   {{ ref('int_Join_Multi_item_bom') }} AS Lnk_Func_cd
)
!!!RESOLVE EWI!!! /*** SSC-EWI-DS0017 - Pending … translation for CTransformerStage properties 'Reject' ***/!!!
SELECT
   MULTI_ITEM_ID,
   EVENT_ID
```

The property name is in quotes. The query that follows is another output of the same Transformer.

## Decision Tree

1. **Is the property `Reject`?** Follow the steps below. For another property, read it in the Transformer's `DSRECORD` and translate it by hand.
2. **Does anything consume the reject link?** Follow the link's `Partner` to the next stage. A `PxPeek`, or no partner, means nothing uses it: drop the link.
3. **Which rows does it carry?** Rows that matched no constraint, or rows that raised an error (`parallel-job-guide.md`, "Transformer Reject Links").

## Fix Patterns

### Pattern 1: Reject rows = rows no constraint took

```sql
-- After: a new model int_Tr_Reject.sql
SELECT *
FROM {{ ref('int_Tr_Input') }}
WHERE NOT COALESCE(<constraint of output 1>, FALSE)
  AND NOT COALESCE(<constraint of output 2>, FALSE)
```

Use the `ParsedConstraint` of every non-reject output link. `COALESCE` keeps rows whose constraint is NULL: no regular output takes them, and a plain `NOT (NULL)` would drop them from the reject model too. If one output has an empty constraint, it takes every row and the reject receives none.

Keep the model of the regular output and remove the marker from it.

### Pattern 2: Nothing consumes the reject link

```sql
-- After (marker removed, decision recorded)
-- (Trace: DataStage Tr_LDG_and_NonDG/Lnk_Reject → no consumer → reject link dropped)
SELECT
   MULTI_ITEM_ID,
   EVENT_ID
```

## Key Points

- **Must** remove the marker — it breaks compilation.
- Dropping a reject link that feeds a target (a reject table, a file) loses data. Check the partner first.
- A reject that catches errors needs `TRY_` functions, not a `WHERE`. See the guide.
