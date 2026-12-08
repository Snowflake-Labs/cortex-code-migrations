---
name: configure-sandbox-profile
description: Configure the authoritative sandbox profile and database bindings for migration execution.
license: Proprietary. See License-Skills for complete terms
---

# Configure sandbox profile

For non-Snowflake sources: the sandbox profile (`--profile`) and database
bindings deploy/migrate/validate run on.

## Step 1: Explain what this step configures

In a sentence or two of your own, tell the user what the **sandbox profile** is: the source and Snowflake connections and database bindings (source → Snowflake databases) every deploy/migrate/validate/test run uses, so they hit a sandbox, not production. They confirm it before saving and can change it in Settings.

A source connection is **required**, even for synthetic test data:
deploy, migrate and validate read from it. Say so if asked to skip it,
unless `configure()` shows `migration_scope: deploy_only` (Deploy-only).
`no-source-project.md` overrides Steps 3-6.

A profile names its bindings file (`--database-bindings`); editing one
changes every profile using it. A profile for some databases binds a copy
keeping their code's tokens. A run's scope isn't a profile's.

## Step 2: Choose the sandbox profile name

Ask via `ask_user_question` (`multiSelect = false`) to use `sandbox` or type
another name. Read `configure()` first: ask any Step 3 connection question in
this same card.

If `.scai/config/profiles.local.yaml` has this name, ask whether to replace
it (in Step 6) or pick another.

## Step 3: Resolve source and target connections

Call `configure()` and read `source_connection` and `snowflake_connection`.
A `snowflake_connection_chosen: no` line means project init only signed in
with that connection and the user never picked it: treat the Snowflake
target as **missing**.

Show this **verbatim** first, asked anything or not:

> **Use a non-production instance.** Connect to a dev, test, or sandbox
> database — not production. Migration operations can introduce significant
> query load, long-running reads, and potential locking on the source database
> during data migration and validation phases.

**Both already set:** do **not** ask about either connection here. Say the
sandbox will use **Source:** `<source_connection>` and **Snowflake:**
`<snowflake_connection>`, confirmed before saving, then go on to Step 4.

**One or both missing:** ask only for the missing ones, one question each
(`multiSelect = false`), in the Step 2 card:

1. **Source connection** — existing source connections for this dialect.
   Always include **Create a new connection** last. **Never** offer "no
   source connection", "synthetic only", or "skip".
2. **Target Snowflake connection** — existing Snowflake connections (a
   not-chosen `snowflake_connection` among them, never recommended), a
   `last_used_snowflake_connection:` first as `<name> (recommended)`,
   description "Last used": only a recommendation, so save nothing until
   the user picks. Always include **Create a new connection** last.

On **Create a new connection**, load its skill (source: the dialect's, as
mapped in `configure-source-connection.md`; Snowflake:
`../connection/snowflake-connection/SKILL.md`), then re-read `configure()`
and re-ask.

No source connection yet: stop until there is one.

## Step 4: Bind each source database the code covers

Bind exactly the source databases the registered code lives in. Never list
the connection's databases, run a catalog query, or ask which are in scope: a
database with no registered code is never offered and never bound.

One source connection covers every database here: never ask for, or create,
a connection or profile per database.

Call `list_source_databases()`; if it fails, stop. Nothing registered: stop.
Tell the user to add or extract code first. Each entry's `token` keys the
bindings file. A `placeholder` entry (`defaultdb`, `database_unspecified`)
or `unitsWithoutDatabase` is code with no database part: bind it to the
source connection's default database (`scai connection list -l <dialect>
--json`) and show it in the Step 6 recap.

Suggest a target per database: its `configure()` `snowflake_targets:` entry,
else `snowflake_database:` for the first, else the entry's `suggestedTarget`
(an unbound placeholder has none: the default database's name).
When the result has `databasePrefix` (a shared account), every target,
suggested or typed, must start with it: prepend it to any that doesn't.
Then one `ask_user_question` with one question per database with code
(`multiSelect = false`), headed by the source database: suggested target
labelled **(recommended)**; freeform override allowed. Reject duplicate
targets; re-ask on conflict.

When the result has `etlTarget`, add one more question in that card:
"Which Snowflake database should the ETL packages deploy into?", suggesting
its `boundTarget`, else `snowflake_database:`, else the first target, as
**(recommended)**. A binding profile passes scai no `-d`, so ETL deploys
take their database only from this `snow:` entry.

## Step 5: Check the target DBs

For each target, run `SHOW DATABASES LIKE '<TARGET>'`. It exists only if a
returned `name` equals it exactly (upper-cased if unquoted): `LIKE` ignores
case and `_` is a wildcard. Create nothing yet: missing ones go to the
recap. If the check fails, stop with remediation.

For existing targets, call
`configure(check_target_tables="<token>=<TARGET>,…", check_target_connection="<snowflake>")`
and carry each `target_database_exists:` line to the recap: what deploy
replaces there. On `unavailable: …`, say the check didn't run. Any
target missing: add `check_create_database=true`.

## Step 6: Confirm, persist, and complete

Show a recap (name, description, source connection, Snowflake connection,
bindings file, each source database and its target, targets to create,
warning on `create_database: denied` here and on the save option), and
each `target_database_exists:` line that replaces something, adding "_Deploy
overwrites these objects; their code and rows will be lost._"

Per existing target deploy replaces something in, or whose check couldn't
run, ask a separate yes/no naming the database and what deploy replaces:
**Replace these objects in <DB>** /
**Pick another target** (back to Step 4). Never answer it yourself: with no
person to answer (autonomous too), stop and escalate it. A target is never bound silently: not the same-name default either.

Then ask **Yes, save profile** / **Change something**. On
**Change something**, ask what to change; for a connection, ask the Step 3
question for that connection (the current one first, labelled **current**,
**Create a new connection** last), then show the recap again. Re-run Step 5
after changing the Snowflake connection or a mapping. Only after Yes:

1. Create no database: item 5 creates each missing target from its
   converted DDL, collation included. On a
   `target_database_status_<db>: error`, stop with its remediation.

2. Write `.scai/bindings/database-bindings.yaml` (convert generates it);
   both maps key on convert's token:

   ```yaml
   source:
     <token>: <SOURCE_DB>
   snow:
     <token>: <TARGET_DB>
   ```

   AIM reads only this file, so every profile points at it: edit it in
   place. Per database with code keep its `source:` entry (a
   placeholder's is the connection's default) and set `snow:` to the
   confirmed target, and `snow: <etlTarget.token>:` to the ETL answer
   (no `source:` entry for it). Drop `source:` and `snow:` entries for databases with
   no registered code only after the Step 4 inventory is complete; else keep
   them all. Never replace the file with a source→target-only list, or
   drop a database with code to fit one profile.

3. Create the profile:

```bash
scai profile create <name> \
  --source-connection <source> \
  --snowflake-connection <snowflake> \
  --database-bindings .scai/bindings/database-bindings.yaml \
  --sandbox \
  --description "Sandbox profile for <project-name>: AIM's deploy, migrate, validate and test connections."
```

To replace a name, `scai profile remove <name>` first.

4. `scai profile set-default <name>`

5. Persist profile **and** connections, never `snowflake_database`
   (the bindings file holds the targets):

```
configure(sandbox_profile="<name>", source_connection="<source>",
  snowflake_connection="<snowflake>", ensure_target_database=true,
  confirm_existing_targets="<DB>,…")
```

`confirm_existing_targets` lists only existing databases the user said yes to; configure refuses any other.

## Deploy-only

`migration_scope: deploy_only` has no source database; the profile is
Snowflake-only. The steps above change:

- Steps 1 and 3: leave the source out; ask only for Snowflake.
- Step 4: bind as usual. Keep each `source:` entry convert wrote; a
  placeholder binds to its own name.
- Step 6: omit `--source-connection` from `scai profile create` and
  `source_connection` from `configure`.

Return to the parent setup skill.

This task is locked: no skipping, no `configure(tasks=…)` opt-out.
