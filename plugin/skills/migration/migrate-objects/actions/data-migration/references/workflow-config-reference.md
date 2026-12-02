# Workflow YAML Configuration Reference

> **Field naming:** Use **camelCase** for all workflow YAML keys (for example `targetPartitionSizeMb`, `whereClauseCriteria`, `trackDeletions`). The orchestrator accepts snake_case as a fallback for migration configs, but generated files and this reference use camelCase only.

## Top-Level Properties

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `schemaVersion` | String | No | Semantic version of this config shape (for example `"1"`, `"1.2"`). Omit for current defaults. |
| `tables` | `TableConfiguration[]` | Yes | Tables to migrate |
| `defaultTableConfiguration` | `TableConfiguration` | No | Shared defaults inherited by all tables |
| `affinity` | String | No | Routes every task of this workflow to workers whose affinity matches (exact and case-sensitive unless the worker's value contains `*`). Setup stamps the project-default affinity. The orchestrator stays without an affinity and claims every workflow. See [Affinity Reference](../../../../data-infrastructure/references/affinity-reference.md). |
| `preflight` | Boolean | No | When `true`, cap each table to one partition and load it into a transient `LIKE` copy of the target in a `PREFLIGHT_<workflowId>` schema (bounded dry-run). The real native targets must already exist. Default `false`. |
| `preflightKeepSchema` | Boolean | No | When `preflight` is `true`, skip cleanup so the transient schema remains for manual inspection; the user then drops it. Default `false`. |
| `exportDataGcsBucket` | String | No | BigQuery `export_data` only: GCS bucket name (no `gs://`) that `EXPORT DATA` writes to. `scai data migrate start` copies it into the local worker config as `export_data_gcs_bucket`, replacing any value already there. `extraction.externalStage` must point at the same bucket and prefix. Set with `scai data migrate generate-config --export-data-gcs-bucket <BUCKET>`. |
| `exportDataGcsPrefix` | String | No | BigQuery `export_data` only: path inside `exportDataGcsBucket`, copied into the worker config as `export_data_gcs_prefix`. Set with `--export-data-gcs-prefix <PREFIX>`. |
| `cleanUpTransientResources` | `"never"` \| `"on-success"` \| `"always"` | No | Delete intermediate stage files for this workflow after it finishes (`TASK_RESULTS` and any external stages used by extraction). Default `"on-success"`. Underscores are accepted (`on_success`). Set `"never"` to retain stage files for debugging. When the orchestrator runs in Iceberg metadata mode, the omitted-key default may be `"always"` instead — check your deployment profile if you rely on the default. |
| `comparisonConfiguration` | `{ tolerance, relativeTolerance }` | No | Tolerances of the metrics compare that checks a partition before [`synchronization.adoption`](#adopting-an-existing-target-synchronizationadoption) adopts it; same keys and defaults as the validation workflow's `comparisonConfiguration`. Neither set: absolute `0.001`. Only `relativeTolerance`: no absolute tolerance. Both: a pair passes if either does. Set `relativeTolerance: 1e-6` when adopting float or decimal columns. |
| `hashMd5Function` | String | No | **Teradata only**, for adoption `check: row`: the `HASH_MD5` UDF as `DATABASE.HASH_MD5`. Unset means `HASH_MD5` in the worker's default database. Any other source rejects the key. Edit it into the YAML; setup has no parameter for it. |
| `intervalHandling` | `"interval"` \| `"varchar"` | No | How PostgreSQL/BigQuery mixed-family interval columns are mapped. Default `"interval"`. Can be overridden per table. |
| `periodHandling` | `"period"` \| `"varchar"` | No | **Teradata only.** How PERIOD columns map. Default `"period"` (native Snowflake PERIOD). `"varchar"` is sized VARCHAR `begin*end` text. Overridable under `defaultTableConfiguration` or per table; most specific wins. Iceberg always stores PERIOD as `begin*end` text. Set the same value in the validation workflow. |

## Preflight (bounded dry-run)

Set top-level `preflight: true` for a **migration smoke test**: each table runs as a single partition; loads go to `LIKE` copies of the targets in transient schema `PREFLIGHT_<workflowId>`, not the configured production target, so the real targets must be deployed first. It is not full workload validation: small tables load in full, and other partitions are never read. Optional `preflightKeepSchema: true` retains the schema after the workflow for inspection; the user drops it afterwards.

**Not the same as** Preliminary migration type (`whereClauseCriteria` loads to real targets) or `scai data doctor` (infra health checks).

When a customer asks for a dry-run or pipeline test before full migration, offer preflight at Step 2a. Full agent guidance: [Advanced operations reference](../../../../data-infrastructure/references/advanced-operations-reference.md#preflight-workflows-bounded-migration-dry-run).

## Teradata: mixed charsets and `onUntranslatable`

**When:** Teradata extraction fails with **6701** / **5355** (mixed charsets in one row), or the customer asks how to handle **untranslatable** non-Unicode bytes during migration.

**Default:** omit `onUntranslatable` or set `"substitute"` under `defaultTableConfiguration` — untranslatable bytes become **U+FFFD** and migration continues.

**Strict mode:** per-table `"onUntranslatable": "fail"` when any untranslatable byte must abort the partition (Teradata **6706**).

Applies to **`regular`**, worker-side **TPT**, and **`write_nos`** (orchestrator-built `SELECT`; no DEA TOML keys). Detail: `dmvf/docs/data-migration-orchestrator/teradata-charset-extraction.md`.

```yaml
defaultTableConfiguration:
  onUntranslatable: substitute
  extraction:
    strategy: regular   # or write_nos + externalStage
tables:
  - source: { databaseName: ecommerce, tableName: mixed_charset_orders }
    target: { databaseName: TARGET_DB, schemaName: ECOMMERCE_TD, tableName: MIXED_CHARSET_ORDERS }
    columnNamesToPartitionBy: [order_id]
  - source: { databaseName: ecommerce, tableName: strict_audit }
    target: { databaseName: TARGET_DB, schemaName: ECOMMERCE_TD, tableName: STRICT_AUDIT }
    columnNamesToPartitionBy: [id]
    onUntranslatable: fail
```

```yaml
preflight: true
preflightKeepSchema: false
```

## Identity columns and `continueIdentityColumns`

**When:** a new insert on Snowflake reuses a migrated identity / auto-increment / `serial` key, a "Recreate target with identity starts" task failed, or the customer wants a table's generator left alone.

**Default:** the orchestrator treats an omitted key as **false**. `migrate_data(mode="setup")` writes **true** under `defaultTableConfiguration` for reload tables (`none`, `full-replace`, or no strategy) when the key is absent, and **false** on a table whose own strategy is incremental (`checksum`, `watermark`, …); an explicit value wins. `scai data migrate generate-config` omits the key.

**What it does:** each target identity or sequence-default column continues at the larger of the source's next value and `MAX(column) + 1`. On SQL Server the source value is `IDENT_CURRENT` plus one increment, so a source with gaps (`IDENT_CURRENT` 370, `MAX` 348) continues at 371. A SnowConvert `IDENTITY` column cannot change its `START` in place, so the table is recreated with the new `START`. While the target is still empty, before its first load, that copies nothing; after a load it copies the table, keeping rows, grants, constraints and foreign keys. A reload of the same source leaves it alone; an incremental run after the source moved recreates it again (a full copy), which is why incremental tables default off. Tables the orchestrator creates get a sequence default instead. Iceberg targets and preflight runs are skipped.

**Off is reported:** `migrate_data` `check` (in `warnings`) and `run` (in `validation_warnings`) return an entry naming each native-target table it is off for (separately for incremental ones, which need it on for the last sync before cutover). Tell the user: a loaded table left off keeps its counter where it was created, so it needs a rerun with the key on, or its sequence or table recreated with `START = MAX(column) + 1`.

**Opt out** with `continueIdentityColumns: false` on a table the recreate refuses: one a stream reads, or one with a data access policy (it would copy filtered rows). The recreate is a `CREATE OR REPLACE`, so an "Insufficient privileges" failure means the orchestrator's role does not own the target. Detail: `dmvf/data-migration-orchestrator/README.md` ("Identity columns and sequences").

```yaml
defaultTableConfiguration:
  continueIdentityColumns: true      # setup writes this for reload tables when absent; omit → orchestrator false
tables:
  - source: { databaseName: SALES, schemaName: dbo, tableName: Orders }
    target: { databaseName: TARGET_DB, schemaName: DBO, tableName: ORDERS }
    columnNamesToPartitionBy: [OrderId]
  - source: { databaseName: SALES, schemaName: dbo, tableName: AuditLog }
    target: { databaseName: TARGET_DB, schemaName: DBO, tableName: AUDIT_LOG }
    columnNamesToPartitionBy: [Id]
    continueIdentityColumns: false   # leave this table's generator alone
```

## BCP terminators and `escapeBcpTerminators`

**When:** a SQL Server table extracted with BCP holds text containing U+001E or U+001F, as the
read-only check in [Text holding the BCP terminators](./troubleshooting-reference.md#text-holding-the-bcp-terminators-sql-server-bcp)
finds. BCP uses those two characters as its row and field terminators, so such a value splits its row.

**Default:** off. Setup never writes it. The skill sets it on the one table the check found, so other
tables keep the plain SELECT with no per-column `REPLACE`.

**What it does:** the extraction SELECT encodes `~` as `~0`, U+001F as `~1` and U+001E as `~2` in each
text column, and `COPY INTO` decodes them. No `customColumnTransforms` rule is needed; one the table
already has keeps working inside the escape. SQL Server sources on native targets only.

```yaml
tables:
  - source: { databaseName: SALES, schemaName: dbo, tableName: Notes }
    target: { databaseName: TARGET_DB, schemaName: DBO, tableName: NOTES }
    escapeBcpTerminators: true
    synchronization: { strategy: full-replace }   # reload the rows the split broke
```

## Common edit scenarios

| User goal | Workflow fields |
|-----------|-----------------|
| Repeatable full reload (overwrite, no duplicates) | `synchronization.strategy: full-replace` |
| Incremental sync | `synchronization.strategy`, `watermarkColumn`, `trackModifications`, `trackDeletions`, `primaryKeyColumns` |
| Limit rows (preliminary) | `whereClauseCriteria` |
| Reduce source locking | `queryModifiers` (or worker TOML `query_modifiers`) |
| Large table performance | `columnNamesToPartitionBy` (leading column must be one the source can prune on), `targetPartitionSizeMb` / `targetPartitionSizeRows`, `executionTimeoutMinutes` (Analyze boundaries only; default 20); Redshift only — experimental `boundaryDiscoveryMode` (`approximate` / `quick`) when NTILE Analyze is too slow (subject to change) |
| Column rename/type map | `columnNameMappings`, `columnTypeMappings` |
| Server/cloud export | `extraction.strategy`, `extraction.externalStage` + worker TOML |
| Iceberg target | `target.tableType`, `target.icebergConfig`, `migrationStrategy` |
| Teradata mixed charsets / untranslatable bytes | `onUntranslatable` (`substitute` default, `fail` to stop on Error 6706); applies to ODBC, TPT, and `write_nos` — see `dmvf/docs/data-migration-orchestrator/teradata-charset-extraction.md` |
| Load SQL Server text holding U+001E / U+001F over BCP | `escapeBcpTerminators: true` on that table, then a `full-replace` reload. See [BCP terminators](#bcp-terminators-and-escapebcpterminators) |
| Leave a table's identity / auto-increment generator as it is after the load | `continueIdentityColumns: false` on that table (setup turns it on for reload tables only; native targets only) — see [Identity columns](#identity-columns-and-continueidentitycolumns) |
| Align partitions to calendar years / months / days | `partitionByDate` (`year` / `month` / `day`) plus exactly one date or timestamp in `columnNamesToPartitionBy` |
| Drop source columns from the migration | `excludeSourceColumns` |
| Encode / decode a column or force its Snowflake type | `customColumnTransforms` |
| Map Teradata PERIOD as native PERIOD vs `begin*end` text | `periodHandling` (`period` default, `varchar` for text); set the same value in the validation workflow |

## TableConfiguration

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `source` | `SourceTargetIdentifier` | Yes | Source table location |
| `target` | `TargetIdentifier` | Yes | Target table location in Snowflake |
| `columnNamesToPartitionBy` | `String[]` | No | Ordered columns used to partition data during extraction. When omitted, the orchestrator extracts the table as a single unit if it fits in one partition, and otherwise infers a key at preprocessing; with no key to infer, a table that needs more than one partition fails. An explicit `[]` turns partitioning off (no inference, one unit whatever the size): never write it unless the user explicitly asks for a single partition — see [Never write `[]`](../SKILL.md#never-write-columnnamestopartitionby-). **Not used for Iceberg loading** (see Iceberg section below). |
| `extraction` | `ExtractionStrategy` | No | How data is extracted from source |
| `synchronization` | `SynchronizationStrategy` | No | Sync settings. On a Snowflake-managed Iceberg table the migration creates, `watermark` and `checksum` reuse the table on a later run. `full-replace` is rejected by the orchestrator. `scai data migrate create-workflow` accepts `none`, `watermark` and `checksum` for an Iceberg target and rejects `full-replace` (see the Iceberg section). |
| `columnTypeMappings` | `ColumnTypeMapping[]` | No | Type conversions during migration |
| `columnNameMappings` | `ColumnNameMapping[]` | No | Column renaming mappings (`sourceName` / `targetName`). Map here every column the target DDL renamed (e.g. a reserved name). |
| `primaryKeyColumns` | `String[]` | No | Required for `watermark` sync with `trackModifications`; also used for incremental key tracking |
| `whereClauseCriteria` | String | No | SQL filter appended after `WHERE` in the extraction query (e.g., `"is_deleted = 0"`, `"c_custkey <= 1000"`). **Do not use** `TOP` (SQL Server) or `LIMIT` (Redshift/Oracle) here — they are not valid WHERE clause syntax and cause extraction errors. Teradata: use normal predicates (e.g. `"id <= 1000"`). |
| `targetPartitionSizeMb` | Integer | No | Target partition size in MB. Mutually exclusive with `targetPartitionSizeRows`. Omit both for auto sizing. |
| `targetPartitionSizeRows` | Integer | No | Target partition size in rows. Mutually exclusive with `targetPartitionSizeMb`. Omit both for auto sizing. |
| `loadSegmentation` | Object | No | Post-upload load segmentation — splits a single `COPY INTO` into multiple statements grouped by `targetSegmentSizeMb`. |
| `loading` | Object | No | Loading strategy: `warehouse` (default, `COPY INTO`) or `snowpipe`. |
| `queryModifiers` | Object | No | SQL hints to reduce locking on busy source tables during extraction (see [Query modifiers](#query-modifiers)). |
| `intervalHandling` | `"interval"` \| `"varchar"` | No | Per-table override of top-level `intervalHandling`. |
| `onUntranslatable` | `"substitute"` \| `"fail"` | No | **Teradata only.** How non-Unicode string columns handle untranslatable bytes during extraction. Default `"substitute"`. Set under `defaultTableConfiguration` for a workflow-wide default, or per table to override. Use `"fail"` when untranslatable non-Unicode bytes must abort the partition (Error 6706) instead of substituting U+FFFD. Detail: `dmvf/docs/data-migration-orchestrator/teradata-charset-extraction.md`. |
| `executionTimeoutMinutes` | Integer | No | Wall-clock timeout in minutes for the **Analyze boundaries** DEA task only (orchestrator default is **20** when omitted). Does **not** apply to extraction or load. Use per table for large/slow boundary queries, or under `defaultTableConfiguration` to apply to all tables. |
| `boundaryDiscoveryMode` | `"accurate"` \| `"approximate"` \| `"quick"` | No | **Experimental (Redshift only; may change or be removed).** How Analyze discovers partition cut points. Default / omit = `accurate` (NTILE). `approximate` and `quick` trade accuracy for faster Analyze on a **single** numeric or date/time partition column. Do **not** set on non-Redshift sources, composite keys, or with `partitionByDate`. See [Experimental boundary discovery modes](#experimental-boundary-discovery-modes-redshift). |
| `continueIdentityColumns` | Boolean | No | Continue source identity / auto-increment / `serial` generators on the Snowflake target after the final load. The orchestrator default when omitted is **false**. `migrate_data(mode="setup")` writes **true** under `defaultTableConfiguration` for reload tables when absent; incremental tables stay off. `scai data migrate generate-config` omits the key. Per table, or under `defaultTableConfiguration`. See [Identity columns](#identity-columns-and-continueidentitycolumns). |
| `partitionByDate` | `"year"` \| `"month"` \| `"day"` | No | Align partition boundaries to calendar periods of the partition column. No default. Per table or `defaultTableConfiguration`. Requires exactly one date or timestamp in `columnNamesToPartitionBy`. `targetPartitionSizeMb` / `targetPartitionSizeRows` still split a large period. Other grains fail with `partitionByDate must be 'year', 'month', or 'day', got '<value>'`. No column: `partitionByDate requires columnNamesToPartitionBy to specify exactly one column`. Several columns: `partitionByDate requires exactly one column in columnNamesToPartitionBy, got <n>: <columns>`. A later validation workflow accepts the key but does not use it to plan partitions, so migration and validation partitions do not line up. |
| `ignoreTargetCheckConstraints` | Boolean | No | Drop the Snowflake target's CHECK constraints for the load and restore them after it with `ENABLE NOVALIDATE` (default **false**). When false, the CHECKs stay on the target and Snowflake enforces them: a row that violates one fails its load (Snowflake error `001185`), and a row with NULL in the checked column passes. Set it to load rows the target's CHECKs would reject; they stay in the table after the restore. No effect in Direct Mode, which logs a warning. Only `true` / `false` are accepted. Per table or `defaultTableConfiguration`. |
| `targetHasCheckConstraints` | Boolean \| `"unknown"` | No | Deprecated and ignored: do not generate it. Older configs that set it still load, and the workflow logs a warning. Use `ignoreTargetCheckConstraints` instead. Other values still fail with `targetHasCheckConstraints must be true, false, or "unknown", got <value>`. |
| `excludeSourceColumns` | `String[]` | No | Source columns to drop from extraction, staged files, `COPY INTO`, and `CREATE TABLE` for a new target. Default: none. A table's list replaces the default list. Matched with the source platform's identifier rules. Cannot exclude a partition, primary key, or watermark column (`excludeSourceColumns for <table> cannot exclude partition column(s): <columns>` / primary key / watermark column). |
| `customColumnTransforms` | list of rules | No | Per-column encode, decode, and target-type rules. See [customColumnTransforms](#customcolumntransforms). |
| `periodHandling` | `"period"` \| `"varchar"` | No | Per-table override of top-level `periodHandling`. **Teradata only.** |
| `resetPartitions` | `"disabled"` \| `"enabled"` \| `"enabledWithDedup"` | No | Discard the partitions a previous workflow created for this table and repartition it on the next incremental (`checksum` / `watermark`) run (default **disabled**; `true` / `false` alias `enabled` / `disabled`). Neither value wipes the target; `enabledWithDedup` merges `watermark` tables on the primary key (not supported with Snowpipe or Iceberg). Set it for one run, then remove it. Per table, or under `defaultTableConfiguration`. Detail: `dmvf/data-migration-orchestrator/README.md` ("Resetting partitions"). |
| `replacePartitions` | Integer[] | No | `PARTITION_NUMBER`s of an already-migrated table to re-extract in full, clear on the target and load again, whatever the synchronization strategy (e.g. `[3, 7, 12]`). Only the listed partitions get tasks; the others are carried forward as they are. **Per table only**: rejected under `defaultTableConfiguration`, with `resetPartitions`, Iceberg targets or Snowpipe loading. Set it for one run, then remove it. `scai data migrate generate-config` omits the key. Detail: `dmvf/data-migration-orchestrator/README.md` ("Replacing partitions"). |

## customColumnTransforms

A list of rules. Per table or under `defaultTableConfiguration`. Each rule needs at least one selector and at least one action.

| Kind | Fields |
|------|--------|
| Selectors | `dataType`, `column`, `columnPattern`. `dataType` can combine with either of the other two. `column` and `columnPattern` are mutually exclusive. |
| Actions | `encodeExpression`, `decodeExpression`, `targetType`. Every expression must name the column as `{{ col_name }}`. |

A rule has **no `scope` field**; the workflow rejects one (`extra="forbid"`). Rules under `defaultTableConfiguration` are global, rules on a table are table-scoped, and both lists are kept. Precedence: `column` > `columnPattern` > `dataType` alone; table beats global; also naming `dataType` wins; first declared wins. Encode and decode always come from the same highest-ranked rule that sets either of them.

Rejects: encode on a watermark column; encode or decode on Iceberg; no selector; no action; both `column` and `columnPattern`; invalid `columnPattern`; expression without `{{ col_name }}`; blank `targetType`.

```yaml
defaultTableConfiguration:
  customColumnTransforms:
    - dataType: TIMESTAMP
      encodeExpression: "TO_CHAR({{ col_name }}, 'YYYY-MM-DD HH24:MI:SS')"
      decodeExpression: "TO_TIMESTAMP({{ col_name }})"
      targetType: TIMESTAMP_NTZ
tables:
  - source: { databaseName: SALES, schemaName: dbo, tableName: Orders }
    target: { databaseName: TARGET_DB, schemaName: DBO, tableName: ORDERS }
    customColumnTransforms:
      - column: notes
        encodeExpression: "UPPER({{ col_name }})"
        decodeExpression: "{{ col_name }}"
```

## SourceTargetIdentifier

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `databaseName` | String | Yes | Database name |
| `schemaName` | String | Yes\* | Schema name |
| `tableName` | String | Yes | Table name. Case-sensitive names must be quoted: `"\"MyCaseSensitiveTable\""` |

\* For **Teradata** sources, omit `source.schemaName` — Teradata is `database.table` (no schema layer). Align `databaseName` with `[connections.source.teradata].database` in worker TOML. Snowflake **target** still requires `schemaName`.

`scai data migrate generate-config` fails with **DMG0072**, naming the tables, when a Teradata table has no source database because it was created unqualified (`CREATE TABLE TABLE1`). Qualify each table with its database in the source code (`database.table`) and convert again, or leave those tables out with `--where`.

## TargetIdentifier

Extends `SourceTargetIdentifier` with optional Iceberg fields.

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `databaseName` | String | Yes | Database name |
| `schemaName` | String | Yes | Schema name (always required on Snowflake targets, including Teradata migrations) |
| `tableName` | String | Yes | Table name |
| `tableType` | `"native"` \| `"iceberg"` | No | Target table format. Defaults to `"native"`. **`"iceberg"` is allowed for any source dialect, but only when the source object is fully relational** — never when the source is itself an Iceberg / external table. |
| `icebergConfig` | `IcebergConfig` | When `tableType` is `"iceberg"` | Iceberg-specific configuration (see below) |

## IcebergConfig

> **Scope:** End-to-end Iceberg migration goes **relational source → Snowflake-managed Iceberg** via
> `copy_files` (the source's cloud/server extraction strategy writes Parquet to a stage; Snowflake loads
> it). It is available for every supported source dialect **only when the source object is a fully
> relational table**. **Do not set `tableType: iceberg` when the source is itself an Iceberg / external /
> catalog-backed table — stop instead.** The `catalog_link` / `convert_to_managed` strategies below adopt
> data that is already Iceberg and are therefore **out of scope** under this rule.

Configuration for Iceberg table targets. Required when `tableType` is `"iceberg"`.

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `catalog` | String | Yes | Must be `"SNOWFLAKE"` — Snowflake-managed catalog is the only released shape. |
| `icebergSpec` | String | Yes | Iceberg format version. `"v2"` or `"v3"`. `scai data migrate generate-config --iceberg` writes `<ICEBERG_SPEC>`. |
| `storageMode` | String | Yes | `"compatible"` with spec `v2` or `v3`, or `"native"` with spec `v3` only. generate-config writes `<STORAGE_MODE>`. Both the orchestrator and `scai data migrate create-workflow` accept `native` + `v3`. `native` with `v2` is rejected. It sets `STORAGE_SERIALIZATION_POLICY` (`COMPATIBLE` or `OPTIMIZED`). Under `FULL_INGEST` it changes no column type; under `ADD_FILES_COPY`, `native` keeps more temporals native. See [Iceberg Data Type Mapping Reference](#iceberg-data-type-mapping-reference). |
| `loadMode` | String | Yes | `"ADD_FILES_COPY"` or `"FULL_INGEST"`. generate-config writes `<LOAD_MODE>`. |
| `externalVolume` | String | Yes | Name of the Snowflake external volume. Use `"SNOWFLAKE_MANAGED"` for Snowflake-managed storage. |
| `baseLocationPrefix` | String | Required unless `externalVolume` is `"SNOWFLAKE_MANAGED"` | Prefix for the table's `BASE_LOCATION` path. **Must be omitted** when `externalVolume` is `"SNOWFLAKE_MANAGED"`. |
| `migrationStrategy` | `"copy_files"` | No | Omit it (auto-resolves to `copy_files`), or set `"copy_files"` explicitly. `catalog_link` / `convert_to_managed` are not part of the released shape. |

> **Official Iceberg shape — enforced by `scai data migrate create-workflow`.** The CLI gate
> (`IcebergOfficialProfile.ValidateWorkflowConfig`) rejects the workflow before the orchestrator starts
> unless every Iceberg table's effective `icebergConfig` is a released shape: `catalog: SNOWFLAKE`,
> `externalVolume` present, and the `baseLocationPrefix` rule above. `icebergSpec` is `v2` or `v3`
> with `storageMode: compatible`, or `v3` with `storageMode: native`. `loadMode` is `ADD_FILES_COPY`
> or `FULL_INGEST` (`postLoadOptimize` may be set; the orchestrator defaults it per load mode).
> generate-config writes `<ICEBERG_SPEC>`, `<STORAGE_MODE>`, and `<LOAD_MODE>` for the user to fill.
> `catalog`, `icebergSpec`, `storageMode`, and `loadMode` are **required** — an omitted one fails
> (DMVF's own defaults do not count as approval). The orchestrator accepts the same `native` + `v3`
> pair and rejects `native` with spec `v2` or with `externalEngineAccess`. The following keys must be
> **absent**: `sourceDataStage`, `catalogTableName`, `catalogSync`, `externalEngineAccess`.
> The orchestrator rejects `synchronization.strategy: full-replace` for an Iceberg target. `watermark` and `checksum` run on a Snowflake-managed table this migration creates (`catalog: SNOWFLAKE`, no `sourceDataStage`): a later run reuses the table after a previous run completed. The first `watermark` load uses `ADD_FILES_COPY`. A later run with `trackModifications` and a primary key merges. `resetPartitions: enabledWithDedup` is rejected. `scai data migrate create-workflow` accepts `none`, `watermark` and `checksum` for an Iceberg target (`IcebergOfficialProfile`) and rejects `full-replace`, as the orchestrator does. A second `none` run fails when the Iceberg table already exists.
> Set these once on `defaultTableConfiguration.target.icebergConfig`; they are inherited by every table.
>
> **`migrate_data(mode="setup")` writes this block** when `target_table_type=iceberg`: `tableType: iceberg`
> and `icebergConfig` on `defaultTableConfiguration.target` (creating `defaultTableConfiguration` when the
> workflow has none), with `catalog: SNOWFLAKE`. It fills only what the user has decided and leaves the rest
> as generate-config's placeholders:
>
> - `icebergSpec` / `loadMode`: the persisted `iceberg_spec` / `load_mode`; else a valid value already in the
>   YAML; else `<ICEBERG_SPEC>` / `<LOAD_MODE>`.
> - `storageMode`: `compatible` with spec `v2` (the only legal pair); otherwise a `compatible` or `native`
>   already in the YAML; else `<STORAGE_MODE>`.
> - `externalVolume` / `baseLocationPrefix`: the value already in the YAML, else `<EXTERNAL_VOLUME>` /
>   `<BASE_LOCATION_PREFIX>` (no prefix for `SNOWFLAKE_MANAGED`).
>
> Fill every placeholder left (ask the user; a spec or load mode can instead be set with
> `migrate_data(mode="setup", iceberg_spec=..., load_mode=...)`). `migrate_data(mode="run")` refuses a
> workflow whose Iceberg table still has one. A setup re-run re-applies the persisted spec and load mode
> and keeps every other value filled by hand (a `native` storage mode becomes `compatible` once the spec is
> `v2`). `target_table_type=native` removes the block.

### Strategy Auto-Detection

When `migrationStrategy` is omitted, the orchestrator resolves it based on the `catalog` value:

| `catalog` Value | Auto-Detected Strategy |
|-----------------|------------------------|
| Not `"SNOWFLAKE"` (e.g. a Glue integration) | `catalog_link` |
| `"SNOWFLAKE"` | `copy_files` |

> To use `convert_to_managed`, you **must** set `migrationStrategy` explicitly — auto-detection defaults to `catalog_link` for external catalogs.

### IcebergConfig Validation Rules

| Rule | Error When Violated |
|------|---------------------|
| `tableType` must be `"native"` or `"iceberg"` | `ConfigurationError` |
| `icebergConfig` is required when `tableType` is `"iceberg"` | `ConfigurationError` |
| `externalVolume` is required when `catalog` is `"SNOWFLAKE"` | `ConfigurationError` |
| `catalogTableName` is required when `catalog` is not `"SNOWFLAKE"` | `ConfigurationError` |
| `migrationStrategy` must be one of the three valid values | `ValueError` |

### IcebergConfig Inheritance

The `icebergConfig` at the table level is **merged** with `defaultTableConfiguration.target.icebergConfig`. Table-level keys override default keys. Set common values (like `externalVolume`) in the defaults and only specify per-table values (like `catalogTableName`) on each table entry.

### Iceberg Strategy Comparison

| Strategy | Data Movement | DML on Target | Primary Use Case |
|----------|---------------|---------------|------------------|
| `catalog_link` | None (zero-copy) | Read-only | Quick access to existing Iceberg data without copying — **source is already Iceberg → out of scope, do not continue** |
| `convert_to_managed` | None (zero-copy) | Full DML | Take ownership of existing Iceberg data without rewriting files — **source is already Iceberg → out of scope, do not continue** |
| `copy_files` | Server-side binary copy | Full DML | **Supported path:** create a new Snowflake-managed Iceberg table from a **relational** source's staged Parquet files |

## ExtractionStrategy

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `strategy` | `"regular"` \| `"unload"` \| `"write_nos"` \| `"dbms_cloud"` \| `"cet_as"` \| `"export_data"` \| `"cloud_direct"` \| `"prestaged"` | Yes | `"regular"` is the default. `"unload"` is Redshift-only, `"write_nos"` Teradata-only, `"dbms_cloud"` Oracle-only, `"export_data"` BigQuery-only; `"cet_as"` is SQL Server and Azure Synapse; `"cloud_direct"` is every dialect except BigQuery. `"prestaged"` (any dialect, native targets only) extracts nothing and loads Parquet files the user already put behind `externalStage`; see [Files the user already extracted](./extraction-strategies-reference.md#files-the-user-already-extracted-prestaged-any-dialect). `"tpt"` is accepted as a legacy alias for `"regular"` (TPT is selected from the worker's `tpt_*` fields, not here). Per-dialect setup: [extraction-strategies-reference.md](./extraction-strategies-reference.md) and [`worker-config-reference.md`](../../../../data-infrastructure/references/worker-config-reference.md). |
| `externalStage` | String | Every strategy except `regular` (and its `tpt` alias) | Snowflake external stage (e.g. `MY_DB.MY_SCHEMA.S3_STAGE`), exactly three identifier segments. Omitting it fails workflow parsing, not the run. A leading `@` (`@MY_DB.MY_SCHEMA.S3_STAGE`) is accepted too. |
| `path` | String | No; `prestaged` only | Prefix under `externalStage` that holds the table's files. Defaults to the source table name. No whitespace, quotes, backslashes or semicolons, and not the stage root. |

```yaml
extraction:
  strategy: regular

extraction:
  strategy: unload
  externalStage: MY_DB.MY_SCHEMA.S3_EXTERNAL_STAGE

extraction:
  strategy: dbms_cloud
  externalStage: MY_DB.MY_SCHEMA.S3_EXTERNAL_STAGE

extraction:
  strategy: prestaged
  externalStage: "@LANDING_DB.RAW.S3_EXPORT_STAGE"
  path: exports/orders/
```

## SynchronizationStrategy

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `strategy` | `"none"` \| `"full-replace"` \| `"checksum"` \| `"watermark"` | Yes | Sync strategy (default `none`) |
| `checksumExpression` | String | When `strategy` is `checksum` | Source SQL expression used to detect changed partitions (for example `MAX(ORA_ROWSCN)`). Must not contain `;`. |
| `watermarkColumn` | String | When `strategy` is `watermark` | Monotonic column used for incremental filtering |
| `trackModifications` | Boolean | No | When `true` with `watermark`, merges updated rows into the target by primary key (requires `primaryKeyColumns`; warehouse loading only, rejected with `loading.strategy: snowpipe`). Other strategies accept the flag but never act on it. |
| `trackDeletions` | Boolean | No | When `true` with `watermark`, deletes target rows whose primary key is no longer in the source (requires `primaryKeyColumns`). Any other strategy is rejected at configuration validation. Supported with Snowpipe. |
| `adoption` | `AdoptionConfig` | No | `checksum` and `watermark` only: check a partition already in the target against the source and keep it when it matches, instead of reloading it. See [Adopting an existing target](#adopting-an-existing-target-synchronizationadoption). |

| Strategy | Description | Best for |
|----------|-------------|----------|
| `none` (default) | Full extraction every run; rows are **appended** to the target | One-time loads, or tables you will not re-migrate without clearing the target first |
| `full-replace` | Like `none`, but the target is **emptied before loading** (one `TRUNCATE`; with `whereClauseCriteria`, each partition's target rows are deleted instead) so a re-run overwrites instead of appending | Repeatable full reloads where the whole table (or partition) should be replaced each run, without needing a monotonic/change-tracking column. Works for every supported source dialect (the delete runs on the Snowflake target). Rejected for Iceberg targets. |
| `checksum` | Hash all column values per partition; re-extract changed partitions only | Dimension tables without a monotonic column. **Oracle:** built-in partition checksum is supported (`STANDARD_HASH` over normalized columns); optional `checksumExpression` (for example `MAX(ORA_ROWSCN)`) overrides the default hash. Some Oracle types are excluded from the default hash — see checksum type coverage below. |
| `watermark` | Track a monotonic column; sync only rows newer than the last observed value | Fact tables, event logs with a reliable `UPDATED_AT` / ID column |

> **Re-running without incremental sync:** With `strategy: none` (or no `synchronization` block), every migration run extracts and loads **all** matching rows again. Re-running the same workflow against a native target that already holds data from a prior run **appends duplicate rows** (or loads more data than expected). The same second `none` run against an existing Iceberg table fails with `IcebergTargetExistsError`. Use `full-replace` on a native target to have each run delete the target partition before loading (clean overwrite, no duplicates), or `watermark` / `checksum` for repeatable incremental runs. On a Snowflake-managed Iceberg table, `watermark` and `checksum` reuse the table on a later run, and the orchestrator rejects `full-replace`. Do **not** `TRUNCATE` or bulk-`DELETE` the target manually without explicit user confirmation — the table may legitimately contain pre-existing or expected rows.

> **Checksum type coverage:** Built-in partition checksums **skip or normalize** some types (SQL Server `text`/`ntext`/`image`; Oracle LOBs/`LONG`/`XMLTYPE`/`VECTOR`; float rounding; spatial WKT; Redshift `HLLSKETCH`). Changes only in those columns may **not** change the checksum — no re-extract on the next run. Custom `checksumExpression` (for example `MAX(ORA_ROWSCN)`) only reflects what that expression measures. See [Advanced operations reference](../../../../data-infrastructure/references/advanced-operations-reference.md#checksum--incremental-sync--types-that-may-not-trigger-re-sync).

```yaml
synchronization:
  strategy: none

synchronization:
  strategy: checksum
  checksumExpression: MAX(ORA_ROWSCN)

synchronization:
  strategy: watermark
  watermarkColumn: UPDATED_AT

synchronization:
  strategy: watermark
  watermarkColumn: UPDATED_AT
  trackModifications: true
  trackDeletions: true
  primaryKeyColumns:
    - CUSTOMER_ID
```

### Adopting an existing target (`synchronization.adoption`)

**When:** the Snowflake target already holds rows another tool loaded (a previous migration tool, a hand-run `COPY`, an interrupted run). Without adoption, `checksum` treats every partition as a first load, clears it and reloads it, and the first `watermark` run appends duplicates. With adoption, a partition whose existing rows match the source only costs a metrics check: nothing is extracted, cleared or loaded, and its baseline is stored so later runs sync incrementally.

```yaml
synchronization:
  strategy: checksum   # or watermark
  adoption:
    mode: verify       # the only legal value today
    check: metrics     # default (L2); or row (exact hash)
    onMismatch: reload # default; or report
```

| Property | Values | Description |
|----------|--------|-------------|
| `mode` | `verify` | How existing partitions are handled. Only `verify`. |
| `check` | `metrics` (default) \| `row` | `metrics` is the L2 metrics compare. `row` hashes each row (same normalization as row validation) and compares the row count and four sums of the hash exactly. It catches a changed cell that moves no aggregate, at a little more cost per partition. A platform that cannot run `row` settles each partition as check-unavailable, which follows `onMismatch`. |
| `onMismatch` | `reload` (default) \| `report` | A partition that fails the check is cleared and loaded in full (`reload`), or left exactly as it is (`report`): nothing loaded or cleared, no baseline stored, a row in the `ADOPTION_REPORT` metadata table. Under `report` a check that could not run, or returned no metrics, is reported too: only a confirmed match is adopted. |

**Setup.** `migrate_data(mode="setup", sync_strategy="checksum" | "watermark", adoption=true, adoption_check=..., adoption_on_mismatch=...)` writes this block into `defaultTableConfiguration.synchronization` and records it in `.scai/config/plugin.yml` (`data_migration_adoption`, `data_migration_adoption_check`, `data_migration_adoption_on_mismatch`); a later setup for the same project writes it again. It does **not** write the strategy: `checksum` / `watermark` need each table's columns, so set `strategy` (and `watermarkColumn`) per table as in [Recommending a strategy per table](#recommending-a-strategy-per-table). `adoption=false` removes the block and records the opt-out.

**Rules** (the orchestrator parser and `scai data doctor` enforce them; setup refuses the first two before writing):

- Adoption needs `checksum` or `watermark`. `none` and `full-replace` keep no baseline to adopt, and setup refuses `adoption=true` with them or with no incremental strategy named.
- **Iceberg targets are rejected.** Setup refuses `adoption=true` with `target_table_type=iceberg`. This is unrelated to an Iceberg table's catalog or `convert_to_managed` options, a different product.
- A table that sets its own `synchronization` must keep `checksum` or `watermark`. `tables[]` blocks deep-merge over `defaultTableConfiguration`, so a table that overrides the strategy to `none` / `full-replace` is rejected while the default carries `adoption`: put `adoption` on the tables that need it instead.
- Adoption only applies to a partition with **no baseline**, so a re-run is safe: a partition that has one runs as ordinary incremental sync.
- **Teradata `check: row`** calls an unqualified `HASH_MD5` in the worker's default database. When the UDF lives in another database, set the top-level `hashMd5Function: <DATABASE>.HASH_MD5`. Only Teradata accepts the key.
- The metrics compare uses the workflow's `comparisonConfiguration`; the default absolute `0.001` fails matching partitions on float noise in a `SUM`, so set `relativeTolerance: 1e-6` for float or decimal columns.
- **`resetPartitions` + adoption:** a reset creates new partitions with no baseline, so with `adoption` still set the run **re-checks** them instead of reloading: a range that already matches keeps its rows. Anyone resetting to force a full reload (a changed column mapping or transformation, or a target suspected of differences the check cannot see) must drop adoption from that run: `migrate_data(mode="setup", adoption=false, ...)`, or delete the block from the YAML.
- `watermark`: the check covers the rows up to the target's own `MAX(watermarkColumn)` (the floor); the delta above it is then extracted. A target that is only missing its newest rows adopts and loads them; it is not a mismatch. A source-only watermark column or partition key is rejected.

**Who decides.** Adoption is never the plugin's default. Interactively, when the user says the target already has rows from another tool, explain the three choices, then record theirs: **adopt** (`onMismatch: reload`: matching partitions are kept, the rest reloaded), **adopt and report** (`onMismatch: report`: nothing is ever loaded or cleared, mismatches are listed), or **reload** (no adoption: `full-replace`, or `checksum` / `watermark` that reloads each partition without a baseline). Autonomous walkers never enable it on their own: setup writes it for a walker only when the parent step passes `adoption=true`, and a walker is forced to `full-replace`, which refuses it. On a populated target with adoption unset, a walker escalates.

### Recommending a strategy per table

Setup does not pick a strategy for an incremental migration with no `sync_strategy`. Recommend a strategy **per table** (a `synchronization` block on each `tables[]` entry, with `defaultTableConfiguration.synchronization` only as the shared fallback), using the registry / generated YAML columns and `partition_key_findings`:

1. **`watermark`** when the table has a monotonic timestamp column (`watermarkColumn`). Add `trackModifications` / `trackDeletions` only when a PK is available (`primaryKeyColumns`) and the target is already populated.
2. **`checksum` with a custom `checksumExpression`** when a cheap change signal beats the full hash — Oracle `MAX(ORA_ROWSCN)`, a SQL Server `rowversion` column.
3. **Plain `checksum`** otherwise. Tell the user it rewrites the whole partition whenever anything in it changes.

Show each table's choice with its reason and confirm before run. If the user already knows the strategy, call `migrate_data(mode="setup", sync_strategy=..., force_regenerate=true)` instead; an explicit `sync_strategy` is applied as given.

## LoadSegmentation

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `targetSegmentSizeMb` | Integer | Yes | Maximum staged-file group size (MB) per `COPY INTO` statement |

## Loading

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `strategy` | `"warehouse"` \| `"snowpipe"` | No | `warehouse` uses `COPY INTO` (default). `snowpipe` uses Snowpipe auto-ingest. |

## Query modifiers

Reduce locking on busy source tables during extraction. Can be set at the connection layer (worker TOML), workflow default (`defaultTableConfiguration.queryModifiers`), or per table (`tables[].queryModifiers`). Modifiers apply to source queries only — Snowflake target queries never receive them.

| Property | Type | Description |
|----------|------|-------------|
| `objectModifier` | String | Hint applied after the source table in `FROM` (for example ` WITH (NOLOCK)` on SQL Server) |
| `selectModifier` | String | String rendered immediately after `SELECT` in every source query for that table or connection (for example `"/*+ INDEX(t idx_orders_created_at) */"`). Use `"NONE"` to disable (see below). |

```yaml
queryModifiers:
  objectModifier: " WITH (NOLOCK)"
  selectModifier: " /*+ FIRST_ROWS(100) */"
```

### selectModifier

#### Configured value

`selectModifier` is a string literal that DMVF renders immediately after `SELECT` in every source query for that table or connection. The resolver ensures a leading space separator between `SELECT` and the modifier; you do not need to include one in the configured value.

```yaml
# Per-table: apply an Oracle index hint on every extraction SELECT for this table.
# Rendered: SELECT /*+ INDEX(t idx_orders_created_at) */ "COL1", ... FROM "HR"."ORDERS" t ...
tables:
  - source:
      databaseName: ORCL
      schemaName: HR
      tableName: ORDERS
    queryModifiers:
      selectModifier: " /*+ INDEX(t idx_orders_created_at) */"
```

On the DM base-path (extraction, partition-boundary, checksum, watermark probes), DMVF aliases the source table as `t`. Hints referencing the alias should use `t` on this path.

#### Oracle auto-hint

When all three conditions hold, DMVF auto-generates `/*+ PARALLEL(t, N) */` after `SELECT`:

1. The source platform is Oracle.
2. `selectModifier` is not configured at any layer (connection, workflow default, or per-table).
3. The estimated row count yields a computed parallel degree greater than 2.

The degree formula:

```text
N = min(2 ^ max(floor(log10(row_count + 1)) - 6, 0), 16)
```

The hint fires only when the computed degree exceeds 2. In practice this means tables of ~100 million rows or more; smaller tables produce degree 1 or 2, which the resolver treats as "no auto-hint" and renders a plain `SELECT`. When the row-count estimate is unavailable (None) the hint also does not fire.

```yaml
# Oracle source, selectModifier omitted, estimated rows = 120M → degree 4
# Rendered: SELECT /*+ PARALLEL(t, 4) */ "COL1", ... FROM "HR"."ORDERS" t
tables:
  - source:
      databaseName: ORCL
      schemaName: HR
      tableName: ORDERS
    # queryModifiers omitted → Oracle auto-hint fires if row count is large enough
```

Auto-hint fires on every DM source-SELECT path: extraction, checksum probes, watermark probes, and partition-boundary queries. It does not fire on Snowflake-target queries.

#### `"NONE"` opt-out sentinel

Setting `selectModifier: "NONE"` (exact, case-sensitive, upper-case) disables both the configured modifier and the Oracle auto-hint for that table or connection. The rendered `SELECT` has no modifier token.

The sentinel is case-sensitive. `"none"` and `"None"` are **not** opt-outs — they become literal `selectModifier` values rendered into the SQL as-is.

```yaml
# Disable Oracle auto-hint on one table while leaving other tables unrestricted.
tables:
  - source:
      databaseName: ORCL
      schemaName: HR
      tableName: NO_PARALLEL_TABLE
    queryModifiers:
      selectModifier: "NONE"
      # Rendered: SELECT "COL1", ... FROM "HR"."NO_PARALLEL_TABLE" t
```

#### Precedence

The most-specific non-null value wins across the three config layers:

| Layer | Most specific? | Set in |
|-------|----------------|--------|
| `tables[].queryModifiers.selectModifier` | Highest | Workflow YAML per-table |
| `defaultTableConfiguration.queryModifiers.selectModifier` | Middle | Workflow YAML default |
| Connection `query_modifiers.selectModifier` | Lowest | Worker TOML (see [`worker-config-reference.md`](../../../../data-infrastructure/references/worker-config-reference.md)) |

An explicit `null` at a higher-specificity layer falls through to the next layer — it does **not** clear an upstream value. To override a connection-layer or workflow-default `selectModifier` for a specific table, set the per-table `selectModifier` to the desired value (or to `"NONE"` to opt out entirely). Setting it to `null` leaves the upstream value in effect.

```yaml
# Connection layer (worker TOML): selectModifier = " /*+ INDEX(t idx_orders_created_at) */"
# Workflow default: unset (null) → falls through to connection
# Per-table override on ORDERS: "NONE" → opt out for this table only
defaultTableConfiguration:
  queryModifiers:
    selectModifier: null          # falls through; connection-layer value applies to most tables

tables:
  - source:
      databaseName: ORCL
      schemaName: HR
      tableName: ORDERS
    queryModifiers:
      selectModifier: "NONE"      # opts out; plain SELECT for this table
  - source:
      databaseName: ORCL
      schemaName: HR
      tableName: EMPLOYEES
    # queryModifiers omitted → connection-layer hint applies
```

See also: `dmvf/docs/data-migration-orchestrator/features/QueryModifiersAntiLockingSpec.md` §8 for the DMVA parity degree formula.

## Partition sizing and key selection

- **Auto mode:** omit both `targetPartitionSizeMb` and `targetPartitionSizeRows`. The orchestrator picks platform-appropriate defaults.
- **Explicit sizing:** set exactly one of `targetPartitionSizeMb` or `targetPartitionSizeRows`.
- **`columnNamesToPartitionBy`:** optional. Prefer a column (or ordered list) the source can prune on for large tables. When omitted, the orchestrator extracts the table as a single unit if it fits in one partition, and otherwise infers a key at preprocessing — review `partition_key_findings` from setup. A table that needs more than one partition and has no key to infer fails with an error naming `columnNamesToPartitionBy`. An explicit `[]` turns partitioning off: no key is inferred and the whole table moves as one slice, however large. Never write `[]` unless the user explicitly asks for a single partition and accepts the performance cost.
- **`partitionByDate`:** optional `year` / `month` / `day`. Aligns each partition to a whole calendar period of that one partition column. Size targets still split a large period. Validation workflows do not plan from this key.
- **Key preference by dialect** (prefer an explicit key for large tables): SQL Server / Redshift: PK or prune column; Oracle: physical partition key, then IOT PK, then PK — omit the key to let DMVF infer, including `ROWID` only for one-time full extracts with sync `none`; Teradata: level-1 `RANGE_N` bare column when present, else the primary index — the PI spreads rows across AMPs and does not prune; PostgreSQL: declared partition key, then a correlated BRIN column, then the clustered index, then the PK — avoid `ctid`; BigQuery: partition column (`is_partitioning_column`), then `_PARTITIONTIME` for ingestion-time tables with sync `none`, then clustering columns — never lead with a non-partition column when `require_partition_filter` is set; `generate-config` writes the PK when one exists, so on a `Partition prune:` finding offer the catalog column instead of keeping that PK.
- **`executionTimeoutMinutes`:** optional wall-clock limit for **Analyze boundaries** only (default 20). Raise it when NTILE/boundary analysis on large tables exceeds 20 minutes; prefer a cheaper partition key when possible. On **Redshift**, also consider experimental `boundaryDiscoveryMode` (below) before large timeout increases.
- **Deprecated:** do not use legacy `partitionSize: auto` — use the flat `targetPartitionSizeMb` / `targetPartitionSizeRows` fields instead.

### Experimental boundary discovery modes (Redshift)

**(Experimental — subject to change or removal.)** Redshift-only. Do not invent this for SQL Server, Teradata, Oracle, PostgreSQL, BigQuery, or any non-Redshift source. Prefer leaving it unset (`accurate`) unless Analyze boundaries is too slow on a large Redshift table **and** the partition key is a single numeric or date/time column.

| Mode | Meaning |
|------|---------|
| `accurate` (default / omit) | Today's NTILE path. Safe default. |
| `approximate` | Faster Analyze via approximate percentiles + interpolation between knots. |
| `quick` | Fastest Analyze via sampled `MIN`/`MAX` + equal-width interpolation (assumes a more uniform key). |

**Constraints:** exactly one partition column; types limited to integer / decimal / float / `DATE` / `TIMESTAMP` / `TIMESTAMPTZ` (not `TIME`/`TIMETZ`); incompatible with composite `columnNamesToPartitionBy` and with `partitionByDate`. Rejected at config parse or Analyze when misused.

**Agent policy:** tell the user it is experimental and may change; only set it when they accept that trade-off (or ask for faster Redshift Analyze). Prefer `approximate` over `quick` unless they explicitly want the cheapest sketch. Detail: `dmvf/docs/data-migration-orchestrator/partitioning.md#experimental-boundary-discovery-modes-redshift`.

```yaml
tables:
  - source: { ... }
    target: { ... }
    columnNamesToPartitionBy: [sale_date]   # single numeric/date/time column
    boundaryDiscoveryMode: approximate      # or quick — experimental
```

### Showing the columns behind a key

A partition column can only be judged against the alternatives, and the user sees your edit as a one-line diff. So in the message **before** you write `columnNamesToPartitionBy`, give per affected table the column (or composite) you picked, why it beats the others (primary key, non-nullable, cardinality / NULL ratio from the finding's `detail`), and the columns it was picked from. Read those from the table's DDL under `snowflake/`, or with `query_source` against the source catalog.

- **Narrow tables** — list every column with its type.
- **Wide tables, or several tables at once** — do not paste every column. Give the column count and the **partition candidates** only (unique / non-nullable keys, date and numeric columns, physical prune columns), and offer the full list per table on request.

A bare `suggestion` string leaves the user nothing to approve or reject on.

### Composite partition keys

`columnNamesToPartitionBy` is an **ordered list**. The orchestrator sorts and splits on the tuple (lexicographic NTILE), so order matters.

- When the leading prune column (sort key, clustered index, partition key, clustering key, …) has too few distinct values for balanced slices, **keep it first** and append the remaining columns of that physical key in catalog order (for example the rest of a Redshift compound sort key, or further Oracle partition-key columns).
- If cardinality is still too low, append a high-cardinality column such as the primary key: `[sale_date, id]`. On Teradata, prefer `[<RANGE_N column>, <PI column>]` when a daily/monthly partitioning column collapses NTILE buckets. On PostgreSQL, prefer `[<partition column>, <pk column>]` when a daily/monthly partition key collapses NTILE buckets. On BigQuery, prefer `[<partition column or _PARTITIONTIME>, <clustering columns>]` (or append the PK when there is no clustering) so a daily partition does not collapse NTILE.
- Present the candidates to the user before writing the key.
- The Doctor measures cardinality on the **leading** column only, so a low-cardinality warning on that column is expected for a composite key and does not mean the composite is wrong.

### Oracle

Prefer, in order: the table's physical partition key (`ALL_PART_KEY_COLUMNS`, via `query_source` or a `Partition prune:` finding), then an index-organized table (IOT) primary key, then a heap primary key or unique constraint. Leave the field empty to let the orchestrator infer (including `ROWID` only for a one-time full extract with sync `none` on a heap table with no better key). On a low-cardinality partition key, use a composite of the partition key and the PK.

### Teradata

Prefer, in order: the level-1 `RANGE_N(<bare column> BETWEEN ...)` column from `DBC.PartitioningConstraintsV` (via a `Partition prune:` finding or inference), then the primary index (`DBC.IndicesV` types `P` / `Q`). The PI hashes rows onto AMPs — a range filter on the PI does **not** prune; only row partitioning does. Leave the field empty to let the orchestrator infer. Skip expression `RANGE_N` (for example `EXTRACT(...)`) and `CASE_N` as prune columns. On a low-cardinality partitioning date, use a composite `[partitioning column, PI column]`. Verify pruning with `EXPLAIN` on a generated partition predicate — look for `n partitions of`, not an all-AMP scan.

### PostgreSQL

Prefer, in order: the declared partition key (`pg_partitioned_table.partattrs`, bare columns only — skip expression keys), then a valid non-partial minmax/minmax-multi BRIN column whose `pg_stats` shows `abs(correlation) >= 0.9`, `null_frac = 0`, and fresh stats (`n_mod_since_analyze` within 20% of live rows), then the leading column of the `indisclustered` index, then the primary key / unique index. Leave the field empty to let the orchestrator infer. Avoid `ctid`. When BRIN is skipped for missing or weak stats, running `ANALYZE <table>` on the source can re-enable it on the next inference. Verify with `query_source` against `pg_partitioned_table`, `pg_index` / `pg_am`, and `pg_stats`. On a low-cardinality partition date, use a composite `[partition column, pk column]`.

### BigQuery

Prefer, in order: the partition column (`INFORMATION_SCHEMA.COLUMNS.is_partitioning_column = 'YES'`, via a `Partition prune:` finding or inference), then `_PARTITIONTIME` for ingestion-time tables (when `INFORMATION_SCHEMA.PARTITIONS` has rows and there is no partition column), then the clustering columns (`clustering_ordinal_position`). Leave the field empty to let the orchestrator infer. For an ingestion-time table, write `["_PARTITIONTIME", <high-cardinality column>]` and use sync `none` — `_PARTITIONTIME` is source-only (no checksum, trackDeletions, or full-replace with `whereClauseCriteria`). Put clustering columns after the partition column, never instead of it; clustering allows up to four columns and cluster pruning is not guaranteed. When `require_partition_filter` is true (`INFORMATION_SCHEMA.TABLE_OPTIONS`), a leading key that is not the partition column or `_PARTITIONTIME` fails extraction — Doctor reports that as a Fail. Verify with `query_source` against `INFORMATION_SCHEMA.COLUMNS`, `PARTITIONS`, and `TABLE_OPTIONS`. On a low-cardinality partition date, use a composite `[partition column or _PARTITIONTIME, clustering columns]` (or append the PK when there is no clustering).

## ColumnTypeMapping

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `sourceType` | String | Yes | Type name in the source system |
| `targetType` | String | Yes | Target type name in Snowflake |

## ColumnNameMapping

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `sourceName` | String | Yes | Column name in source |
| `targetName` | String | Yes | Column name in Snowflake |

---

## Iceberg Workflow Examples

### Example: Catalog Link (Zero-Copy, Read-Only)

```yaml
defaultTableConfiguration:
  columnNamesToPartitionBy:
    - "1"    # Required by CLI validator, not used for Iceberg loading
  source:
    schemaName: iceberg_tpch
    databaseName: ecommerce_db
  target:
    schemaName: public
    databaseName: TARGET_DB
    tableType: iceberg
    icebergConfig:
      catalog: my_glue_catalog_integration
      externalVolume: my_iceberg_ext_vol

tables:
  - source:
      tableName: region
    target:
      tableName: region
      icebergConfig:
        catalogTableName: region    # Bare name — namespace prepended from CATALOG_NAMESPACE
  - source:
      tableName: nation
    target:
      tableName: nation
      icebergConfig:
        catalogTableName: nation    # Bare name — namespace prepended from CATALOG_NAMESPACE
```

Generated DDL (per table):

```sql
CREATE OR REPLACE ICEBERG TABLE TARGET_DB.PUBLIC.region
  CATALOG = 'my_glue_catalog_integration'
  CATALOG_TABLE_NAME = 'iceberg_tpch.region'
  EXTERNAL_VOLUME = 'my_iceberg_ext_vol'
```

### Example: Convert to Managed (Zero-Copy, Full DML)

```yaml
defaultTableConfiguration:
  columnNamesToPartitionBy:
    - "1"    # Required by CLI validator, not used for Iceberg loading
  source:
    schemaName: iceberg_tpch
    databaseName: ecommerce_db
  target:
    schemaName: public
    databaseName: TARGET_DB
    tableType: iceberg
    icebergConfig:
      catalog: my_glue_catalog_integration
      externalVolume: my_iceberg_ext_vol

tables:
  - source:
      tableName: orders
    target:
      tableName: orders
      icebergConfig:
        catalogTableName: orders    # Bare name — namespace prepended automatically
        migrationStrategy: convert_to_managed
```

Generated DDL:

```sql
-- Step 1: Create catalog-linked table
CREATE OR REPLACE ICEBERG TABLE TARGET_DB.PUBLIC.orders
  CATALOG = 'my_glue_catalog_integration'
  CATALOG_TABLE_NAME = 'iceberg_tpch.orders'
  EXTERNAL_VOLUME = 'my_iceberg_ext_vol'

-- Step 2: Convert to Snowflake-managed
ALTER ICEBERG TABLE TARGET_DB.PUBLIC.orders CONVERT TO MANAGED
```

> You **must** set `migrationStrategy: convert_to_managed` explicitly — auto-detection defaults to `catalog_link` for external catalogs.

### Example: Copy Files (Server-Side Binary Copy)

```yaml
defaultTableConfiguration:
  columnNamesToPartitionBy:
    - "1"    # Required by CLI validator, not used for Iceberg loading
  source:
    schemaName: public
    databaseName: analytics_db
  target:
    schemaName: public
    databaseName: TARGET_DB
    tableType: iceberg
    icebergConfig:
      catalog: SNOWFLAKE
      icebergSpec: v2
      storageMode: compatible
      loadMode: ADD_FILES_COPY
      externalVolume: my_iceberg_ext_vol
      baseLocationPrefix: migrations/redshift
  extraction:
    strategy: unload
    externalStage: TARGET_DB.PUBLIC.S3_EXTERNAL_STAGE
  targetPartitionSizeMb: 512

tables:
  - source:
      tableName: customers
    target:
      tableName: customers
```

Generated DDL and DML:

```sql
-- Step 1: Infer schema from Parquet files
SELECT * FROM TABLE(
  INFER_SCHEMA(
    LOCATION => '@TARGET_DB.PUBLIC.ICEBERG_SOURCE_STAGE',
    FILE_FORMAT => 'PARQUET'
  )
);

-- Step 2: Create the Iceberg table
CREATE ICEBERG TABLE TARGET_DB.PUBLIC.customers (col1 NUMBER(38,0), col2 VARCHAR, ...)
  CATALOG = 'SNOWFLAKE'
  EXTERNAL_VOLUME = 'my_iceberg_ext_vol'
  BASE_LOCATION = 'migrations/redshift/TARGET_DB/PUBLIC/customers'

-- Step 3: Binary copy of Parquet files
COPY INTO TARGET_DB.PUBLIC.customers
  FROM '@TARGET_DB.PUBLIC.ICEBERG_SOURCE_STAGE'
  LOAD_MODE = ADD_FILES_COPY
  MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE
  PATTERN = '.*\.parquet'
```

### Example: Mixed Strategies (Native + Iceberg in One Workflow)

```yaml
defaultTableConfiguration:
  columnNamesToPartitionBy:
    - "1"    # Required by CLI validator
  source:
    schemaName: public
    databaseName: analytics_db
  target:
    schemaName: public
    databaseName: TARGET_DB
    tableType: iceberg
    icebergConfig:
      catalog: SNOWFLAKE
      icebergSpec: v2
      storageMode: compatible
      loadMode: ADD_FILES_COPY
      externalVolume: my_iceberg_ext_vol
      baseLocationPrefix: migrations/redshift
  targetPartitionSizeMb: 512

tables:
  # copy_files — inherits default icebergConfig (catalog=SNOWFLAKE)
  - source:
      tableName: customers
    target:
      tableName: customers

  # catalog_link — overrides to external catalog
  - source:
      tableName: events
    target:
      tableName: events
      tableType: iceberg
      icebergConfig:
        catalog: my_glue_catalog_integration
        externalVolume: my_iceberg_ext_vol
        catalogTableName: events    # Bare name — namespace prepended from CATALOG_NAMESPACE

  # convert_to_managed — explicit strategy override
  - source:
      tableName: orders
    target:
      tableName: orders
      tableType: iceberg
      icebergConfig:
        catalog: my_glue_catalog_integration
        externalVolume: my_iceberg_ext_vol
        catalogTableName: orders    # Bare name — namespace prepended automatically
        migrationStrategy: convert_to_managed
```

---

## Iceberg Data Type Mapping Reference

DMVF picks the Iceberg column types itself from the effective `icebergConfig`
(`TypeMappingLoader` → `build_iceberg_mappings` in
`dmvf/data-migration-orchestrator/src/data_migration_orchestrator/data_migration_core/type_mappings/iceberg_mappings.py`).
The mapping depends on the **profile**, `(icebergSpec, storageMode, loadMode)`.

`loadMode` decides the column types first. Under `FULL_INGEST`, `storageMode` changes no column type:
it sets only `STORAGE_SERIALIZATION_POLICY` (`COMPATIBLE` or `OPTIMIZED`). Under `ADD_FILES_COPY` on
v3, `storageMode: native` does change types.

- **`ADD_FILES_COPY` + `storageMode: compatible`** (v2 or v3): `ADD_FILES_COPY` registers the staged
  Parquet unchanged and cannot retype a footer, so DMVF maps `TIME`, `TIMESTAMP` and geospatial
  columns to `VARCHAR`, matching the string footers the extractor writes. `DATE` stays `DATE`, except
  Redshift `DATE`, which lands as `VARCHAR` on every profile. The exception is SQL Server
  `cloud_direct` and `regular` extracts, whose Parquet is already typed: `TIME` stays `TIME`, and
  `DATETIME`, `DATETIME2` and `SMALLDATETIME` land as `TIMESTAMP_NTZ(6)` (`DATETIMEOFFSET` stays
  `VARCHAR`).
- **`ADD_FILES_COPY` + `storageMode: native`** (v3 only): timestamps land as `TIMESTAMP_NTZ(6)` and
  `TIME` as `TIME` where the extractor writes native Parquet temporals (SQL Server, for example).
  Redshift and Teradata temporals (`TIME`, `TIMETZ`, `TIMESTAMP`, `TIMESTAMPTZ`, and their
  `WITH TIME ZONE` forms) stay `VARCHAR`: `UNLOAD` and `WRITE_NOS` write them as UTF8 string footers,
  and footer reconciliation (`reconcile_footer` in `iceberg_mappings.py`) keeps the DDL on `VARCHAR`.
  `ARRAY` lands as `ARRAY(VARCHAR)`; geospatial and the other semi-structured columns stay `VARCHAR`.
- **`FULL_INGEST`** (v2 or v3, either storage mode): the transform COPY casts the staged values, but a
  temporal is promoted only when every value the source type can hold fits the Iceberg type
  (`_FULL_INGEST_LOSSLESS_TEMPORALS_BY_DIALECT` in `iceberg_mappings.py`). Every other `TIME` and
  `TIMESTAMP` type stays `VARCHAR`; `DATE` stays `DATE`, except Redshift `DATE`. Geospatial columns keep native types on v3 only. FULL_INGEST is accepted only for Redshift
  `unload`, SQL Server `cet_as` / `cloud_direct` / `regular` (without BCP), and Teradata `write_nos` (or
  a `sourceDataStage` table on those sources).

| Source | Promoted under `FULL_INGEST` (v2 and v3) | Stays `VARCHAR`, and why |
|---|---|---|
| SQL Server | `DATETIME`, `SMALLDATETIME` → `TIMESTAMP_NTZ(6)`; `DATE` stays `DATE` | `DATETIME2`, `TIME`: FULL_INGEST truncates the 7th fractional digit. `DATETIMEOFFSET`: Iceberg has no `TIMESTAMP_TZ`, and `TIMESTAMP_LTZ` drops the offset |
| Redshift | `TIME` → `TIME(6)` | `DATE`, `TIMESTAMP`, `TIMESTAMPTZ`: they hold years before 1 AD (and `DATE` reaches 5874897 AD), so the extract stages signed-year ISO text. `TIMETZ`: Iceberg has no zoned time |
| Teradata | none; `DATE` stays `DATE` | `TIME`, `TIMESTAMP`, with or without zone: Teradata stores seconds 60 and 61, which Snowflake cannot hold |

### Default Iceberg Target Types by Profile

| Source type family (examples) | `ADD_FILES_COPY` + `compatible` | `FULL_INGEST` v2 | `FULL_INGEST` v3 |
|---|---|---|---|
| Small integers (`SMALLINT`, `INT`, `INTEGER`, `TINYINT`) | `INTEGER` | `INTEGER` | `INTEGER` |
| Big integers (`BIGINT`, `INT8`) | `BIGINT` | `BIGINT` | `BIGINT` |
| Floats (Redshift `REAL` / `FLOAT4` / `FLOAT8`, SQL Server `FLOAT` / `REAL`, Teradata `FLOAT`) | `DOUBLE` | `DOUBLE` | `DOUBLE` |
| `DECIMAL(p,s)`, `NUMERIC`, `MONEY` | Native `NUMBER(p,s)` | Native `NUMBER(p,s)` | Native `NUMBER(p,s)` |
| `CHAR` / `VARCHAR` / `NVARCHAR` | `VARCHAR` | `VARCHAR` | `VARCHAR` |
| `BOOLEAN`, `DATE` (Redshift `DATE` is `VARCHAR` on every profile) | Unchanged | Unchanged | Unchanged |
| SQL Server `DATETIME`, `SMALLDATETIME` | `VARCHAR` (`TIMESTAMP_NTZ(6)` for `cloud_direct` / `regular`) | `TIMESTAMP_NTZ(6)` | `TIMESTAMP_NTZ(6)` |
| SQL Server `DATETIME2`, `TIME` | `VARCHAR` (`TIMESTAMP_NTZ(6)` / `TIME` for `cloud_direct` / `regular`) | `VARCHAR` | `VARCHAR` |
| Redshift `TIME` | `VARCHAR` | `TIME(6)` | `TIME(6)` |
| `DATETIMEOFFSET`, `TIMESTAMPTZ`, `TIMESTAMP WITH TIME ZONE`, Redshift `TIMETZ`, Redshift / Teradata `TIMESTAMP`, Teradata `TIME` | `VARCHAR` | `VARCHAR` | `VARCHAR` |
| `GEOGRAPHY` (Teradata `ST_GEOMETRY` maps here) | `VARCHAR` | `VARCHAR` | `GEOGRAPHY` |
| `GEOMETRY` | `VARCHAR` | `VARCHAR` | `GEOMETRY(4326)`, or `GEOMETRY(n)` for an explicit non-zero SRID |
| Redshift `VARBYTE` / `VARBINARY` | `VARCHAR` | `VARCHAR` | `VARCHAR` |
| SQL Server `BINARY` / `VARBINARY` / `IMAGE`, and `TIMESTAMP` / `ROWVERSION` (a binary row version, not a date) | `BINARY` | `BINARY` | `BINARY` |
| Semi-structured (`SUPER`, `VARIANT`, `SQL_VARIANT`, `XML`, `JSON`, `ARRAY`, `OBJECT`), `INTERVAL*` | `VARCHAR` | `VARCHAR` | `VARCHAR` |

Promoted timestamps use scale 6: it covers the full date range (`NTZ(9)` cannot hold years before 1677).

**Do not add `columnTypeMappings` to flatten temporal or geospatial columns.** A `columnTypeMappings`
entry replaces DMVF's profile default for that source type, so `GEOMETRY → VARCHAR` on a v3
`FULL_INGEST` workflow throws away the native `GEOMETRY` column DMVF would have created. Only override a
type when the user asks for a different target.

### Redshift Iceberg (Glue) → Snowflake Iceberg

| Glue/Iceberg Type | Snowflake Iceberg Type | Notes |
|---|---|---|
| `boolean` | `BOOLEAN` | |
| `int` | `NUMBER(10,0)` | 32-bit integer |
| `bigint` / `long` | `NUMBER(19,0)` | 64-bit integer |
| `float` | `FLOAT` | |
| `double` | `DOUBLE` | |
| `decimal(p,s)` | `DECIMAL(p,s)` | |
| `string` | `VARCHAR` | |
| `binary` | `BINARY` | |
| `date` | `DATE` | |
| `timestamp` | `TIMESTAMP_NTZ` | |
| `timestamptz` | `TIMESTAMP_LTZ` | |
| `list<T>` | Not supported | Flatten or convert to `VARCHAR` (JSON) |
| `map<K,V>` | Not supported | Convert to `VARCHAR` (JSON) |
| `struct<...>` | Not supported | Convert to `VARCHAR` (JSON) |
