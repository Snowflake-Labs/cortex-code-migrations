---
name: validate-etl-arrange
description: Interactive arrangeEtlData on the ETL validate flow. Check the tables one ETL unit reads, empty the sinks it replaces, and advance.
parent_skill: migrate-objects
license: Proprietary. See License-Skills for complete terms
---

# Validate-flow ETL Arrange

Ready one seeded ETL unit's tables for its comparison. This is the interactive executor of
`arrangeEtlData`; a walker follows `walkers/etl/arrange-data.md` instead. The test YAML comes
from `seedEtlTests` under `{ARTIFACTS_PATH}/etl-test/`. Do not edit it.

## Step 1: Arrange

Run:

```text
setup_sandbox(mode="etl_arrange", where="id = '{ETL_ID}'")
```

The tool runs only while the unit is at `arrangeEtlData`, and only with a sandbox profile: a
`SANDBOX_PROFILE_REQUIRED` refusal means `configureSandboxProfile` is not done yet, so finish that setup step
and run it again. It reads the seeded YAML, then:

- counts each table the unit reads on the source and on Snowflake, and writes neither;
- empties each sink the unit replaces: `TRUNCATE` on Snowflake (a dynamic table is skipped), and a
  reset to its generated rows when the source side is a testbed `AIMSBX_TB_*` catalog;
- leaves a `target_prestate: source` sink as it is on both sides.

It touches a sink only when the unit's `dependsOn` records it writing that table. Anything it
left as is is listed in `arranged.unread`; show that list to the person. Row counts are read on
SQL Server sources only.

## Step 2: When a check fails

Nothing is written once a check fails. Act on the `guard` it names:

| `guard` | Action |
|---|---|
| `READ_TABLE_EMPTY` | A table the unit reads has no rows on one side. When the source has rows, load them with `migrate_data` on that **table** code unit (its `migrateData` task). Only when the source is empty too, ask the person whether to insert the same deterministic literal rows on both sides. |
| `READ_COUNT_MISMATCH` | The two sides of a read table differ. Reload the Snowflake side with `migrate_data` on that table unit. Never copy source rows into Snowflake by hand (`INSERT ... VALUES` built from a source query). |
| `SOURCE_SINK_NOT_EMPTY` | A sink the unit replaces holds rows on the live source. Ask the person to empty it; scai never writes the source database. |

If `migrate_data` reports the project as schema-only, or needs data-migration infrastructure
that is not set up, stop and tell the person the read tables cannot be loaded yet. Then run
Step 1 again.

Never call `migrate_data` for a sink, and never run DML through `query_source`.

### Source side run by a launcher on Snowflake

When the source side is an `external_command` launcher whose pipeline reads and writes a
**Snowflake** database (Apache Hop on Workload 4), both sides are Snowflake and the tool counts
nothing. Run every statement with `snow sql -c <snowflake_connection>`, qualified by the bound
database:

- make each read table equal with `INSERT INTO <target_db>.DBO.<TABLE> SELECT * FROM <source_db>.DBO.<TABLE>`
  after a `TRUNCATE` of the **target** read table;
- `TRUNCATE` a replace sink on **both** databases;
- leave a `target_prestate: source` sink on both databases.

The source read table is the pipeline's live input: read its count, and never `TRUNCATE` it or
insert literals into it.

## Step 3: Confirm and advance

Show the person the read counts, the emptied sinks, each in-place sink's source row count and
`arranged.unread`. An empty `target_prestate: source` sink only tests what the unit writes into
an empty table: say so. Then run:

```text
transition_status(status="advance", task="arrangeEtlData", outcome="completed", where="id = '{ETL_ID}'")
```

The machine then routes to `validateEtl`. Read its skill (the advance result's `skillPath`) and
follow it from its Step 1 pre-flight (`--check-env`). It takes `{PLATFORM_ID}` from
`source.platform`; a unit with none (Apache Hop) uses the seed skill's Step 0 platform
(`apacheHop`).
