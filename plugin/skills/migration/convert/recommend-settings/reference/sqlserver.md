# SQL Server conversion-setting hints

Signal → setting mappings. Grep `source/` for each signal; if found, consider the setting.
Only propose settings that appear in the `scai code convert --list-settings --json` catalog for this project.

| Signal (grep in source/) | Setting (`--longName`) | Proposed | Why |
|---|---|---|---|
| `CREATE TRIGGER` (or `CREATE OR ALTER TRIGGER`) | `--enable-sql-server-triggers` | enable | Off by default, which leaves every trigger out of scope. When enabled, an audit-stamp trigger moves into its table's column defaults and into the procedures that write the table, and an INSTEAD OF INSERT trigger becomes a `<table>__STAGE` table plus a `<table>__LOAD` procedure that the writers call. Any other trigger stays unconverted and is reported. |

Notes:
- Name the triggers you found and say that enabling it changes the procedures that write those tables, so the user can decide.
- Once chosen, scai keeps the setting for every later conversion of the project, including per-object re-converts.
