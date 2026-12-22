# Extraction strategies by source dialect

**Extraction strategy** controls *how* data leaves the source system. It is separate from **migration type** (preliminary / incremental / full) and **sync strategy** (none / full-replace / checksum / watermark).

The `data-migration-setup` state machine (`progress_setup(mode="data_migration")`) presents methods in
recommended order. Selecting one is explicit confirmation that its listed prerequisites can be met; if
not, walk down to the next option. Never infer a server-side method from table size.

After the user chooses, persist it as `data_migration_extraction_strategy` and pass
`extraction_strategy=` to `migrate_data(mode="setup", ...)`. Setup writes
`defaultTableConfiguration.extraction`; a server/cloud method also needs `external_stage=` the first
time it is applied (later calls inherit the stage already recorded in the workflow).
`odbc`, `bcp`, `pg_copy`, and `tpt` are worker methods under workflow strategy `regular`.

**`odbc` vs `regular`.** `odbc` is the explicit "plain driver read" choice and turns the dialect's
worker bulk flag **off**. Bare `regular` is the legacy value from before this ladder existed — it
means "whatever the worker's config already enables" and deliberately leaves the bulk flags alone, so
projects configured earlier keep their behavior. Prefer `odbc` when the user actually rules bulk out.

---

## SQL Server (`SqlServer`)

| Strategy | How data moves | When to use |
|----------|----------------|-------------|
| **`cet_as`** (recommended) | SQL Server CETAS → Azure Blob → Snowflake external stage | SQL Server 2022+ / compatible SKU with CETAS objects ready |
| **`cloud_direct`** | Worker streams Parquet to object storage → Snowflake external stage | Azure SQL Database, or SQL Server Iceberg when CETAS is unavailable; write credentials + matching stage ready |
| **`bcp`** (worker method; workflow `regular`) | Worker runs **BCP** for **bulk** extraction → Snowflake internal stage | `bcp` on worker PATH + `use_bcp = true` |
| **`odbc`** | Data Exchange Worker reads via Microsoft's native **`mssql-python`** driver (**Microsoft ODBC Driver** on macOS 14 and earlier, or when `extra_options` holds a keyword `mssql-python` does not accept) → Snowflake internal stage | Fallback |

**Setup required**

- Source edition with the CLR runtime: every worker method's extraction query (and SQL Server data
  validation) formats temporal columns with T-SQL `FORMAT()`, which runs on SQL Server's CLR.
  SQL Server 2012 and later, Azure SQL Database and Azure SQL Managed Instance run it with no change
  (`clr enabled` may stay `0`). **Azure SQL Edge** has no CLR and refuses `sp_configure 'clr enabled'`;
  every extraction fails with error `10347` ("Common Language Runtime(CLR) is not enabled on this
  instance"), so it cannot be a data migration source.
- [worker-local-setup/SKILL.md](../../../../data-infrastructure/worker-local-setup/SKILL.md) — SQL Server driver: `scai` installs `mssql-python` with the worker, so the ODBC driver pre-flight (`odbcinst -q -d`) applies only on macOS 14 and earlier, with BCP or CETAS, and when the worker TOML's `extra_options` holds a keyword `mssql-python` does not accept (the worker then falls back to `pyodbc`; the doctor's *SQLServer driver* row still passes)
- Worker TOML `[connections.source.sqlserver]` — standard host/port/database/credentials from `scai data worker generate-config`
- CETAS: external data source + Parquet format + matching Snowflake external stage
- BCP: Worker TOML `use_bcp = true`; workflow `extraction.strategy: regular`. There is no fallback when `bcp` is missing—the task fails. BCP always uses the worker's field/row terminators and UTF-8. It covers **bulk `data_movement` only**; other task types read through the worker's SQL Server driver. Text holding U+001E / U+001F (BCP's row and field terminators) splits its row unless the table sets `escapeBcpTerminators: true`; see [troubleshooting](./troubleshooting-reference.md#text-holding-the-bcp-terminators-sql-server-bcp). The `bcp` utility itself needs the Microsoft ODBC Driver, so with BCP the driver has to be present on every host.
- ODBC: Worker TOML `use_bcp = false`; workflow `extraction.strategy: regular`

Azure SQL Database does not support CETAS: use `cloud_direct` when its object-store prerequisites are
ready, otherwise `odbc`. SQL Server Iceberg requires `cet_as` or `cloud_direct`, never a worker read.

---

## PostgreSQL (`Postgresql`)

| Strategy | How data moves | When to use |
|----------|----------------|-------------|
| **`pg_copy`** (recommended worker method; workflow `regular`) | Worker runs `psql \copy` | `use_copy = true`; `psql` on PATH preferred |
| **`odbc`** | Worker reads through PostgreSQL ODBC | Only to rule COPY out; `use_copy = false` |

**Setup required**

- COPY: TOML `use_copy = true`. `psql` on the worker `PATH` is **preferred, not required** — when it
  is missing the worker logs and falls back to the ODBC parquet reader on its own. `use_copy = true`
  is the DEA default, so this is also what an unconfigured worker does.
- ODBC: TOML `use_copy = false` and a PostgreSQL ODBC driver on the worker. This removes the COPY
  fast path *and* its automatic fallback, so pick it only when COPY must be ruled out.
- Both write workflow YAML `extraction.strategy: regular`

**Iceberg target:** `cloud_direct` only (worker streams Parquet to object storage; write credentials + a
Snowflake external stage on the Iceberg volume's prefix). Neither worker method is offered: psql COPY
writes CSV and ODBC lands on an internal stage. The supported profiles are spec **v2** or **v3** with
`storageMode: compatible`, or **v3** with `storageMode: native`, each with `loadMode: ADD_FILES_COPY`;
`FULL_INGEST` is rejected.

---

## Oracle (`Oracle`)

| Strategy | How data moves | When to use |
|----------|----------------|-------------|
| **`dbms_cloud`** (recommended) | Oracle runs **`DBMS_CLOUD.EXPORT_DATA`** to HTTPS object storage → Snowflake **external stage** | Grants, credential/ACL, and matching stage ready |
| **`regular`** | Worker reads via **Oracle ODP.NET** (`Oracle.ManagedDataAccess`) → Snowflake internal stage | Fallback |

**Setup — `regular`**

- Worker TOML `[connections.source.oracle]` — `database` = **service name** (same as scai connection)
- Workflow: `extraction.strategy: regular`

**Setup — `dbms_cloud`**

- Oracle DBA: `EXECUTE` on `DBMS_CLOUD`, credential via `DBMS_CLOUD.CREATE_CREDENTIAL` for the target bucket/prefix
- Worker TOML under `[connections.source.oracle]`:
  - `dbms_cloud_credential_name` — credential object name in Oracle
  - `dbms_cloud_file_uri_prefix` — `https://` URI prefix for exported objects (e.g. S3 bucket path)
- Workflow YAML:
  ```yaml
  extraction:
    strategy: dbms_cloud
    externalStage: MY_DB.MY_SCHEMA.S3_EXTERNAL_STAGE
  ```
- Snowflake external stage must point at the same object-storage prefix Oracle writes to

See DMVF doc `dmvf/data-exchange-agent/docs/oracle-dbms-cloud-local-setup.md` for local dev details.

---

## Redshift (`Redshift`)

| Strategy | How data moves | When to use |
|----------|----------------|-------------|
| **`unload`** (recommended) | Redshift **`UNLOAD`** to **S3** → Snowflake **external stage** | IAM, bucket/prefix, worker fields, and matching stage ready |
| **`regular`** | Worker reads via **ODBC** → Snowflake internal stage | Fallback |

**Setup — `regular`**

- Worker TOML `[connections.source.redshift]` — standard ODBC connection fields

**Setup — `unload`**

- Worker TOML adds:
  ```toml
  unload_s3_bucket = "my-migrations-bucket"
  unload_iam_role_arn = "arn:aws:iam::123456789012:role/MyRole"
  ```
- Workflow YAML:
  ```yaml
  extraction:
    strategy: unload
    externalStage: MY_DB.MY_SCHEMA.S3_EXTERNAL_STAGE
  ```
- IAM role must trust Redshift and allow writes to the bucket; Snowflake stage uses the same S3 path

See [worker-config-reference.md](../../../../data-infrastructure/references/worker-config-reference.md#advanced-redshift-unload).

### Iceberg target (relational sources only)

Iceberg is a **target** choice (`tableType: iceberg` + `icebergConfig`), separate from extraction. It is
available for **every supported source dialect**, with one hard rule.

> **The source must be fully relational.** Migrate to Iceberg **only** when the source object is a plain
> relational table. **If the source is itself an Iceberg table (or any external / catalog-backed table),
> do not continue** — surface it to the user and stop. This migration builds a **new Snowflake-managed
> Iceberg table from relational data**; it is not a path for re-pointing or adopting data that is already
> Iceberg.
>
> **Supported flavor: a Snowflake-managed Iceberg table (spec v2 or v3) on an external volume** with
> `storageMode: compatible` (or `native` on v3) and load mode `ADD_FILES_COPY` or `FULL_INGEST`. External / AWS-Glue / other
> catalogs are out of scope. If that is not what the user wants, migrate to **native** tables instead.

Supported path:

| Path | Extraction | `migrationStrategy` | Worker? |
|------|------------|---------------------|---------|
| Relational source tables → Snowflake-managed Iceberg | the dialect's cloud/server strategy (`unload`, `cet_as`, `cloud_direct`, `write_nos`, `dbms_cloud`, `export_data`) → external stage | `copy_files` | Worker/server writes Parquet; Snowflake loads from the stage |

`catalog_link` and `convert_to_managed` operate on source data that is **already Iceberg**, so they are
**out of scope under this rule** — do not offer them and do not continue when the source is Iceberg.

Prerequisites and AWS/Snowflake setup: [iceberg-setup-reference.md](./iceberg-setup-reference.md). Workflow fields and type mappings: [workflow-config-reference.md](./workflow-config-reference.md#icebergconfig). Orchestrator detail: `dmvf/docs/data-migration-orchestrator/iceberg-migration-support.md`.

---

## Teradata (`Teradata`)

| Strategy | How data moves | When to use |
|----------|----------------|-------------|
| **`write_nos`** (recommended) | Teradata **`WRITE_NOS`** → cloud storage → Snowflake external stage | NOS + matching-stage prerequisites ready |
| **`tpt`** (worker method; workflow `regular`) | **Teradata Parallel Transporter** on worker → Snowflake internal stage | TTU/tbuild + `tpt_*` ready |
| **`odbc`** | Worker reads via **`teradatasql`** or Teradata ODBC → Snowflake internal stage | Fallback |

**Setup — `odbc`**

- Worker TOML `[connections.source.teradata]` — `database` matches workflow `source.databaseName`
- LDAP: `authentication = "LDAP"` when scai connection uses `--auth ldap`
- Sets `use_tpt_for_bulk = false`. The DEA default is `true`, so this is an explicit opt-out.

**Setup — `tpt`**

- Teradata **TTU** installed on worker host (`tbuild` available)
- Optional TOML: `tpt_delimiter`, `tpt_max_sessions`
- Workflow: `extraction.strategy: regular`; TPT is enabled only by worker `use_tpt_for_bulk` + `tpt_*` config

**Setup — `write_nos`**

- TOML `write_nos_*` fields under `[connections.source.teradata]` (see worker-config reference)
- Workflow:
  ```yaml
  extraction:
    strategy: write_nos
    externalStage: MY_DB.MY_SCHEMA.TD_NOS_STAGE
  ```

See DMVF docs: `teradata-odbc-extraction.md`, `tpt-extraction.md`, `write-nos-extraction.md` under `dmvf/docs/data-migration-orchestrator/`.

---

## Azure Synapse (`synapse`)

Dedicated and serverless pools share this `sourceLanguage`; pool type is worker config, not a second
wizard dialect.

1. **`cet_as`** (recommended): CETAS to Azure Blob; requires external data source, Parquet format, and a
   Snowflake external stage on the same prefix.
2. **`cloud_direct`**: worker streams Parquet to object storage; write credentials + matching stage ready.
3. **`regular`**: ODBC fallback (native tables only).

Synapse has **no BCP** path. Iceberg offers only `cet_as` and `cloud_direct` — not `regular`.

## BigQuery (`BigQuery`)

1. **`export_data`** (recommended): BigQuery `EXPORT DATA` to GCS; requires source and Snowflake service
   accounts plus a matching Snowflake external stage.
   Put the bucket (and prefix) in the workflow config as top-level `exportDataGcsBucket` /
   `exportDataGcsPrefix` (`scai data migrate generate-config --export-data-gcs-bucket <BUCKET>
   --export-data-gcs-prefix <PREFIX>`); `scai data migrate start` writes them into the local worker config.
2. **`regular`**: worker BigQuery client fallback.

## DB2 (`Db2`)

1. **`cloud_direct`** (recommended): worker streams Parquet to object storage; requires write credentials
   plus a matching Snowflake external stage.
2. **`regular`**: `ibm_db` worker fallback.

---

## Files the user already extracted (`prestaged`, any dialect)

`prestaged` is not a rung of the extraction ladder: it is for a user who **already has the data in a
bucket** (their own export tool, or no worker may reach the source). Nothing is extracted and no
worker task runs; the orchestrator loads the files behind a Snowflake external stage. Offer it only
when the user says the files exist, or asks to load from a bucket.

- **Setup:** `migrate_data(mode="setup", extraction_strategy="prestaged", external_stage="@DB.SCH.STAGE")`,
  or `scai data migrate generate-config --extraction-strategy prestaged` (writes `<EXTERNAL_STAGE>`).
  The user creates the stage and its storage integration; DMV only checks the stage exists.
- **Per table:** `extraction.path` is the prefix under the stage that holds that table's files. It
  defaults to the source table name; set it when the files sit elsewhere, or when the source name
  holds a space, quote, backslash or semicolon (the run rejects those as a default).
- **Bucket layout:** Parquet files only (`.parquet`, `.parq`), sub-prefixes included, all loaded in one
  `COPY INTO`. The batch is ready only once a `_SUCCESS` or `manifest.json` sits at the top of the
  prefix, written last; without it the table's load fails rather than load a half-written export.
  A ready prefix with no data files loads 0 rows.
- **Schema:** inferred from the Parquet files (`INFER_SCHEMA`, first 1000 files), so every file of a
  batch should share one schema. To choose target types, create the target table first.
- **Rejected for a prestaged table** (`ConfigurationError` at start): `synchronization` other than
  `none`, `loading.strategy: snowpipe`, `columnTypeMappings`, `whereClauseCriteria`,
  `continueIdentityColumns`, `loadSegmentation`, `escapeBcpTerminators`, `replacePartitions`,
  `ignoreTargetCheckConstraints`, an Iceberg target (use `icebergConfig.sourceDataStage`), and a
  workflow with `preflight: true`. CSV files are refused.
- `scai data migrate start` still starts a worker today; it sits idle for prestaged tables.

```yaml
defaultTableConfiguration:
  extraction:
    strategy: prestaged
    externalStage: "@LANDING_DB.RAW.S3_EXPORT_STAGE"
tables:
  - source: { databaseName: SALES, schemaName: dbo, tableName: orders }
    target: { databaseName: TGT, schemaName: PUBLIC, tableName: ORDERS }
    extraction:
      path: exports/2026-11-17/orders/   # files + _SUCCESS under @LANDING_DB.RAW.S3_EXPORT_STAGE/exports/2026-11-17/orders/
```

---

## After choosing a strategy

1. Selection is user attestation: prerequisites are expected, not live-probed by the wizard.
2. `migrate_data(mode="setup")` writes the normalized workflow strategy. A server/cloud method needs
   `external_stage` the first time it is applied; later calls inherit the stage already recorded in
   the workflow, so a plain re-run does not have to replay it. Setup then runs Data Doctor for evidence.
3. `data_infrastructure(mode="up")` applies the worker flag for an explicit `bcp` / `pg_copy` / `tpt` /
   `odbc` choice. It leaves the flags alone for legacy `regular` and for server/cloud methods (where
   they are inert), and reports a warning rather than refusing to start if the TOML has no matching
   connection table.
4. `migrate_data(mode="run")` validates the final YAML and fails closed when an external stage is
   missing; create-workflow/start run Doctor gates again.

> Setup owns `defaultTableConfiguration.extraction.strategy`: re-running it re-applies the persisted
> method over a hand-edit. Change the method with `extraction_strategy=`, not by editing the YAML.

## External stage, unload path, and Iceberg prefix must match

Every server/cloud strategy writes the data files to **one exact cloud location**; the Snowflake
external stage is only how the orchestrator reads them back. These must describe the **same bucket or
container and the same path**:

| Strategy | Where the data is written | What must match it |
|----------|---------------------------|--------------------|
| `cloud_direct` (S3, GCS) | Worker's `[connections.target.s3|gcs]` `bucket_name` + `prefix`. S3 also needs `region_name` (omitted, the client uses us-east-1). On SPCS, `worker setup` stores the config's keys / GCS key file as a Snowflake secret, not plain env values | `extraction.externalStage` URL |
| `cloud_direct` (Azure) | Container (+ optional `prefix`) plus the orchestrator's `task_results/workflows/...` path | stage URL at the container + `prefix`, so `@stage/task_results/...` is where the files are |
| `cet_as` | SQL Server / Synapse `EXTERNAL DATA SOURCE` location + `cet_as_path_prefix` | `extraction.externalStage` URL |
| `unload` | Redshift `unload_s3_bucket` (+ prefix) | `extraction.externalStage` URL |
| `write_nos` | Teradata authorization object's cloud location | `extraction.externalStage` URL |
| `dbms_cloud` | Oracle `dbms_cloud_file_uri_prefix` | `extraction.externalStage` URL |
| `export_data` | BigQuery `exportDataGcsBucket` / `exportDataGcsPrefix` | `extraction.externalStage` URL |
| `prestaged` | The user's own export, under `extraction.path` (default: the source table name) | `extraction.externalStage` URL is the bucket root those paths sit under |

The stage URL in that table is also the unload path that must sit on the Snowflake external volume.
Confirm it before run: [object-store path restrictions](../../../../data-infrastructure/references/object-store-path-restrictions.md).
