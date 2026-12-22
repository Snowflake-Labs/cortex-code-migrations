# Migrate data (table)

Run the step's `run` as given (op `migrate_data`). On SQL Server or Oracle it
is synchronous `scai data migrate start --direct`: it generates the one-table
workflow if needed (`extraction=regular`, `sync=full-replace` so a re-run
replaces the rows instead of appending them, native; an Iceberg target keeps
`sync=none`) and returns when the load finishes. Add `workflow_path` only to
reuse an edited YAML. Do not arm Monitor or poll.

On failure do what `fix` says. Never change Snowflake with `sql_execute`: a
CHECK-constraint refusal is fixed in the converted file, never by a live `ALTER`.
"supports SQL Server and Oracle only" → other dialects have no walker path:
escalate with the message.
