# Validate data (table)

Run the step's `run` as given (op `validate_data`). On SQL Server or Oracle it
is synchronous `scai data validate start --direct`: it generates the one-table
workflow if needed (matching keys, `sync=none`) and returns when validation
finishes. Add `workflow_path` only to reuse an edited YAML. Do not arm Monitor
or poll; revalidation needs the orchestrator — not for walkers.

On failure do what `fix` says. A repeatable row mismatch, schema drift, or an
invalid identifier / compile error in the generated validation SQL is
deterministic: when no converted-SQL edit can repair it, escalate with the exact
evidence and the required repair. "supports SQL Server and Oracle only" →
escalate with the message.

A finished run that compared no values (L1's schema and counts passed, L2 and L3
skipped: no key, LOB columns only, or a column scope) fails with
`error: uncompared`. Equal counts do not validate the table:
`walk(action="escalate")` with asks offering `unvalidated`, a person's call you
never make. Never `walk done` on it, and never override it.
