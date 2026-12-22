---
name: validate-etl-seed
description: Interactive seedEtlTests on the ETL validate flow. Seed the ETL test YAML, review its comparison settings with the person, and advance.
parent_skill: migrate-objects
license: Proprietary. See License-Skills for complete terms
---

# Validate-flow ETL Seed

Generate the ETL test YAML for one deployed ETL code unit and confirm its comparison settings
with the person. This is the interactive executor of `seedEtlTests`; a walker follows
`walkers/etl/seed-tests.md` instead. Arranging the tables is the next task, `arrangeEtlData`.
Do not advance or modify the stabilize flow's `etlSeed` task.

## Step 0: Resolve the unit

Read the registry entry and retain:

| Field | Use |
|---|---|
| `id` | `{ETL_ID}` in CLI and registry filters |
| `files.artifacts.path` | `{ARTIFACTS_PATH}`; the YAML is written under `{ARTIFACTS_PATH}/etl-test/` |
| `source.platform`, else `extensions.sourcePlatform` | Source platform (`apacheHop` for Apache Hop, `pentaho` for Pentaho; either may be recorded only on the extension) |
| `files.source.path` | Source definition filename |

The machine enforces the preconditions: the unit is deployed, the procedures its parts EXECUTE
pass `runTests`, and the packages they Execute pass `validateEtl`. When `next_task` names one of
those as the blocker, finish it first; do not seed around it.

## Step 0b: Platforms without a native executor (Apache Hop, Pentaho, …)

When the platform is neither `ssis` nor `informatica` (for example `apacheHop`), the source
side runs through a launcher the user owns. `.scai/settings/test_config.yaml` must declare it
**before** Step 1; the seeder reads it once per run and otherwise skips the unit as
`UnsupportedPlatform`.

If the section is missing, add it.

**Apache Hop:** scai ships the launcher (`hop_run_launcher.py`); `{launchers_dir}` resolves to the
directory it is installed in, so never write a repository or install path for it. Ask the user only
for their own Hop install: the Hop directory (`HOP_HOME`, the one holding `hop-run.sh`, or
`hop-run.bat` on Windows), a Java 17+ home for Hop 2.x (`HOP_JAVA_HOME`), the Hop project and
environment whose connection metadata points the pipeline at their database, and the Hop config
folder that registers them (`HOP_CONFIG_FOLDER`; Hop's default is `$HOP_HOME/config`, and the
launcher passes only what `env:` lists, so a folder set in their shell must be written here). Hop's own metadata
holds the JDBC settings and credentials; do not invent them. On Windows use `python` instead of
`python3`.

```yaml
validation_database: <migration target database: where the converted pipeline writes>
etl_source_isolation_strategy: none   # no SQL Server / Teradata source to isolate
external_command:
  side: source
  timeout_seconds: 600                # launcher contract: wait for exit, read {status_file}
  writes_to: <snowflake | source>     # where the pipeline's tables live (below)
  command: [python3, "{launchers_dir}/hop_run_launcher.py", --job, "{job}", --params, "{params_file}", --status, "{status_file}", --timeout, "{timeout}", --unit, "{unit_id}"]
  env:                                # the child does not inherit the harness environment
    HOP_HOME: <Apache Hop install directory>        # or HOP_RUN: <path to hop-run.sh>
    HOP_JAVA_HOME: <Java 17+ home>                  # Hop 2.x refuses older Java
    HOP_PROJECT: <Hop project>
    HOP_ENVIRONMENT: <Hop environment>
    HOP_CONFIG_FOLDER: <Hop config folder>         # omit when it is $HOP_HOME/config
    HOP_RUNCONFIG: local
  database_params:                    # only when the Hop connection names its database by a variable
    <Hop variable>: <database token>  # e.g. TT_SQL_DATABASE: defaultdb
```

`database_params` points the user's job at the database the comparison reads: each run passes the
token's bound `source:` database (a testbed project's `AIMSBX_TB_*` catalog) to the launcher as that
Hop variable. Add it when the user's Hop connection takes its database name from a variable (ask
which one; it is in their Hop connection or environment). Without it the job keeps the database its
own metadata names, which on a testbed project is not the one holding the generated rows.

`writes_to` is where the comparison reads the original pipeline's tables: `snowflake` when the
user's pipeline reads and writes a Snowflake database, `source` when it writes the source database
behind the project's source connection. Take it from what the user said about their pipeline; ask
when they have not said. It matters most when the project also has a source connection, which
would otherwise be used.

The launcher writes Hop's full output to `hop.log` beside the unit's `status.json` (its path is
the status file's `log_path`); read it first when the source side reports FAILED.

**Pentaho Data Integration (Kettle):** scai ships the launcher (`pentaho_run_launcher.py`): `.ktr`
transformations run with `pan.sh`, `.kjb` jobs with `kitchen.sh`. Ask the user only how their PDI is
reached: a long-lived container (`PDI_CONTAINER`, default `pdi`; the job is copied in with `docker cp`
and run with `docker exec`) or a local install (`PDI_HOME`, the `data-integration` directory holding
`pan.sh`). PDI's connection variables (`${MSSQL_HOST}` and so on inside the `.ktr`) come from the
user's `kettle.properties` under `KETTLE_HOME`, not from this file; do not invent them.

```yaml
external_command:
  side: source
  timeout_seconds: 600                # PDI takes 20-30 s to start under amd64 emulation
  writes_to: <snowflake | source>
  command: [python3, "{launchers_dir}/pentaho_run_launcher.py", --job, "{job}", --params, "{params_file}", --status, "{status_file}", --timeout, "{timeout}", --unit, "{unit_id}"]
  env:                                # the child does not inherit the harness environment
    PDI_CONTAINER: <container name>   # or PDI_HOME: <data-integration directory>
    PDI_OPTIONS: <optional, e.g. -Duser.timezone=UTC>
```

The launcher writes PDI's full output to `pdi.log` beside the unit's `status.json`. Validate with
`scai test etl-validate --platform pentaho`.

**Oracle Data Integrator (ODI 12c):** scai ships the launcher (`odi_run_launcher.py`) beside the others;
it runs the unit's scenario with the agent's `startscen.sh`. Its job is the unit's project export,
and it reads the scenario name and version from it. Ask the user only for their own ODI agent:
the agent domain folder (`ODI_DOMAIN_HOME`), or the `startscen.sh` command itself (`ODI_STARTSCEN`,
which may be a command prefix that runs it on the agent host); the agent instance name
(`ODI_INSTANCE`); the agent URL (`ODI_AGENT_URL`, to run on a running agent, or omit to run in
startscen's own JVM); and the execution context code (`ODI_CONTEXT`, default `GLOBAL`). When the
export carries no scenario or more than one, also ask for `ODI_SCENARIO` (and
`ODI_SCENARIO_VERSION`). The ODI topology holds the data servers and credentials; do not invent them.

```yaml
external_command:
  side: source
  timeout_seconds: 600
  writes_to: snowflake                # the only value that works for ODI today
  command: [python3, "{launchers_dir}/odi_run_launcher.py", --job, "{job}", --params, "{params_file}", --status, "{status_file}", --timeout, "{timeout}", --unit, "{unit_id}"]
  env:
    ODI_DOMAIN_HOME: <agent domain folder>        # or ODI_STARTSCEN: <startscen.sh command>
    ODI_INSTANCE: <agent instance name>
    ODI_AGENT_URL: <agent URL>                    # omit to run in startscen's own JVM
    ODI_CONTEXT: <execution context code>         # omit for GLOBAL
```

`ODI_RUNTIME.md` beside the launcher lists what the ODI install must provide and what fails
without it. The `etl-validate` source side reads Teradata, SQL Server or Snowflake, not Oracle: when
the job's tables live in Oracle, tell the user this unit cannot be compared yet rather than setting
`writes_to: source`.

**Any other platform:** ask the user for the launcher command that runs their pipeline against
its own database, in the same shape (`command: [<launcher>, --job, "{job}", ...]`, optionally a
`check_command:` probe). The command is theirs; do not invent one.

With this section, `scai test seed` and `scai test etl-validate` need **no source connection**: do
not pass `-s` and do not ask for a SQL Server login. Source and target table names resolve through
`.scai/bindings/database-bindings.yaml` (`source:` is the database the pipeline itself writes,
`snow:` is the migration target). The runner requalifies every comparison **target** into
`validation_database`, so it must be the `snow:` database, never the one the original pipeline
writes. Confirm the two differ; a Snowflake source that resolves onto its own target fails the
comparison instead of passing it. The bindings file maps databases only: when the original pipeline writes a different **schema** than the CUR records (ODI: CUR `ODI_A19_TGT`, pipeline `ODI_LOCAL_TGT`), add `source_schema_bindings: {<CUR schema>: <original schema>}` (bare names) to `test_config.yaml`; it moves only the original-side schema, never the target.

## Step 1: Seed the test YAML

Run:

```bash
scai test seed --where "id = '{ETL_ID}'"
```

If a YAML already exists, preserve hand-edited comparison settings:

```bash
scai test seed --where "id = '{ETL_ID}'" --append
```

The seeder derives source→target table pairs from CUR write dependencies and writes the YAML beneath the registry's `files.artifacts.path`, not beneath an ID-named directory. Do not invent pairs unless the reported skip reason has been investigated and the user confirms the missing pair.

Handle skips at their cause:

| Skip reason | Action |
|---|---|
| `NoWriteDependencies` | Confirm conversion/assessment is complete and whether the unit writes tables. |
| `MissingDependency` | Register or resolve the missing write dependency. |
| `MissingCanonicalName` | Correct the dependency registry entry. |
| `UnknownFormat` / `PendingFormat` / `MixedFormat` | Finish conversion and deployment for routable parts. |
| `NoArtifactsPath` | Correct the unit's conversion/deployment registration. |
| `UnsupportedPlatform` | Configure the project `external_command` opt-in or treat the unit as out of scope. |
| `PackageDatabaseUnresolved` | Deploy refuses this package too. Set its registry `target.database` to the catalog it deploys into, or add the missing binding, then deploy and seed again. |
| `NoExecutableEntryPoint` / `NoEligibleParts` (reason codes `no_executable_entry_point` / `no_eligible_parts`), on an Informatica mapping | A mapping runs only inside its workflow, and the workflow unit is seeded and validated, so the mapping is validated through its workflow. Finish it as excluded and name the covering workflow in the reason. Run `transition_status(status='advance', task='seedEtlTests', outcome='excluded', reason='validated through <workflow id>', where="id = '{ETL_ID}'")`; the unit's walk ends there. Without a covering workflow, treat `NoEligibleParts` as unfinished conversion or deployment. |

## Step 2: Review comparison settings

Open `{ARTIFACTS_PATH}/etl-test/<name>.yml` and read it. **Do not edit it**: not by the edit tool,
not by a script. The seed derives every setting from the registry and the converted unit, so a
setting that is wrong or missing is a seed gap to report, not a line to add.

A unit that writes no table (a File System Task or Foreach package, or a Hop pipeline that only checks rows, run by the launcher) is seeded with `comparison.sink: none` and no `comparison.tables`. It passes when both of its execution branches succeed, so it has no table pairs, keys or exclusions: skip to Step 3. A seed that leaves `comparison.tables: []` with a warning is not sink-less: stop and report the tables the unit writes.

What the seed fills on each `comparison.tables[]` entry:

1. `index_columns`: the table's primary key, else the columns the converted unit's write matches
   rows on (an upsert or merge key; a versioned dimension's key and version). With neither, it
   leaves the key out and the comparison keys rows on every compared column; that is correct, so
   do not add one.
2. `target_index_columns`: only when the target key names differ.
3. `source_columns` / `target_columns` exclusions: the clock columns the converted unit declares
   (a slowly changing dimension's validity and audit dates) and the testbed's load-time defaults.
   `excluded_columns` is not a valid v2 table-entry key.
4. `target_prestate: source`: on a sink whose run keeps the table's existing rows (below).

If a compared column holds a wall-clock value the seed did not exclude (a `GETDATE()` / `NOW()`
the converted unit does not declare), tell the user which column it is and that the comparison
will report it as different; do not add the exclusion yourself.

## Step 3: Confirm and advance

Show the person:

- seeded table pairs, or that the unit is seeded `sink: none`;
- keys and exclusions;
- any wall-clock column the comparison will report as different.

When `scai test seed` fails or skips the unit for a reason the table above cannot clear, report
the exact reason and offer to `escalate` it; do not hand-write the YAML.

Only after the YAML contains non-empty `comparison.tables` or declares `comparison.sink: none`,
and the person accepts the settings in a reply (their message in a later turn, never your own
conclusion that the settings look right), run:

```text
transition_status(status="advance", task="seedEtlTests", outcome="completed", where="id = '{ETL_ID}'")
```

Until then, end your turn on the question and leave `seedEtlTests` started.

The machine then routes to `arrangeEtlData`. Read its skill (the advance result's `skillPath`)
and follow it.

For Informatica, collect unresolved `pmcmd_path`, service, and domain values without writing
credentials into committed configuration. `validateEtl`'s pre-flight (`--check-env`) verifies them.
