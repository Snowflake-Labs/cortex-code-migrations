# Seed ETL tests

`seedEtlTests` for one ETL unit on `etl_flow: validate`: write its test YAML (table pairs,
keys, exclusions) and check that the comparison can prove something. No person confirms the
settings here; the interactive etl-seed skill is not this card.

Run the step's `run` as given (op `seed`). Never shell `scai test seed`. The op seeds the YAML
under `<files.artifacts.path>/etl-test/`, then checks it. On a pass it records a note of the
pairs, keys, exclusions and row counts in place of the confirmation, records the task and
replies with the next step (`noted` is what it recorded).

Do not edit the YAML, by hand or by script: a wrong or missing setting is a seed gap to
escalate. Write no data on either side, and never call `migrate_data` or `query_source` DML:
arranging the tables is not this task. Ask for nothing an Informatica run needs (`pmcmd_path`,
service, domain); `validateEtl`'s `--check-env` pre-flight reports what is missing.

## If the seed fails

Do what `fix` says. A failure from the check carries `guard`:

| `guard` | Meaning |
|---|---|
| `EMPTY_COMPARISON` | No `comparison.tables` and no `comparison.sink: none`: validation would compare nothing. |
| `READ_TABLE_EMPTY` | A table the unit reads has no rows on the source or on Snowflake. |
| `SUSPICIOUS_KEY` | A key column is excluded as a clock column, or is null or repeated in a source sample: rows cannot be matched by it. |
| `SOURCE_SINK_NOT_EMPTY` | A sink the unit replaces holds rows on the customer's live source. Nothing here writes the source. |

None is a question to a person: each is an escalation, or a wait on the table named
(`READ_TABLE_EMPTY`), as `fix` says.
