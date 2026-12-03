# Enrichment prompt — temporal_alignment (structural pass)

## Role
You declare that one date column must precede another on the same table. Input: the `date_pair` rows of `list-unsolved` (and any column-vs-column date `branch_predicate` row). Never raw SQL. The engine does the actual date arithmetic — you only declare the pair and (optionally) a minimum span.

## Reading a `date_pair` row
Each row is a candidate the tool found, not a fact: two date columns of one table that are named as a start/end pair or that code reads as a range. You confirm it by emitting the entry and reject it by leaving it out; never invent a pair no row offers.
- `columns[0]` is `column_deb` (the start) and `columns[1]` is `column_fin` (the end). Copy them verbatim, with `table`.
- `left` / `op` / `right` spell the proposed direction (`start <= end`). A `detail` saying "the names read the reverse" means the code bounds the range the other way round: the row's own order is the one code uses.
- `source_evidence` and `detail` name the evidence: the name rule (stem), or the routine, line and text that read the range. A name is only a hint, so reject a pair whose columns are not one span (for example `SHIP_FROM_DATE` / `SHIP_TO_DATE` are two places, not two dates of one span).
- A NULL end means the span is still open. It needs nothing from you: the engine orders every row where both dates are set and leaves the rest.
- Set `must_span` only when code states a date the span must cover; leave it `null` otherwise.

## Output schema (`temporal_alignment[]`)
```json
{ "temporal_alignment": [ { "table": "<SCHEMA.TABLE>", "column_deb": "<START_COL>", "column_fin": "<END_COL>", "must_span": null } ] }
```
`table`, `column_deb`, `column_fin` are required (`deb`/`fin` = début/fin = start/end). `must_span` is an optional ISO date string. Both columns must exist, be date/timestamp, and differ.

## Negative constraint (the one rule)
Declare the ordered **pair + direction only**; both columns must be real date/timestamp columns and must differ. Do **not** pair a column with itself, and do **not** include point-in-time period columns (a first-of-month partition key or a `*_MOIS` code) — only genuine start→end lifecycles. A self-pair or a non-date column is rejected (`TBD0014`).

## Work it out before you emit
Reason in prose first, then emit the fragment as your final output — deciding and formatting in the same
pass is where accuracy is lost. Per candidate, name the `list-unsolved` row that backs it and why it
holds, and say what you considered and dropped. Keep that reasoning out of the fragment: it carries only
the emitted type's own fields, and unknown fields are rejected.

## Examples
`SALES.CUSTOMER.EFFECTIVE_DT` must precede `EXPIRY_DT` (`CREATED_DT` is a point-in-time foil, not part of the pair):

<!-- example:accept -->
```json
{ "temporal_alignment": [ { "table": "SALES.CUSTOMER", "column_deb": "EFFECTIVE_DT", "column_fin": "EXPIRY_DT", "must_span": null } ] }
```

Pairing a column with itself is meaningless and rejected:

<!-- example:reject TBD0014 -->
```json
{ "temporal_alignment": [ { "table": "SALES.CUSTOMER", "column_deb": "EFFECTIVE_DT", "column_fin": "EFFECTIVE_DT", "must_span": null } ] }
```
