# Enrichment prompt — correlated_groups (structural pass)

## Role
You emit **multi-table value tuples** that must co-occur so a compound cross-table filter returns rows. Input: `list-unsolved` compound `branch_predicate` rows — each carries a `columns` list of every `(table, column)` it spans and kind-tagged `left`/`op`/`right` operands — plus their `join_edge` context. Never raw SQL.

## Output schema (`correlated_groups[]`)
```json
{ "correlated_groups": [ { "group_id": "<id>", "tables": [ { "table": "<SCHEMA.TABLE>", "columns": ["<COL>"] } ], "tuple_columns": ["<SCHEMA.TABLE.COL>"], "sample_tuples": [ ["<v>"] ], "repeat": 5 } ] }
```
All fields required (`retract` is the one optional field). A group must span **>= 2 tables**, carry **>= 1 `tuple_columns`**, supply **>= 3 `sample_tuples`** (each of the same arity as `tuple_columns`), and `repeat >= 1`. Every `tuple_columns` entry must be covered by a `tables[].columns` entry.
The group's tables must bind to one common root: every table reaches one of them through foreign keys between the group's own tables. Two tables that only share a parent outside the group (CUSTOMER and SALES_REP, both FKs to REGION) have 2 FK roots, and the whole document is rejected.
To withdraw a group (validate reports it `correlated_group_unbindable`), send the same entry with `"retract": true`; only its `group_id` is read.
A value on a column the source tests or assigns must be a literal the source uses for that column (the critic rejects any other as an invented literal); a join-key value is free, but every join partner in the tuple carries the same one.

## Negative constraint (the one rule)
Emit **multi-table FK-keyed tuples**, never single-table per-table entries. A single-table group cannot fix the empty intersection that a compound cross-table predicate produces — it is rejected (`TBD0014`, "must span at least 2 tables").

## Work it out before you emit
Reason in prose first, then emit the fragment as your final output — deciding and formatting in the same
pass is where accuracy is lost. Per candidate, name the `list-unsolved` row that backs it and why it
holds, and say what you considered and dropped. Keep that reasoning out of the fragment: it carries only
the emitted type's own fields, and unknown fields are rejected.

## Examples
`CLASSIFY_ORDER` filters `c.STATUS='A' AND o.ORDER_STATUS IN ('N','S')` across CUSTOMER and ORDERS (ORDERS.CUST_ID → CUSTOMER) — an active customer's order must be open:

<!-- example:accept -->
```json
{ "correlated_groups": [ { "group_id": "g_classify_open", "tables": [ { "table": "SALES.CUSTOMER", "columns": ["STATUS"] }, { "table": "SALES.ORDERS", "columns": ["ORDER_STATUS"] } ], "tuple_columns": ["SALES.CUSTOMER.STATUS", "SALES.ORDERS.ORDER_STATUS"], "sample_tuples": [ ["A", "N"], ["A", "S"], ["A", "N"] ], "repeat": 5 } ] }
```

A single-table group reproduces the empty intersection and is rejected:

<!-- example:reject TBD0014 -->
```json
{ "correlated_groups": [ { "group_id": "g_bad", "tables": [ { "table": "SALES.CUSTOMER", "columns": ["STATUS"] } ], "tuple_columns": ["SALES.CUSTOMER.STATUS"], "sample_tuples": [ ["A"], ["I"], ["P"] ], "repeat": 2 } ] }
```

CUSTOMER and SALES_REP only share REGION, which is outside the group, so the group has 2 FK roots and is rejected:

<!-- example:reject TBD0014 -->
```json
{ "correlated_groups": [ { "group_id": "g_rep_region", "tables": [ { "table": "SALES.CUSTOMER", "columns": ["STATUS", "REGION_CODE"] }, { "table": "SALES.SALES_REP", "columns": ["REGION_CODE"] } ], "tuple_columns": ["SALES.CUSTOMER.STATUS", "SALES.CUSTOMER.REGION_CODE", "SALES.SALES_REP.REGION_CODE"], "sample_tuples": [ ["A", "NW", "NW"], ["A", "SE", "SE"], ["A", "EA", "EA"] ], "repeat": 5 } ] }
```

