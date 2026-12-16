---
name: etl-database-ingestion-config
description: Author, edit, or skip database-ingestion-config.json before an SSIS or Informatica conversion. Skip leaves conversion unchanged. An invalid file stops conversion and names the JSON path. Triggers: database ingestion config, which tables to land, landing database, configure change tracking, configure CDC.
parent_skill: convert
license: Proprietary. See License-Skills for complete terms
---

# Database ingestion config

## On Entry

Tell the user:
> **Database ingestion config** — this file is optional and it is read at conversion time. Skip it and relational objects keep their converted names. I'll write `source/_etl/database-ingestion-config.json` only after you choose the rules and the validator accepts them.

## Step 1: Ask

Ask via `ask_user_question` (`multiSelect = false`):

> "Relational sources can be selected for Snowflake landing before conversion. What should I do with `database-ingestion-config.json`?"
>
> 1. **Author** — write a new schema 1.0 file.
> 2. **Edit** — load the file that is already there.
> 3. **Skip** — leave conversion unchanged.

**Wait for the user's response — do not proceed until they choose.**

**Skip:** leave the directory untouched. Tell the user conversion will not classify relational objects as ingestion, then return to [../SKILL.md](../SKILL.md) Step 3.

**Edit when `source/_etl/database-ingestion-config.json` is absent:** say so and ask again with Author and Skip only.

The engine reads exactly one file of that name under `source/_etl/`. Write that path.

## Step 2: Snowflake connection and target database

On **Author** or **Edit**, settle the Snowflake target before asking for any field. `landing.database` is a Snowflake database, and conversion has not asked for a connection or target yet: setup asks for them after conversion. Never take a connection that `configure()` resolved on its own, such as the TOML default, as the user's choice.

Follow [../../setup/configure-snowflake-target.md](../../setup/configure-snowflake-target.md) Step 1 and Step 2 and ask both questions there. Then confirm the two values via `ask_user_question` (`multiSelect = false`) with **Yes, continue** and **Change something**:

> Snowflake connection: `<connection>` · Target database: `<database>`. Correct?

Once the user confirms, persist them in one call, passing `snowflake_database` only when none was set or the user changed it:

```
configure(snowflake_connection="<name>", snowflake_database="<db>")
```

Skip that skill's recap, metadata checks and deploy steps: setup runs them after conversion and shows these values again there.

## Step 3: Collect the document

Load [references/schema.md](./references/schema.md) and collect only the fields the user names. Leave out a field they did not ask for, including engine defaults. When you ask for `landing.database`, offer the target database from Step 2 as its default.

## Step 4: Validate, then write

From this skill's `scripts/` directory, validate before the file is written:

```
python3 database_ingestion_config.py validate -
```

Pass the JSON on stdin. On failure the script prints one message that includes the JSON path. Show that message, correct the document, and validate again. Conversion stays at this step while the on-disk file is invalid.

On an edit, confirm the rewrite kept the user's fields:

```
python3 database_ingestion_config.py round-trip source/_etl/database-ingestion-config.json
```

Keys that were present stay present. Keys they did not set stay absent. Write the file only after validate exits 0.

## Step 5: Return

Tell the user whether the file was written, edited, or skipped, and the path when one exists. Return to [../SKILL.md](../SKILL.md) Step 3. Conversion is that skill's next step.
