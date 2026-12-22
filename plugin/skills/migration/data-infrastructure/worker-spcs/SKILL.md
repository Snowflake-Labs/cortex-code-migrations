---
name: worker-spcs
description: Deploy the Data Exchange Worker on Snowpark Container Services (SPCS) — image selection, Snowflake Secrets, CREATE SERVICE SQL generation, and Windows authentication with a Kerberos keytab when SQL Server requires it. Triggers: SPCS worker, container worker, snowpark container, deploy worker SPCS, spcs deployment, windows authentication, kerberos keytab.
parent_skill: data-infrastructure-setup
license: Proprietary. See License-Skills for complete terms
---

# Worker Setup — SPCS

`<metadata_database>` below is `.scai/config/plugin.yml` `metadata_database` (`SNOWCONVERT_AI` unless
overridden): this project's workflows, tasks and results live there, and `SNOWCONVERT_AI` may hold another
project's.
`scai` commands you run from the project's directory read the same pin (an exported
`CUSTOM_SNOWCONVERT_DATABASE` still wins), so a custom metadata database is supported: never tell the user it
must be `SNOWCONVERT_AI`. Repointing a set-up project needs the new database to exist, or
`configure(recreate_metadata_database=true)`. While the old one still runs its orchestrator or unfinished
workflows, `configure` refuses the move until the user settles it (see
[configure-snowflake-target](../../setup/configure-snowflake-target.md#step-4-handle-a-missing-or-unreachable-database)).

Deploy the Data Exchange Worker as a Snowpark Container Services (SPCS) service. SPCS automatically provides Snowflake authentication via `@SPCS_CONNECTION` — no Snowflake credentials are needed in the service spec.

> Run worker instances on a compute pool that will stay **active** for the full migration. SPCS automatically restarts instances if they stop.

## Windows authentication

When the project's source is SQL Server, run this before Step 1. Step 1's `scai data worker setup` rejects a Windows connection that has no `kerberos_principal`, and it does not create the keytab secrets.

```bash
scai connection list -l sqlserver --json
```

Find the row whose `name` is the project's `source_connection`. Read `auth_method` inside `credentialsMaskedJson`.

| `auth_method` | Action |
|---------------|--------|
| `windows` | Read [`../references/sqlserver-spcs-windows-auth.md`](../references/sqlserver-spcs-windows-auth.md) and follow it through worker setup. It runs `scai data worker setup`. Then skip Steps 1–4 and continue at Step 5, using the service name setup printed (`DATA_EXCHANGE_WORKER_SERVICE` unless a custom name was set). Step 3's username and password secrets do not apply. Start at **Save the source connection** when `kerberos_principal` is missing; otherwise start at **Create the Kerberos secrets**. |
| anything else | Continue at Step 1. |

When the source is not SQL Server, continue at Step 1.

## Step 1 — Image Version

The worker image version is **pinned to your `scai` CLI release** — do not use `SHOW IMAGES` to pick the latest tag, as it may be incompatible with this version of the CLI.

Get the pinned version by running the setup command (it logs the image it would use):

```bash
scai data worker setup --compute-pool <compute_pool>
```

The CLI logs: `Using pinned Data Exchange Worker image: /snowflake/images/snowflake_images/data-exchange-worker:<version>`

Record that exact version tag (e.g., `1.11.1`). Use it as `<version>` in all subsequent steps. If the setup command succeeds and creates the SPCS service automatically, **you are done** — skip to Step 5 (Verify and Remind). Only continue through the remaining steps if you need to customize the service spec (e.g., to set a custom compute pool instance size or add external access integrations).

**Note:** The image tag is a version number (e.g., `1.12.0`), not a platform identifier. The source database type is controlled by the `DATA_SOURCE_TYPE` environment variable. Read it from the project's scai source connection:

| Source system | `DATA_SOURCE_TYPE` |
|---------------|--------------------| 
| SQL Server    | `sqlserver`        |
| Azure Synapse | `azure_synapse`    |
| Redshift      | `redshift`         |
| Oracle        | `oracle`           |
| Teradata      | `teradata`         |
| PostgreSQL    | `postgresql`       |
| BigQuery      | `bigquery`         |

## Step 2 — Affinity Label

**In all steps below, substitute every `<placeholder>` token with its actual value — never output a literal `<placeholder>` string. Key substitutions:**
- `<label>` — the affinity label confirmed in this step
- `<project>` — slug derived the same way as `<label>`, used for naming secrets
- `<version>` — the image version from Step 1
- `<compute_pool>` — from the compute pool configured in the parent skill's Question 0
- `<source_type>`, `<host>`, `<port>`, `<database>` — from the project's scai source connection
- `<warehouse>` — from the parent skill's Question 2
- `<replica_count>` — the instance count the user provides in Step 4

Affinity binds this worker to the workflow it should process — see the [Affinity Reference](../references/affinity-reference.md) for the model (and which affinity each orchestrator serves). The automatic `scai data worker setup` path uses the project's stable default. The custom service-spec path below needs an explicit label because `AGENT_AFFINITY` must exactly match the workflow.

Propose a short, stable label for this source database/server, for example `mdx-salesnorth`.

Tell the user:

> This custom worker needs an explicit affinity label. Proposed label: **`<label>`**. I will set it once with `configure(affinity="<label>")` and use the same value as the worker's `AGENT_AFFINITY`. Confirm or provide a different label.

Wait for the user to confirm or override, then set it: `configure(affinity="<label>")`. **Note the final label — it is used in Steps 4 and 5 as `AGENT_AFFINITY`; it must equal the workflow affinity.**

**Azure Synapse:** `scai data worker setup` provisions this dialect. Set `DATA_SOURCE_TYPE` to `azure_synapse`. Dedicated vs serverless is `DATA_SOURCE_POOL_TYPE` (`dedicated` / `serverless`). SQL auth uses the username/password secrets in Step 3. Service principal (`--auth service-principal`) becomes `DATA_SOURCE_MODE=azure_ad`; the same Snowflake password secret is mounted as `DATA_SOURCE_CLIENT_ID` / `DATA_SOURCE_CLIENT_SECRET`. `interactive` cannot run on a headless worker.

**BigQuery:** `scai data worker setup` provisions this dialect from a connection added with `scai connection add-bigquery --auth service-account`. Application Default Credentials are refused: the container has no metadata server to read them from. Setup reads the service-account JSON key file, refuses anything that is not a `service_account` key or is over 64 KiB, and stores the key base64-encoded in the PASSWORD field of a Snowflake secret mounted as `BIGQUERY_CREDENTIALS_JSON_BASE64`. No username or password is mounted, so Step 3's secrets do not apply. The spec sets `DATA_SOURCE_TYPE=bigquery`, `DATA_SOURCE_HOST=bigquery.googleapis.com`, `DATA_SOURCE_PORT=443`, `DATA_SOURCE_DATABASE=<dataset>`, `DATA_SOURCE_PROJECT_ID=<gcp_project>`, and `DATA_SOURCE_LOCATION` when the connection has one (the worker defaults to `US`). Egress covers `bigquery.googleapis.com:443`, `oauth2.googleapis.com:443`, and `storage.googleapis.com:443`. For `export_data`, the worker config's `export_data_gcs_bucket` / `export_data_gcs_prefix` become `EXPORT_DATA_GCS_BUCKET` / `EXPORT_DATA_GCS_PREFIX`. A deployed worker bound to another GCP project is refused, as for any other source: re-run with `--yes` to drop and recreate it, or pass `--service-name <name>` for a separate worker.

## Step 3 — Snowflake Secrets for Source Credentials

SPCS uses `@SPCS_CONNECTION` for Snowflake authentication automatically. You only need to create Snowflake Secrets for the **source database credentials**.

Ask the user if they already have Snowflake Secrets for the source database username and password.

| Answer | Action |
|--------|--------|
| **Already have secrets** | Note the secret names — they are referenced in Step 4. Continue to the Oracle/Teradata check below. |
| **Need to create them** | Run the SQL below in a Snowflake session, then wait for the user to confirm the secrets were created. |

```sql
CREATE SECRET <project>_SOURCE_USERNAME
  TYPE = GENERIC_STRING
  SECRET_STRING = '<username>';

CREATE SECRET <project>_SOURCE_PASSWORD
  TYPE = GENERIC_STRING
  SECRET_STRING = '<password>';
```

Substitute `<username>` with the source database username. For `<password>`: **do not ask the user to type the password in the chat** — instruct them to fill it directly into the SQL statement in their Snowflake session before running it.

Note the exact secret names — they are referenced in Step 4.

**Wait for the user to confirm the secrets are created before continuing.**

**BigQuery (custom spec only):** skip the username/password secrets above. Store the base64 of the service-account key file in one PASSWORD secret; the user fills the key in their own Snowflake session (`base64 < key.json | tr -d '\n'`), never in the chat:

```sql
CREATE SECRET <project>_BIGQUERY_KEY
  TYPE = PASSWORD
  USERNAME = '<service_account_email>'
  PASSWORD = '<base64_of_key_file>';
```

The custom path also needs an `EXTERNAL_ACCESS_INTEGRATION` whose network rule allows `bigquery.googleapis.com:443`, `oauth2.googleapis.com:443`, and `storage.googleapis.com:443`.

> **Non-SPCS / local workers:** Snowflake Secrets above apply to SPCS container services only. For external vaults, AWS Secrets Manager REST providers, or `$(...)` command substitution in worker TOML, see [Advanced: Secrets management](../references/worker-config-reference.md#advanced-secrets-management).

**Oracle and Teradata only:** The container requires outbound network access to the source database host. Neither needs a NuGet driver endpoint. Oracle needs no other host: the worker uses `oracledb` thin mode and installs no client. Teradata also needs PyPI, because the worker pip-installs `teradatasql` at runtime: `pypi.org:443` and `files.pythonhosted.org:443`. Ask the user to provide an `EXTERNAL_ACCESS_INTEGRATION` covering these hosts. If they do not have one, show:

```sql
CREATE NETWORK RULE <project>_DRIVER_EGRESS
  TYPE = HOST_PORT
  MODE = EGRESS
  -- Oracle:   VALUE_LIST = ('<host>:<port>');
  VALUE_LIST = ('<host>:<port>', 'pypi.org:443', 'files.pythonhosted.org:443');

CREATE EXTERNAL ACCESS INTEGRATION <project>_DRIVER_ACCESS
  ALLOWED_NETWORK_RULES = (<project>_DRIVER_EGRESS)
  ENABLED = TRUE;
```

Where `<host>` and `<port>` are the source database host and port from the project's scai source connection.

Note the integration name — it is appended to the `CREATE SERVICE` statement in Step 4.

**Wait for the user to confirm the integration is ready before continuing.**

## Step 4 — Generate and Run CREATE SERVICE SQL

Ask the user how many worker instances they want. Recommend 2–3 for most migrations. `MAX_PARALLEL_TASKS` defaults to `4` — the user may adjust this based on their source system's capacity.

Show the complete `CREATE SERVICE` statement assembled from the project values and **wait for user confirmation before executing**:

```sql
CREATE SERVICE <metadata_database>.DATA_MIGRATION.DATA_EXCHANGE_SERVICE
  IN COMPUTE POOL <compute_pool>
  FROM SPECIFICATION $$
    spec:
      containers:
        - name: agent
          image: snowflake/images/snowflake_images/data-exchange-worker:<version>
          env:
            DATA_SOURCE_TYPE: <source_type>
            DATA_SOURCE_HOST: <host>
            DATA_SOURCE_PORT: <port>
            DATA_SOURCE_DATABASE: <database>
            SNOWFLAKE_WAREHOUSE: <warehouse>
            MAX_PARALLEL_TASKS: 4
            AGENT_AFFINITY: <label>
          resources:
            requests:
              memory: 2Gi
              cpu: 0.1
          secrets:
            - snowflakeSecret: <project>_SOURCE_USERNAME
              envVarName: DATA_SOURCE_USERNAME
            - snowflakeSecret: <project>_SOURCE_PASSWORD
              envVarName: DATA_SOURCE_PASSWORD
  $$
  MIN_INSTANCES = <replica_count>
  MAX_INSTANCES = <replica_count>;
```

**BigQuery:** set `DATA_SOURCE_HOST: bigquery.googleapis.com`, `DATA_SOURCE_PORT: 443`, `DATA_SOURCE_DATABASE: <dataset>`, and add `DATA_SOURCE_PROJECT_ID: <gcp_project>` (plus `DATA_SOURCE_LOCATION: <location>` when not `US`). Replace the two `secrets` entries with the key secret, which needs `secretKeyRef` because it is a PASSWORD secret:

```yaml
          secrets:
            - snowflakeSecret: <project>_BIGQUERY_KEY
              secretKeyRef: password
              envVarName: BIGQUERY_CREDENTIALS_JSON_BASE64
```

**Resource sizing:** The `memory: 2Gi / cpu: 0.1` values above match `scai data worker setup` (`SpcsServiceSpec` defaults; no resource limits). A `CPU_X64_S` pool can schedule them. Raise the request only if the user has a measured need; a `cpu: 6` request needs `CPU_X64_M`.

**Pool fit:** with the `scai` request, the orchestrator and two or three workers share one or two nodes.
Keep the pool at `MIN_NODES = 1` and `AUTO_SUSPEND_SECS = 60` (see [Sizing a pool that also runs SPCS workers](../compute-pool-setup/SKILL.md#sizing-a-pool-that-also-runs-spcs-workers)).
Adding replicas beyond what the source can serve raises the bill without speeding up the load.

**Oracle/Teradata:** Add `EXTERNAL_ACCESS_INTEGRATIONS = (<project>_DRIVER_ACCESS)` on the line before `MIN_INSTANCES`.

After the user confirms, instruct them to run the statement in a Snowflake session.

## Step 5 — Verify and Remind

Check service status:

```sql
SELECT SYSTEM$GET_SERVICE_STATUS('<metadata_database>.DATA_MIGRATION.DATA_EXCHANGE_SERVICE');
```

Confirm all instances show `READY`. If any instance is not ready after a few minutes, check logs:

```sql
SELECT SYSTEM$GET_SERVICE_LOGS('<metadata_database>.DATA_MIGRATION.DATA_EXCHANGE_SERVICE', 0, 'agent', 100);
```

**Wait for all instances to reach `READY` status before continuing.**

Then tell the user:

> **Important:** When you configure your migration workflow, set the affinity to **`<label>`**. Without this, the orchestrator will not route tasks to your workers.
>
> To check worker status at any time:
> ```sql
> SELECT SYSTEM$GET_SERVICE_STATUS('<metadata_database>.DATA_MIGRATION.DATA_EXCHANGE_SERVICE');
> ```

## Done

The SPCS worker service is deployed and all instances are READY. Return control to the parent skill, which runs Level 1 Data Doctor before proceeding.
