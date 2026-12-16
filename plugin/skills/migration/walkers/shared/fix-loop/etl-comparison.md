# Fix an ETL comparison

`fixCode` for a `kind=etl` unit whose `validateEtl` failed with `comparison`
or `sql`. [etl.md](etl.md) still holds. This card decides where the difference
belongs: the test YAML, the converted code, or neither. Never call
`transition_status`: once `walk(action="done")` records the fix, the machine
arranges the inputs again and re-validates.

`<migrate-objects>` below is [../../../migrate-objects](../../../migrate-objects).

## 1. Read the run before the diff

- The per-table differences: the `detail` file of the failed `walk_run etl_validate` reply.
- The test YAML: `<files.artifacts.path>/etl-test/*.yml`.
- An `external_command` source (a launcher): `<files.artifacts.path>/etl-test/runs/<run-id>/<unit>/status.json`
  and the platform log beside it (`hop.log` for Hop). Its `runtime` object records the time zone the source ran in.
- `snowflake/_etl/<unit>/sink_writes.json` (each sink's write mode and keys) and `clock_columns.json` (its clock columns).
- An AI-First unit (`files.source.path` under `source/_etl_aifirst/`): the `runtime` block of
  `<migrate-objects>/actions/etl-aifirst/platforms/platform_<id>.json` (`<id>` as in
  `convert/etl-aifirst/MIGRATE.md` Step 2): time zones, `stateful_transforms`,
  `wall_clock_transforms`, `wall_clock_functions`, `nondeterministic_transforms`.

## 2. Classify: the first row that matches

| Difference | Do | `status` |
|---|---|---|
| `comparison`: a compared table is missing on either side (`not found or has no columns`, `does not exist`) | Not the code: etl.md "Not the code" | `not-applicable` |
| The source launcher failed: `status.json` `status` is `FAILED`, `timed_out` or `canceled`, or the platform log shows an error | Escalate with the launcher message and the first log error. No edit. | `not-applicable` |
| Only timestamp or date columns differ, each by the same whole-hour offset, and it matches the source run's `runtime.utc_offset` (or the source ran in another zone than the target session) | Escalate for a person: name `runtime.time_zone`, `runtime.time_zone_source` and the platform table's `runtime.time_zone.fix_for_user`. Never exclude the column, shift the model's values, or change the launcher's zone. | `needs-user` |
| Only rows a stateful sink held from an earlier run (its transform is in `runtime.stateful_transforms`, or `sink_writes.json` gives it a keyed or versioned mode) | Not the code: escalate naming the sink and the rows it carried over. Do not edit the model or its macros. | `not-applicable` |
| `UPSTREAM_EMPTY`, `DATA_DRIFT`, or an unresolved write-set | Seed ordering, isolation or write-set metadata: etl.md "Not the code". Never rewrite generated SQL or dbt for it. | `not-applicable` |
| A wall-clock or nondeterministic column: in `clock_columns.json`, written by a transform in `runtime.wall_clock_transforms` or `runtime.nondeterministic_transforms`, computed from one of its `runtime.wall_clock_functions` alone, or a load-time default the YAML header names | YAML: exclude it on that table entry with `source_columns: {mode: exclude, list: [...]}` (and `target_columns` when the target name differs). The ETL YAML has no `excluded_columns` key. Only listed columns may be excluded: a difference on any other column is a finding, never a column to drop. | `ready-for-validation` |
| YAML shape, `index_columns`, an empty or vacuous comparison | YAML only. | `ready-for-validation` |
| An SSIS path still reads `@<STAGE_PLACEHOLDER>`, or a stage under `@public.landing_stage/ssis/filesystem/` is wrong or empty | A placeholder left means deploy refused the unit: escalate naming why. A missing file in the stage is an arrange gap: etl.md "Not the code". Never write or guess a stage path. | `return-to-convert` / `not-applicable` |
| A dbt or SQL error in the Snowflake run (`sql`), or the comparison proves a converted-code defect | Code: §3 for an AI-First unit, then edit the responsible dbt model or `snowflakeSQL` target. | `ready-for-validation` |
| No exact failure, conflicting evidence, or several faithful readings | Escalate with one concrete question. No edit. | `needs-user` |

Name the root cause before any edit. When the evidence cannot tell bad seed
data, a wrong comparison contract and converted-code behavior apart, escalate
with the differences. An EWI marker alone is not permission to guess source
semantics. Never use constants, `NULL`, `WHERE FALSE`, deleted predicates or a
weaker comparison to make a table match.

## 3. AI-First: the layer a code fix belongs to

For every model edit of an AI-First unit, whatever failed. Read the model's
`extensions.aiFirst.models.<model>` (`tier`, `sourceElement`, `sourceLines`) and
`reports/AiFirstRemediation/<unit>/remediation-brief.json` (each item's `lane`,
`models`, `source_fragment`). Read the failing element's lines, not the whole
source document; it is read-only.

| Tier | Do | Record `layer` |
|---|---|---|
| 1, engine-translated | A brief item for the model or its element with lane `conversion_emitter` or `conversion_ir`: escalate, naming the element id, the brief item id and the evidence; no edit. Otherwise a minimal edit. | `engine-defect` |
| 2, `SSC-AI-ASSISTED` | Edit the model; `fold_into_conversion` names the correction for the payload (`<document>.ai.json`). | `payload-hand-edit` |
| 3, `SSC-AI-AUTHORED` | Edit the model. Keep the header and add `-- Repaired       : fixCode attempt <n>: <one line>`. | `model-authored` |

The tier-1 escalation records `status` and `action` `return-to-convert`. A tier-2 or tier-3 edit is
re-checked before deploy:

```bash
python3 <migrate-objects>/actions/etl-aifirst/scripts/gate_b.py recheck \
  "<files.source.path>" "<files.converted.path>" \
  --bundle "reports/AiFirstGates/<unit>/gateB-recheck-<n>" \
  --models "<model>[,<model>...]" --platform "<platform>"
```

It passes only when every obligation on the named models is discharged
(`recheck.json` in the bundle). A failing recheck: the edit does not do what
the source element says. Escalate with `recheck.json`; the record's `status` is `failed`.

## 4. Push

- YAML only: do not deploy. `walk(action="done")`; the machine arranges the
  inputs again and re-validates. Your YAML edits survive only if the re-run
  `etl-seed` step seeds with `scai test seed --where "id = '{ETL_ID}'" --append`.
  Without `--append` the seeder rewrites the file and the same comparison fails
  again. The YAML now exists, so `--append` is the right command there.
- Code: an edited dbt project passes `dbt parse` and `dbt compile`
  (`--project-dir <target.path>`, its existing profile; never write a
  credential). Then etl.md "Push".
