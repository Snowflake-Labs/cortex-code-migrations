# Deploy (ETL)

Runs after convert (or `auditDbtQuality`), before `seedEtlTests`. Run the
step's `run` as given (op `deploy`): `scai code deploy` creates the unit's
helpers, dbt project(s) and orchestration task graph on Snowflake. The graph is
created suspended; never `EXECUTE TASK` here.

## If deploy fails

| Reply | Do |
|---|---|
| `error`, or an `errors` entry in the `detail` file, has `DEP0041` | Not a code failure: the package waits for a task of another ETL package that is not deployed, and scai already recorded it (`linked_predecessor`). Do not walk done or edit code: `walk next` and relay the stop it names. |
| Any other failed part | Do what `fix` says: `walk done failed=sql`, and the fix loop takes it. |

Never deploy by hand: no `snow dbt deploy`, no `CREATE TASK` or
`EXECUTE DBT PROJECT` through `sql_execute`, and no edits to `dbt_project.yml`,
`profiles.yml` or the task SQL under `snowflake/**` here.
