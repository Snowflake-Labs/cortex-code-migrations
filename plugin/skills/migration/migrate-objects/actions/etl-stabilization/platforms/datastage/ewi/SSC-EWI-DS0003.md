# SSC-EWI-DS0003 — Unexpected Exception Converting a Transformation

The converter raised an exception while converting one stage. The marker carries the reason after the fixed text. The most common reason in real projects is a Funnel stage with no input query. The `!!!RESOLVE EWI!!!` marker **breaks compilation**.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | `!!!RESOLVE EWI!!!` (compilation-breaking) |
| Breaks compilation? | **Yes** |
| Frequency | Occasional (once per stage that failed) |
| Common action | Read the reason in the marker, fix the upstream cause, then write the stage by hand |

## Identification

```sql
{{ config(
    materialized='view',
    tags=['Job_Demo_Replace']
) }}
!!!RESOLVE EWI!!! /*** SSC-EWI-DS0003 - UNEXPECTED EXCEPTION CONVERTING TRANSFORMATION. PxFunnel must have at least one arm query ***/!!!
SELECT
   null AS ACFT_SERLD_ITEM_ID,
   null AS AD_MRO_TASK_ID
```

The text after the fixed sentence is the reason. Here it names a `PxFunnel`. The columns come out as `null` because the converter had no arm to take them from.

## Decision Tree

1. **Read the reason.** `PxFunnel must have at least one arm query` is the common case. Any other text is a converter limit on that stage: treat it as `SSC-EWI-DS0002` and rewrite the stage by hand.
2. **For a Funnel,** look at the models of its input links. When each is marked with `SSC-EWI-DS0002` or `DS0003`, no arm converted. Resolve those first.
3. **When every arm converts,** write one `SELECT` per input link, in the order of the funnel's input links (`parallel-job-guide.md`, "Joins, Lookups and Funnels").
4. **Keep the columns** of the funnel's output pin, in order.

## Fix Patterns

### Pattern 1: Funnel after its arms are fixed

```sql
-- Before (breaks compilation)
!!!RESOLVE EWI!!! /*** SSC-EWI-DS0003 - UNEXPECTED EXCEPTION CONVERTING TRANSFORMATION. PxFunnel must have at least one arm query ***/!!!
SELECT null AS ACFT_SERLD_ITEM_ID, null AS AD_MRO_TASK_ID

-- After
SELECT ACFT_SERLD_ITEM_ID, AD_MRO_TASK_ID FROM {{ ref('int_Arm_1') }}
UNION ALL
SELECT ACFT_SERLD_ITEM_ID, AD_MRO_TASK_ID FROM {{ ref('int_Arm_2') }}
```

Use `UNION ALL`, not `UNION`: a funnel does not remove duplicates. Select the columns by name on every arm.

### Pattern 2: Funnel in Sort mode

Add the funnel's sort keys as `ORDER BY` only if a consumer needs the order. A model is a set of rows; ordering a view has no effect unless something reads it in that order.

## Key Points

- **Must** remove the marker — it breaks compilation.
- A `SELECT null AS …` left in place hides the gap and loads NULLs downstream. Replace it.
- A reason other than a Funnel means the stage itself failed: treat it like an unsupported stage.
