# Member captions and types

## SSAS behaviour
- SSAS returns every attribute member's name as text, whatever the type of its key.
- The name is the provider's string form of the **relational source column type**, not of the SSAS
  DataItem type. A Double key over a SQL `numeric(8,5)` column is named `'17.50000'`; its KEY and
  MEMBER_VALUE properties are `17.5`.
- A NameColumn is always text (WChar). Over a non-string column, SSAS converts that column's value
  the same way and does not trim it, because trimming only applies to strings.
- Under NullProcessing `Automatic` or `ZeroOrBlank`, a NULL source value is still a member, with an
  empty name and caption. The Unknown member exists separately.
- Sorting (`OrderBy=Key`), joins and the measure group granularity use the native key, not the
  caption.

## Snowflake mapping
The caption is chosen from the source column's relational type when the mapping gives it, and from
the DSV type (`xs:*`) otherwise. Column names never decide it.

| Source type | DSV fallback | Caption dimension | Example |
|---|---|---|---|
| string (`varchar`, `char`, …) | `xs:string`, `xs:char` | trimmed column per `Trimming` (unchanged) | |
| `int`, `bigint`, `smallint`, `tinyint` | integer `xs:*` | `TO_VARCHAR(col)` | `'38085'` |
| `numeric`/`decimal(p,s)` | `xs:decimal` | `REGEXP_REPLACE(TO_VARCHAR(col), '^(-?)0\\.', '\\1.')`: fixed scale, leading zero dropped | `'17.50000'`, `'.10000'` |
| `money`, `smallmoney` | none, see below | `TO_VARCHAR(col::FLOAT)`: trailing zeros trimmed | `'9993656.3'` |
| `float`, `real` | `xs:double`, `xs:float` | `TO_VARCHAR(col::FLOAT)`. **Not measured against SSAS yet.** | |
| `datetime`, `datetime2`, `smalldatetime` | `xs:dateTime` | `TO_VARCHAR(col, 'YYYY-MM-DD HH24:MI:SS.FF3')` | `'2019-01-01 00:00:00.000'` |
| `date` | `xs:date` | `TO_VARCHAR(col, 'YYYY-MM-DD')` | `'2019-01-01'` |
| anything else (`bit`, untyped) | | the column, unchanged | |

Every format string is explicit, so session settings never change a caption. Under NullProcessing
`Automatic` or `ZeroOrBlank` the converted caption is wrapped in `COALESCE(<caption>, '')`, which keeps
the NULL row as an empty-named member. Other NullProcessing settings keep NULL. String captions keep
their existing NULL-to-`''` fold in the physical view (see [empty-cells.md](empty-cells.md)).

### Source types: money versus numeric
The DSV types both `money` and `numeric(p,s)` as `xs:decimal`, and carries no `DbColumnType`. The
optional `source_types` section of the `--mapping` JSON gives the relational type per column, keyed by
the DSV `DbTableName.DbColumnName`:

```json
{"source_types": {"DimPolicy.ExposureBase": "money", "DimPolicy.PolicyProdCommRate": "numeric"}}
```

Generate it from the source database's `INFORMATION_SCHEMA.COLUMNS` (`TABLE_NAME.COLUMN_NAME` →
`DATA_TYPE`). Without it, an `xs:decimal` caption uses the numeric rule. The converter then raises a
`member_caption` warning and a review note that list every such column, because a money column would
show extra trailing zeros.

### Native keys
When the caption is converted, the native key is also emitted. It is named `<NAME>_KEY`, or
`<NAME>_VALUE` when the caption name already ends in `_KEY`. Every window, period, YTD and
ParallelPeriod metric orders and partitions on it through `key_dimensions()`. The caption is a plain
dimension, never a time dimension; the native key is a time dimension when its column is a date.

Relationships, primary keys and fact foreign keys use the physical view columns and do not change.

## Generated objects
- Semantic views: `<NAME>` (text) and `<NAME>_KEY` or `<NAME>_VALUE` (native) on the attribute's table.
- `validation.sql`: the trailing-space and case-collision checks only run on string source columns.
  A non-string column is never case-merged or blank-folded in the physical view.
- Flattened many-to-many facts are built for the caption only. Its native key is the same member,
  so it gets no second flattened view.

## Edge cases
- **Name collisions:** when the native key's name is taken (by another attribute or a column),
  `safe_name` appends `_2`, `_3`… in emission order, so the result is deterministic.
- **Literals in expressions:** the reference scanners skip quoted literals, so a format such as
  `'HH24:MI:SS.FF3'` is never read as a `TABLE.COLUMN` reference.
- **Same-dimension YTD attributes:** the YTD family carries only plain column dimensions, so a
  converted caption travels as its native key.

## Code
- `scripts/ssas_semantic_view_converter/link/member_text.py`: `caption_class` and `caption_expression`, plus one
  function per format: `_integer_caption`, `_numeric_caption`, `_money_caption`, `_float_caption`,
  `_datetime_caption`, `_date_caption` and `_null_caption`.
- `scripts/ssas_semantic_view_converter/link/linker.py`: `caption`, `converts_caption`, `key_dimensions` and `_key_name`.
- `scripts/ssas_semantic_view_converter/model/contracts.py`: `TargetMapping.source_types`;
  `model/state.py`: `CompileState.source_type`.

## Tests
`ai/tests/ssas/test_member_captions.py`, `test_member_trimming.py`, `test_member_null.py`, and the bank and
retail golden outputs.

## Parity
The formats were measured against a live SSAS instance by comparing every member name of one
production cube with every distinct source value (integer, `numeric`/`decimal`, `money`, `datetime`, `date`,
and a WChar name over `datetime`). `float`/`real` were not in that cube and are unmeasured.
