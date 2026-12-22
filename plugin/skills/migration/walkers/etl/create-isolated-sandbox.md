# Set up the ETL sandbox

`createIsolatedSandbox` for one SSIS unit on `etl_flow: validate` in a project that sets
`etl_sandbox: true`, its first task after convert: the unit gets its own `AIMSBX_*` pair, as a procedure does. Run the step's `run`
as given (op `sandbox`). It clones the tables the unit reads and writes into the pair and
binds `AIM_DB` there. It does not deploy the package itself.

## The rest of the walk

- `seedEtlTests`, `arrangeEtlData` and `validateEtl` bind the pair, never the shared
  databases.
- Op `etl_validate` first pushes the package into the pair (op `sandbox_object`) whenever
  the pair does not hold its files as on disk, so the fixed code is what validation runs.
- `deploy` comes once, after `validateEtl` passes: it puts the package in the shared
  databases, and `walk finish` then drops the pair.

## If the call fails

Do what `fix` says. A `sandbox` failure is never this package's code: setup deploys no part
of it. Do not edit the converted files, and never `DROP` an `AIMSBX_*` catalog or write
`ready` by hand.
