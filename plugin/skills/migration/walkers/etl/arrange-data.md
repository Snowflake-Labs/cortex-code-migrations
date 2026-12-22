# Arrange ETL data

`arrangeEtlData` for one ETL unit on `etl_flow: validate`, after `seedEtlTests`: ready the
unit's own tables for the comparison. No person confirms anything here; the interactive
arrange skill is not this card.

Run the step's `run` as given (op `arrange`). The op reads the seeded YAML, then:

- counts each table the unit reads on the source and on Snowflake, and writes neither;
- empties each sink the unit replaces: `TRUNCATE` on Snowflake (a dynamic table is skipped), and a
  reset of the source side on a testbed `AIMSBX_TB_*` catalog;
- resets a sink in the unit's own pair (`etl_sandbox: true`) with the pair's `reload_tables`,
  both halves at once, and fails unless both then hold the same rows;
- leaves a `target_prestate: source` sink as it is on both sides.

A sink is touched only when the unit's `dependsOn` records it writing that table, and never
while another walker claims it (a sink in the unit's own pair is no one else's). Anything left as is is listed in `arranged.unread`. Each sink
emptied on Snowflake gets a `validateData` note on its own table unit, since that table's data
results no longer describe what it holds.

On a pass it records the task and replies with the next step (`arranged` is what it read and
emptied).

The tables the unit reads belong to other units, which load them. Never call `migrate_data`,
never `INSERT`, `TRUNCATE` or `UPDATE` them, and never run DML through `query_source`. Do not
edit the YAML.

## If the arrangement fails

Do what `fix` says. A failure from the checks carries `guard`:

| `guard` | Meaning |
|---|---|
| `READ_TABLE_EMPTY` | A table the unit reads has no rows on the source or on Snowflake. |
| `READ_COUNT_MISMATCH` | A table the unit reads holds different row counts on the two sides. |
| `DEPENDENT_TABLE_MISSING` | A table or view the unit reads is not on Snowflake yet. Wait for its own unit to deploy it. |
| `SOURCE_SINK_NOT_EMPTY` | A sink the unit replaces holds rows on the customer's live source. Nothing here writes the source. |

None is a question to a person: each is a wait on the table named, or an escalation, as `fix`
says. Nothing is written once a check fails.

An error starting `NOTHING_ARRANGED` means no table was read, emptied, reset or left as is on
purpose; it lists the tables that could not be named. Nothing was written: escalate, as `fix`
says. A seed that names no table (`sink: none`, or a files comparison) has nothing to arrange
and completes.
