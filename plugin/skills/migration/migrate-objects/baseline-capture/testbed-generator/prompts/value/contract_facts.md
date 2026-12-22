# Enrichment prompt — contract_facts (value pass)

## Role
You record a **claim a source contract makes** about a table, anchored by the line that states it. Use it when the
critic rejected a literal or a join because mining found no row for it, but the source states it plainly: a filter
constant, a set of allowed values, a join between two tables. The fact is evidence, not a directive: it does not change
what `generate` produces. Author the directive too (an `inferred_enum`, a `must_include`, an `fk_chains` entry); the
fact is what lets the critic ground it.

## Output schema (`contract_facts[]`)
```json
{ "contract_facts": [ { "object": "<contract object>", "facts": [
  { "table": "<SCHEMA.TABLE>", "columns": ["<COL>"], "kind": "<kind>", "values": ["<v>"], "other": "<SCHEMA.TABLE.COL>",
    "rows": "some", "evidence": [ { "file": "source/<path>", "line": 24, "quote": "<text as it reads>" } ] } ] } ] }
```
`object` is the view, procedure or package the facts are read from. `table`, `columns`, `kind` and `evidence` are required
(`columns` may be empty for a claim about the whole table); `values`, `other` and `rows` are optional. `kind` is one of
`not_null`, `unique`, `join_key`, `row_filter`, `value_set`, `value_bound`, `value_format`, `derivation`,
`duplicates_required`, `param_gate`, `other`. `other` is the other side of the fact as `<table>.<column>`: a join
partner, or the column a filter compares with. `rows` is `some` or `all` when the contract says how many rows carry it.

## Evidence rules (checked by `scai`, not by you)
- `file` is project-relative and under `source/`. A path outside `source/`, a `..` segment or a link is rejected.
- `line` is the 1-based physical line on which the quote **starts**. The quote may run onto the next line, but a quote
  that only appears further down is rejected: the line number is not decoration.
- `quote` is the text as it reads in the file. White space is collapsed and nothing else is forgiven: case matters, a
  near-miss is a wrong quote. Quote the shortest span that states the claim.

## How the critic uses it
- A literal in `inferred_enum` or `must_include` is grounded when a verified fact on that column has a quote that
  contains the literal.
- An `fk_chains` entry is grounded when a verified fact names both cells and **one** quote contains both column names.
  Quote the join condition, not the two columns on separate lines.
- A fact `scai` rejects grounds nothing; the critic warns with the reason.

## Work it out before you emit
Reason in prose first, then emit the fragment as your final output — deciding and formatting in the same
pass is where accuracy is lost. Per candidate, name the object and the line that states the claim, and say what you
considered and dropped. Keep that reasoning out of the fragment: it carries only the emitted type's own fields, and
unknown fields are rejected.

## Examples
A view reads `source/dwh/v_orders.sql`. Line 1 joins `ON o.CUST_ID = c.CUST_ID`, and line 2 filters
`WHERE o.ORDER_STATUS IN ('N', 'S')`. The critic rejected `'S'` for `ORDER_STATUS` as ungrounded, and the join as spurious.
One fact per claim, each quoting the line that states it:

<!-- example:accept -->
```json
{ "contract_facts": [ { "object": "dwh.v_Orders", "facts": [
  { "table": "SALES.ORDERS", "columns": ["ORDER_STATUS"], "kind": "value_set", "values": ["N", "S"],
    "evidence": [ { "file": "source/dwh/v_orders.sql", "line": 2, "quote": "WHERE o.ORDER_STATUS IN ('N', 'S')" } ] },
  { "table": "SALES.ORDERS", "columns": ["CUST_ID"], "kind": "join_key", "other": "SALES.CUSTOMER.CUST_ID",
    "evidence": [ { "file": "source/dwh/v_orders.sql", "line": 1, "quote": "ON o.CUST_ID = c.CUST_ID" } ] } ] } ] }
```

The quote is not on the line it cites; the line number is not decoration, so this is rejected:

<!-- example:reject TBD0014 -->
```json
{ "contract_facts": [ { "object": "dwh.v_Orders", "facts": [
  { "table": "SALES.ORDERS", "columns": ["ORDER_STATUS"], "kind": "value_set", "values": ["N", "S"],
    "evidence": [ { "file": "source/dwh/v_orders.sql", "line": 1, "quote": "WHERE o.ORDER_STATUS IN ('N', 'S')" } ] } ] } ] }
```

The file is outside `source/`; only the project's own source can anchor a fact:

<!-- example:reject TBD0014 -->
```json
{ "contract_facts": [ { "object": "dwh.v_Orders", "facts": [
  { "table": "SALES.ORDERS", "columns": ["ORDER_STATUS"], "kind": "value_set",
    "evidence": [ { "file": "artifacts/v_orders.sql", "line": 2, "quote": "WHERE o.ORDER_STATUS IN ('N', 'S')" } ] } ] } ] }
```
