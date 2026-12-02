# Empty cells and NullProcessing

## SSAS behaviour
A measure's `NullProcessing` decides what a NULL source value becomes when processed:
`Automatic`/`ZeroOrBlank` turns it into 0 for numeric sums, `Preserve` keeps it empty,
`Error` fails. A cell with no facts is empty, which MDX arithmetic treats as 0.

## Snowflake mapping
For a numeric Sum with a proven numeric type, the leaf is `COALESCE(col, 0)`. An all-NULL
group then sums to 0 as in SSAS, while an absent group returns no row. Other aggregates keep
their behaviour and get a warning; unproven or non-numeric types are not coalesced.

## Generated objects
The coalesced leaf in metric expressions; warnings in `conversion_report.md`.

## Edge cases
- **Empty vs 0:** a semantic view returns no row where SSAS shows an empty cell; a carried YTD
  value in a month with no facts is the accepted example.
- **Count / DistinctCount / Min / Max:** NULLs are not coalesced.
- **Growth:** an empty side counts as 0.

## Code
`scripts/ssas_semantic_view_converter/compile/measures_aggregate.py`: `_null_processed_leaf`, `measure_expression`;
`scripts/ssas_semantic_view_converter/compile/period_shift.py`: `_null_processing`.

## Tests
`tests/ssas/test_null_processing.py`, `test_ytd_contributions.py`
(`test_generated_raw_value_follows_source_null_processing`), `test_prior_growth_levels.py`
(`test_month_growth_treats_an_empty_side_as_zero`).

## Parity and known deviations
No EMPTY-vs-0 cases occurred on the reference cube's captured axes; it remains a latent
deviation for cubes that show empty cells next to zero cells.

## Dimension attributes
An attribute DataItem's `NullProcessing` (KeyColumns and NameColumn) decides what a NULL member
value becomes. `Automatic` (the default) behaves as `ZeroOrBlank`: a NULL text value is stored
as `''` and a NULL number as `0`. `Preserve` keeps it NULL; `UnknownMember` sends it to Unknown.

The converter applies the text rule in the dimension view: `COALESCE(s.col, '')` inside the
same `SELECT s.* REPLACE (...)` that folds case-insensitive spellings, applied before the fold.
Folding in the view rather than the dimension expression keeps a fact row with no dimension row
NULL, which bridge filters and unmatched members rely on. Join, relationship and measure-group
key columns are never folded. Numeric, date and boolean `ZeroOrBlank` columns are left NULL and
listed in one `null_processing` warning, as are columns whose attributes disagree.
`validation.sql` checks every folded column has no NULL (`null_members` must be 0).

Code: `link/member_folds.py` (`null_folds`, `register_null_folds`), `link/physical.py`
(`_member_folds`). Tests: `tests/ssas/test_member_null.py`.
