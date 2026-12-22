# DataStage DSX Navigation Guide — Parallel Jobs

Reference for reading a DataStage `.dsx` export to extract parallel-job structure (stages, links, columns, expressions, connector settings) and for finding where each stage landed in the converted dbt project. For activities in a sequence job, see `sequence-job-guide.md`.

## Contents

- Parallel Job Structure
- Stages and Links
- Column Metadata and Derivations
- Transformer Stages
- Connector Stages
- Conversion Output Structure
- Finding the Source of a Marker
- Expression Translation
- Stage Variables and Row Order
- Joins, Lookups and Funnels
- Transformer Reject Links
- Connector Write Modes
- Unsupported Stages

## Parallel Job Structure

A parallel job is one `DSJOB` block in the `.dsx`. The record with `OLEType "CJobDefn"` and `JobType "3"` is the job; every other record is a stage or a link end. For how to read the block syntax, identifiers and sub-records, see `sequence-job-guide.md`.

```
BEGIN DSJOB
   Identifier "Job_Demo_Customer"
   BEGIN DSRECORD
      Identifier "ROOT"
      OLEType "CJobDefn"                ← JobType "3"; its parameters and parameter sets
   END DSRECORD
   BEGIN DSRECORD
      Identifier "V0S1"
      OLEType "CCustomStage"            ← a stage; StageType names the kind
      Name "Ora_Customer"
      StageType "OracleConnectorPX"
      OutputPins "V0S1P1"
   END DSRECORD
   BEGIN DSRECORD
      Identifier "V0S1P1"
      OLEType "CCustomOutput"           ← output pin = the link leaving the stage
      Name "Lnk_Customer"
      Partner "V0S2|V0S2P1"             ← the stage and pin it reaches
      Columns "COutputColumn"
      …
   END DSRECORD
   …
END DSJOB
```

Identifiers are unique only inside a job, so qualify a stage as `<job>/<identifier>`.

## Stages and Links

| Record | `OLEType` | Meaning |
|---|---|---|
| Stage (connector, join, lookup, sort, file, …) | `CCustomStage` | `StageType` names the kind. `Name` is what the designer called it. |
| Stage (Transformer) | `CTransformerStage` | Derivations, constraints and stage variables |
| Output pin | `CCustomOutput`, `CTrxOutput` | The link leaving a stage. `Partner` names the receiving stage and pin. |
| Input pin | `CCustomInput`, `CTrxInput` | The link entering a stage |

A stage lists its pins in `InputPins` and `OutputPins` (separated by `|`). To trace data forward, follow `Partner` from each output pin. To trace backward, find the pins whose `Partner` names the stage.

A link has a name (`Name`, for example `Lnk_Customer`). Expressions in the receiving stage refer to a column as `<link name>.<column>`, so the link name is how a derivation points back at its input.

`StageTypeIDs` and `StageNames` on the job record list every stage's kind and name in order. That makes a quick inventory.

## Column Metadata and Derivations

Every pin carries its columns as `DSSUBRECORD` entries under `Columns "COutputColumn"` (or the input equivalent).

| Property | Meaning |
|---|---|
| `Name` | column name |
| `SqlType`, `Precision`, `Scale` | data type. ODBC type codes: `4` integer, `2` numeric, `3` decimal, `12` varchar, `1` char, `11` timestamp. Confirm any other code against the converted model. |
| `Nullable` | `0` not nullable |
| `KeyPosition` | position within the key (`0` = not a key) |
| `Derivation` | the expression that produces the column on an output pin |
| `ParsedDerivation` | the same expression with links resolved; read this one |
| `SourceColumn` | the input column when the derivation is a direct pass-through |
| `SortKey`, `SortType` | sort order contributed by this column |

A derivation of `pProcessExecutionId` (no link prefix) is a **job parameter**. It appears in the converted model as `{{ var('pProcessExecutionId', …) }}`.

## Transformer Stages

A Transformer is a `CTransformerStage` record with one input link and one or more output links.

| Where | Property | Meaning |
|---|---|---|
| each output pin | `Constraint`, `ParsedConstraint` | the row filter for that link. An empty constraint passes every row. |
| each output pin | `Reject "1"` | the link receives rows the other links rejected |
| each output column | `Derivation`, `ParsedDerivation` | the column expression |
| the stage | `StageVars "CStageVar"` followed by sub-records | **stage variables**: `Name`, `Expression` / `ParsedExpression`, `InitialValue` |
| the stage | `TrxGenCode` (in `MetaBag`) | generated C++ for the whole Transformer. Read it only to settle an ambiguity: it shows evaluation order and null handling. |

A stage variable whose expression names itself (`svCounter + 1`) keeps its value from row to row. The converter needs a row order for it. That order comes from an upstream sort, which is why `SSC-EWI-DS0019` and `SSC-EWI-DS0020` exist.

Stage variables are evaluated top to bottom, once per input row, before the output derivations. A later stage variable can read an earlier one.

## Connector Stages

A database connector (`OracleConnectorPX`) stores its settings as `DSSUBRECORD` properties. The long `XMLProperties` value is an embedded XML document with the SQL and write behavior.

| Setting | Where | Meaning |
|---|---|---|
| table or `SelectStatement` | `Properties` / `XMLProperties` | what a source reads. A user-defined `SELECT` replaces the table. |
| `WriteMode` | `XMLProperties` | for a target. `0` insert, `4` update then insert. Confirm the numbers in the file. |
| `UpdateStatement`, insert SQL | `XMLProperties`, inside `<SQL>` | user-defined write SQL. `:COLUMN` placeholders bind to link columns. |
| `#Set.param#` | any property | a job parameter resolved at run time, often the schema owner |

A source connector converts to a staging model. A target connector converts to a mart (a dbt model with `materialized`, `incremental_strategy` and, for a keyed write, `unique_key`).

## Conversion Output Structure

A parallel job converts to a **dbt model tree**. One model per stage that produces rows, grouped by role:

```
models/
  <Job>/
    staging/        stg_raw__<table>.sql    ← source connectors and file stages
    intermediate/   int_<Stage>_<n>.sql     ← joins, lookups, Transformers, funnels, sorts
    marts/          <Target>.sql            ← target connectors; the written table
  sources.yml
```

Every model starts with `{{ config(tags=['<Job>']) }}`. The sequence job runs the whole job with `--select tag:<Job>`.

| In the model | Comes from |
|---|---|
| `{{ ref('int_Lookup_3_3') }}` | the link into this stage |
| `{{ var('p…', 'p…') }}` | a job parameter |
| `{{ config(alias='…', materialized='incremental', unique_key='…') }}` | the target connector's table and write mode |
| `WITH <link name> AS (…)` | one CTE per link, named after the DataStage link |
| `results_with_locals AS (…)` | a Transformer's stage variables |

A model that could not be converted is a **placeholder**: the `!!!RESOLVE EWI!!!` marker, then the original `DSRECORD` as `--` comments, with no usable SELECT.

## Finding the Source of a Marker

For a marker in a model:

1. Read the marker code (`SSC-EWI-DS…`) and the model path. The path names the job (`models/<Job>/…`).
2. Take the stage name from the commented `DSRECORD` (`Name "…"`) when the marker is a placeholder, or from the model file name (`int_<Stage>_<n>`).
3. Open `<Job>.dsx` and find the `Name "<Stage>"` record. Read its `StageType`, then its input and output pins.
4. Read the column derivations on its output pins, and the upstream stages through `Partner`.
5. Check `ETL.Issues.*.csv`: `ComponentFullName` is `<project>.<Job>.<Stage>`, which gives the same stage by name.

A marker inside a model is local to that statement. Fix the expression or the stage it belongs to; do not rewrite the model from scratch.

## Expression Translation

`SSC-EWI-DS0005` on a model line means the converter met a DataStage function it does not translate. It leaves the call as written (`TimestampToString(...)`), which Snowflake rejects. DataStage function names are case-insensitive: `DecimalTostring` and `DecimalToString` are the same function.

Fix the one expression the marker sits above. Keep the column alias and the rest of the SELECT unchanged.

| DataStage | Snowflake | Notes |
|---|---|---|
| `TimestampToString(ts, fmt)` | `TO_CHAR(ts, '<translated fmt>')` | translate the format with the table below; wrap in `UPPER(...)` when the format has `,u` |
| `DateToString(d, fmt)` | `TO_CHAR(d, '<translated fmt>')` | same format table |
| `StringToTimestamp(s, fmt)` | `TO_TIMESTAMP_NTZ(s, '<translated fmt>')` | use `TRY_TO_TIMESTAMP_NTZ` when the source can hold invalid text |
| `DecimalToString(d, 'fix_zero,suppress_zero')` | `IFF(CONTAINS(TO_VARCHAR(d), '.'), RTRIM(RTRIM(TO_VARCHAR(d), '0'), '.'), TO_VARCHAR(d))` | `suppress_zero` drops leading and trailing zeros: `00012344.120` becomes `12344.12` and `00000004.00` becomes `4`. `TO_VARCHAR` of a `NUMBER` has no leading zeros but keeps every scale digit (`4.00`), so the trailing zeros and a bare decimal point are trimmed, and only when there is a decimal point (`100` stays `100`). `fix_zero` only treats an all-zero decimal as a valid zero, which needs nothing extra. Without `suppress_zero`, use `TO_VARCHAR(d)`. |
| `Count(s, sub)` | `(LENGTH(s) - LENGTH(REPLACE(s, sub, ''))) / LENGTH(sub)` | counts occurrences of `sub` in `s`. `REGEXP_COUNT` also works when `sub` has no regex characters. A NULL `s` gives NULL: wrap with `COALESCE(…, 0)` if the original compared the result to a number. |

Date and time format tokens:

| DataStage | Snowflake | Meaning |
|---|---|---|
| `%yyyy` | `YYYY` | four-digit year |
| `%yy` | `YY` | two-digit year |
| `%mm` | `MM` | month number |
| `%mmm` | `MON` | abbreviated month name |
| `%(mmm,u)` | `MON`, wrapped in `UPPER(...)` | abbreviated month name, upper case |
| `%dd` | `DD` | day of month |
| `%hh` | `HH24` | hour, 24-hour clock |
| `%nn` | `MI` | minute (DataStage uses `nn`; `mm` is the month) |
| `%ss` | `SS` | second |

Example. DataStage `TimestampToString(Lnk_In.CREATED_ON, '%dd-%(mmm,u)-%yyyy %hh:%nn')`:

```sql
-- Before
!!!RESOLVE EWI!!! /*** SSC-EWI-DS0005 - Conversion for DataStage expression not supported: Function: TimestampToString . ***/!!!
TimestampToString(Lnk_In.CREATED_ON, '%dd-%(mmm,u)-%yyyy %hh:%nn') AS CREATED_ON,

-- After
UPPER(TO_CHAR(Lnk_In.CREATED_ON, 'DD-MON-YYYY HH24:MI')) AS CREATED_ON,
```

If the function is not in the table, read its meaning from the DataStage function reference, write the Snowflake equivalent, and add a `-- (Trace: …)` comment with the DataStage expression. Never delete the column to clear the marker.

## Stage Variables and Row Order

A Transformer stage variable that reads itself (`svCounter + 1`) is a running value. DataStage evaluates it row by row in the order the stage receives rows. SQL has no row order unless you state one. The converter writes a window function and, when it cannot find an upstream sort, orders by the constant `1`.

| Marker | Converter output | What is missing |
|---|---|---|
| `SSC-EWI-DS0019` | `SUM(1) OVER (ORDER BY 1 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)` | a real `ORDER BY` |
| `SSC-EWI-DS0020` | `NULL AS svVar` | the pattern is not recognized, so the stage variable is not converted at all |
| `SSC-EWI-DS0022` | `ROW_NUMBER() OVER (PARTITION BY keys ORDER BY 1)` for a vertical `PxPivot` | a real `ORDER BY` |

Find the order DataStage used:

1. Follow the input link back from the Transformer (`Partner`) to the nearest upstream **`PxSort`**. Its key columns, in order, with their ascending or descending setting, are the row order.
2. Check for a `PxSort` with a **key change column** (`keyChange`): a stage variable that tests `Lnk.keyChange = 1` restarts at each new key.
3. If there is no upstream sort, DataStage did not define an order either. Ask the user whether the value is visible downstream (a counter written to a target column is). If it is, choose the order together; if it is not, any deterministic column is fine.
4. Check how the stage ran. A stage that ran in parallel with several partitions kept one counter **per partition**, so the original result depended on the partition count. Confirm with the user which result they want.

Common self-referencing patterns:

| DataStage stage variable | Snowflake |
|---|---|
| `svCounter = svCounter + 1` | `ROW_NUMBER() OVER (ORDER BY <sort keys>)` |
| `svN = IF Lnk.keyChange = 1 THEN 1 ELSE svN + 1` | `ROW_NUMBER() OVER (PARTITION BY <key columns> ORDER BY <sort keys>)` |
| `svTotal = svTotal + Lnk.AMOUNT` | `SUM(AMOUNT) OVER (ORDER BY <sort keys> ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)` |
| `svPrev = Lnk.COL` read before it is reassigned, to compare with the previous row | `LAG(COL) OVER (ORDER BY <sort keys>)` |
| `svGroup = MOD(svCounter, 5)` | `MOD(ROW_NUMBER() OVER (...), 5)`; keep the counter in the same CTE so both agree |

```sql
-- Before (SSC-EWI-DS0019)
SUM(1) OVER (ORDER BY 1 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS svCounter

-- After: ordered by the keys of the upstream PxSort
ROW_NUMBER() OVER (ORDER BY SERLD_ITEM_ID ASC, EVENT_ID ASC) AS svCounter
```

Stage variables are evaluated in the order they are declared, and a later one may read an earlier one. Keep that order inside the CTE.

## Joins, Lookups and Funnels

**Lookup (`PxLookup`).** The main link is the stream; the reference link is the lookup table. What happens when the key finds nothing is set on the **input pins** of the stage as `LookupFail` and `ConditionNotMet`: `fail`, `continue`, `drop` or `reject`. Read the value from the pin whose link is the one being looked up.

| `LookupFail` | Snowflake |
|---|---|
| `continue` | `LEFT JOIN` the reference; reference columns come back NULL |
| `drop` | `INNER JOIN` |
| `reject` | `LEFT JOIN`, with the unmatched rows (`WHERE ref.key IS NULL`) as the reject output model |
| `fail` | `LEFT JOIN` plus a dbt test that no row is unmatched (`not_null` on a reference key), so the run fails |

A DataStage lookup returns one reference row per key. If the reference table has several rows per key, reduce it first, otherwise the join multiplies rows:

```sql
ref AS (
   SELECT *
   FROM {{ ref('stg_raw__ref_table') }}
   QUALIFY ROW_NUMBER() OVER (PARTITION BY KEY_COL ORDER BY <reference sort or UPDATED_AT DESC>) = 1
)
```

**Join (`PxJoin`).** The stage's join type (inner, left outer, right outer, full outer) is in its properties. Join keys are the key columns on the input links. Check that both sides are sorted on the key in DataStage; the Snowflake join does not need it.

**Funnel (`PxFunnel`).** A funnel unions its inputs in link order: `UNION ALL`, one arm per input link. A funnel in `Sort` mode orders the result by its keys. `SSC-EWI-DS0003` is raised when the converter fails on a stage; for a funnel the reason in the marker is "PxFunnel must have at least one arm query", which means no arm converted, usually because the stages upstream are themselves unsupported. Resolve the upstream stages first, then write one `SELECT` per arm with the same column list, in the order of the funnel's input links.

**Remove duplicates (`PxRemDup`).** `SSC-FDM-DS0007`: the stage keeps one row per key, and the property `Duplicate To Retain` says first or last. When no upstream sort exists, which row survives is not guaranteed in either system. Use `QUALIFY ROW_NUMBER() OVER (PARTITION BY <keys> ORDER BY <sort keys>) = 1` with the sort keys DataStage used, and tell the user when there are none.

## Transformer Reject Links

A Transformer output link with `Reject "1"` receives the rows no other output link took, or rows that raised an error. `SSC-EWI-DS0017` ("Pending translation for … 'Reject'") means the converter wrote the other outputs and not that one.

- **Rows that matched no constraint.** The reject model is the same input with `WHERE NOT COALESCE(<constraint 1>, FALSE) AND NOT COALESCE(<constraint 2>, FALSE) …`, using the `ParsedConstraint` of every non-reject output link. `COALESCE` matters: a constraint that evaluates to NULL is not true, so no regular output takes the row, but a plain `NOT (NULL)` is NULL and would drop it from the reject model too. In DataStage, an output link with an empty constraint takes every row, so the reject link then receives none.
- **Rows that raised an error** (a failed conversion or null handling error). Snowflake does not report row-level errors in a select. Use the `TRY_` variants (`TRY_TO_NUMBER`, `TRY_TO_TIMESTAMP_NTZ`) and send the rows where the result is NULL but the input was not to the reject model.
- If nothing consumes the reject link (it ends in a `PxPeek` or has no partner), drop it and keep a comment saying so.

## Connector Write Modes

A target connector's `WriteMode` decides how rows reach the table. `SSC-EWI-DS0024` says the connector uses `WriteMode 4` (update then insert) with user-defined SQL the converter could not read, so it generated `incremental_strategy='append'`. An append drops the update, so a re-run duplicates rows.

Update-then-insert is a merge. Read the `UpdateStatement` in the connector's `XMLProperties`:

```sql
UPDATE ORDERS SET STATUS = :STATUS, UPDATED_AT = :UPDATED_AT WHERE ORDER_ID = :ORDER_ID
```

- the columns in `WHERE` become `unique_key`
- the columns in `SET` become `merge_update_columns`

```sql
-- Before
{{ config(materialized='incremental', incremental_strategy='append', unique_key='ORDER_ID') }}
!!!RESOLVE EWI!!! /*** SSC-EWI-DS0024 - … ***/!!!

-- After
{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key=['ORDER_ID'],
    merge_update_columns=['STATUS', 'UPDATED_AT']
) }}
```

The insert SQL gives the column list for new rows. Check it matches the model's columns.

Other write modes: `0` insert maps to `append` (or `table`), and a mode with a delete maps to `delete+insert`. Confirm the mode numbers in the connector's properties.

## Unsupported Stages

`SSC-EWI-DS0002` marks a stage the converter cannot convert. The model holds the marker and the original `DSRECORD` as comments, and nothing to select from. Downstream models still `ref()` it, so the fix has to give it the same name and columns.

First read the stage's output pins: their `Columns` are the contract downstream models rely on.

| StageType | What it does | What to do |
|---|---|---|
| `PxPeek` | writes rows to the log for debugging | Delete the stage model and point its consumers at its input. Keep a comment saying a peek was removed. |
| `PxColumnGenerator` | adds columns whose values come from a generator (constant, cycle, random) | `SELECT *, <value> AS <column>` using the generator settings in the stage's properties. With no settings the columns are NULL. |
| `PxLookup`, `PxJoin` | see Joins, Lookups and Funnels | Rewrite as joins. |
| `OracleConnectorPX` | a connector with settings the converter does not read (blobs, custom SQL) | Read the `SelectStatement` or the table and write the staging model by hand. For a blob column check that Snowflake `BINARY` is big enough, and say what was done with the value. |
| `XMLStagePX` | the Hierarchical Data (XML) stage; its assembly has `Parse` or `Compose` steps | **Parse** (XML to rows): `PARSE_XML(col)`, then `XMLGET(xml, 'Element', 0):"$"::VARCHAR` for text and `LATERAL FLATTEN(input => xml:"$")` for repeating elements. **Compose** (rows to XML): Snowflake has no native XML serializer. Build the document with string functions or a UDF, and aggregate repeating elements with `LISTAGG`. Read the assembly to learn the element names and nesting. |
| `JavaStagePX` | runs a Java connector (often blob extraction or file output) | Replace with a Snowpark or Java UDF or procedure, or move the step out of the pipeline. Mark `needs-user` when the Java code is not in the export, since its behavior cannot be derived. |

When a stage cannot be rewritten from what the export contains, mark the element `needs-user`, keep the original `DSRECORD` as comments, and say which input is missing. Do not replace the stage with an empty `SELECT`.
