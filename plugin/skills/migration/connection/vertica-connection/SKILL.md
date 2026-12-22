---
name: vertica-connection
description: Connect to a source Vertica database for migration to Snowflake using scai CLI. Triggers: vertica, opentext vertica, source connection, source database, connect to vertica, add vertica connection.
license: Proprietary. See License-Skills for complete terms
---

# Vertica Connection Skill

## On Entry

Tell the user:
> **Setting up Vertica connection** — I'll configure and test a connection to your source Vertica database. I'll need a few connection details, and the Vertica .NET driver (a NuGet package) on first use.

## Prerequisites

- Network access to the Vertica cluster
- A Vertica user with read access to the `v_catalog` system tables and to the objects to extract
- The Vertica .NET driver NuGet package (`Vertica.Data.nupkg`), see Step 1. It is a proprietary client driver that `scai` does not bundle; you supply it once with `--driver-path` and `scai` caches it machine-wide. **Code pipeline only** (connection test, `scai code extract`)
- The `scai` CLI installed and available

## Required Connection Details

### Standard Auth (only auth method supported)

| Parameter | Required | Description |
|-----------|----------|-------------|
| `-s, --source-connection` | Yes | Friendly name for this source connection |
| `--auth` | Yes | `standard` |
| `--host` | Yes | Vertica host (any node of the cluster) |
| `--port` | No | TCP port (default: `5433`) |
| `--database` | Yes | Database name |
| `--user` | Yes | Vertica username |
| `--password` | Yes | Vertica password (prompted securely if omitted; never pass it inline) |
| `--ssl` | No | `true` or `false` to force TLS on or off; omit to keep the driver's default |

## Workflow

### Step 1: Provision the Vertica Driver

The required driver is the `Vertica.Data` NuGet package (a managed `.NET` ADO.NET provider). Resolve it by following the canonical bootstrap flow:

> **Driver bootstrap:** see [`../references/driver-bootstrap.md`](../references/driver-bootstrap.md) with parameters
> `<dialect>=vertica`, `<package>=Vertica.Data`, `<driver_file>=Vertica.Data.nupkg`,
> `<cache_dir>=~/.snowflake/scai/drivers/vertica/`,
> `<nuget_url>=https://www.nuget.org/api/v2/package/Vertica.Data`.

Follow it silently; don't narrate the flow or its step labels to the user.

**Naming guard:** the driver is a `.NET` NuGet package, **not** a JDBC or ODBC driver. Refer to it only as "the Vertica driver" or "the Vertica NuGet package" when talking to the user.

The first SCAI invocation called out by the bootstrap is the `configure` tool call in Step 5: pass `driver_path=<PATH>` there if the driver was not already cached.

### Step 2: Ask How to Provide Credentials

Ask the user:
> "I need the following to connect to Vertica:
> - **Host**
> - **Port** (default `5433`)
> - **Database name**
> - **Username**
>
> How would you like to provide these? For security, enter the password only in the masked terminal prompt; do not send it in chat."

Options:
1. **1Password** — Credentials stored in 1Password vault
2. **Enter manually** — Provide values directly

### Step 3: Route Based on Answer

| User says | Action |
|-----------|--------|
| "1Password" | Follow `../1PASSWORD.md` |
| "Enter manually" | Proceed to Step 4 |
| Other credential manager | Check if `../references/<NAME>.md` exists; if not, ask user to explain their setup. Prefer managers that resolve the value inside the same command (`op run`); a store `scai` cannot read is not a path. |

### Step 4: Add the Connection

```bash
scai connection add-vertica \
  -s <CONNECTION_NAME> \
  --auth standard \
  --host <HOST> \
  --port <PORT> \
  --database <DATABASE> \
  --user <USERNAME>
```

- Omit `--port` if the server uses the default (`5433`).
- Add `--ssl true` when the cluster requires TLS.
- The CLI prompts for the password securely. Never include it in the command line.
- When your `bash` has no terminal (the desktop app), that prompt cannot be answered. Get the password with the app's `request_secret` tool and follow the app's rule for filling it into the command; never ask for it in chat.

### Step 5: Save and Test Source Connection

Call the `configure` tool with `source_connection` set to `<CONNECTION_NAME>` (and `driver_path=<PATH_TO_NUPKG>` when the driver is not yet cached). The MCP server runs `scai connection test` internally and only persists the connection if the test passes.

- **On success:** the response includes `connection_test: ok`.
- **On failure:** the tool returns an error containing the scai message. Surface it to the user, help them fix the issue, then re-run `configure(source_connection=<CONNECTION_NAME>)`.

**Common errors:**

| Error | Cause | Solution |
|-------|-------|----------|
| `Driver not found` | `driver_path` omitted on first use, or the cached file is corrupt | Re-run `configure(source_connection=<CONNECTION_NAME>, driver_path=<PATH_TO_NUPKG>)` |
| `Operation timed out` | Network / firewall | Check VPN, security groups, firewall rules |
| `Invalid username or password` | Bad credentials | Re-check username and password |
| `Database ... does not exist` | Wrong database name | Verify the database name on the cluster |

## CHECKPOINT

Confirm with user:
- [ ] `configure` returned `connection_test: ok`
- [ ] Connection appears in `scai connection list -l vertica --json`
- [ ] Source connection saved to session config

## On Completion

After the CHECKPOINT passes, tell the user:
> **Connection configured** — Successfully connected to Vertica using connection `<connection_name>`.

Then return to the calling skill.

## Security Rules

- **NEVER** log or display secrets (passwords) in plain text.
- **NEVER** include secrets in command-line arguments that might be logged. Omit `--password`; the CLI prompts for it securely in an interactive terminal.
- A credential manager helps only when it resolves the value inside the same command (1Password `op run`). Storing the password elsewhere first does not, because `scai` reads credentials only from its own files under `~/.snowflake/scai/connections/`.

## Quick Reference

| Action | Command |
|--------|---------|
| Add connection | `scai connection add-vertica -s NAME --auth standard --host HOST --port 5433 --database DB --user USER` |
| Test connection | `configure(source_connection=NAME)` (add `driver_path=PATH_TO_NUPKG` on first use) |
| List connections | `scai connection list -l vertica --json` |
| Set default | `scai connection set-default -l vertica -s NAME` |
| Extract code | `scai code extract -s NAME --json` (add `--driver-path PATH_TO_NUPKG` on first use) |
