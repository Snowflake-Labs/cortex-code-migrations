# Incremental table testbed

Generate this table's CSV. You have one `objectId`.

If that `objectId`'s `source.objectType` is not `table`, follow
[SKILL.md § Named object with no table](SKILL.md#named-object-with-no-table)
first. It still runs these phases on that object, then on one real table until
the project deliverables exist. Do not stop because the object is not a table.

Never call `transition_status`, `setup_sandbox`, `deploy`, or a data tool.

## Paths

Let `<object-artifacts>` be this unit's exact `files.artifacts.path` from the
registry. These scoped files are the source of truth:

| Role | Path |
|---|---|
| Unsolved view | `<projectDir>/<object-artifacts>/testbed/unsolved-view.json` |
| Readiness view | `<projectDir>/<object-artifacts>/testbed/readiness-view.json` |
| Fragments | `<projectDir>/<object-artifacts>/testbed/fragments/<prompt_type>.json` |
| Critic request / verdict | `<projectDir>/<object-artifacts>/testbed/critic/critique-request.json`, `verdict.json` |
| Enrich report / view | `<projectDir>/<object-artifacts>/testbed/enrichment-report.json`, `enrichment-view.json` |

Never open `testbed/mine/unsolved-view.json`, `testbed/validate/readiness-view.json`,
`testbed/enrich/fragments/`, `testbed/enrich/critic/`, or glob/read raw
`artifacts/**/*.testbed.json`. Do not re-filter a scoped view: the CLI already
uses affected-table semantics and exact CodeUnitId matching.

Pass `objectId` only on every `testbed` call. Do not pass a name. The driver
turns that id into a `--where` CUR filter for `init` and `generate`.
`list-unsolved` / `validate` / `propose-enrichments` still take the object as a
positional.

## Lease

Each scoped phase holds this table for the call only, so other tables run at the
same time. The testbed's own locks queue inside the call. `table pipeline busy`
means another call holds this table or those locks stayed busy for the whole
call; retry the phase.

## Steps

1. Call `testbed(phase="mine", objectId=<id>)` to initialize
   the table and write a fresh `<object-artifacts>/testbed/unsolved-view.json`.
   The first table of a wave to mine initializes, lists and validates every
   converted table of that wave at once, then generates, in the background, the
   CSVs of the tables with nothing to enrich whose parents need nothing either.
   A later table's first mine reads the views already written and runs nothing.
   Each scoped enrich that ends ready does the same for the wave's tables whose
   enrichment, and whose parents' CSVs, are now done.
   A re-mine of this table removes its views and critic files but keeps
   `fragments/`; the reply lists them as `kept_fragments` and the next enrich
   re-checks them. Keep them unless enrich rejects them.
   If the message still says `table pipeline busy`, retry.
   If generate or validate says the table `has not been mined`, or validate
   fails `TBD0002` / `TBD0017` (class `input_config`), the table was never
   mined: run this step, then continue. Setup runs `testbed(phase="bootstrap")`
   once per project; do not stop on these codes.
2. Read the fresh scoped unsolved view. Do not reopen a constraint that is not listed.
   Call `testbed(phase="validate", objectId=<id>)` and read
   `<object-artifacts>/testbed/readiness-view.json`. Skip enrich only when
   `total` is 0 and the readiness view is ready — then go to step 4. A ready
   view with a non-zero `total` still needs enrich.
3. Read [ENRICH.md](ENRICH.md) and finish **Write fragments** against this
   table's files (the Paths table above) before any `testbed(phase="enrich")`
   call. Do not call enrich, compile, or generate until those files are on disk
   **IMPORTANT**. Never edit a related routine or another table.

   Then follow ENRICH.md **Propose**: pass `objectId` on
   every enrich call so stale completion views cannot short-circuit this table.
   A blocker that needs a human or a code change is terminal: return `escalate`
   with concrete choices. Do not call `release`. `table pipeline busy` on
   enrich/compile/generate after the driver's wait is also `busy` — another
   call held this table, or the testbed's locks stayed busy for the whole call.
4. After enrich returns ready — or enrich was skipped in step 2 — call scoped
   validate once more and require `ready: true`. Then call scoped compile:

   ```
   testbed(phase="compile", objectId=<id>)
   ```

5. Generate only this table, without supplying a new seed:

   ```
   testbed(phase="generate", objectId=<id>)
   ```

   Never set `ignore_readiness`. The first table establishes the default seed;
   later tables inherit the manifest seed and treat earlier CSVs as immutable
   FK parents.
6. Read `<object-artifacts>/testbed/generate-summary-view.json` and the manifest it names. Require
   this table to have a manifest CSV entry. A fresh run may write one CSV; a
   resumed run may write zero because the exact table CSV is already frozen.
   That zero is a success, and the view's `kept_tables` names the table whose
   existing CSV was kept unchanged; report it rather than treating zero as a
   failure. A CSV is kept only while this table's accepted enrichment is what
   it was generated from: after an accepted fragment changes it, the generate
   rewrites the CSV under the manifest seed and the view's `regenerated_tables`
   names it with `enrichment_changed`. A warning that another table's
   foreign-key values may no longer match names a child loaded from the old
   CSV; report it, and leave that table to its own walker, whose next generate
   rewrites it (`fk_parent_regenerated`). Deleting the CSV
   also makes the next generate rewrite it.
   A view with `"source": "wave"` is from the wave's first mine and counts only
   this table. More than one newly written table is an ownership violation:
   escalate rather than loading another walker's data.

A child is not offered until every parent has a
loaded CSV. Independent roots run their phases at the same time; generates of
tables in one cluster take turns inside scai.

## Files

- `.scai/testbed/state.bin` — opaque CLI state. Never read or edit it.
- `<CUR files.artifacts.path>/testbed/generate-summary-view.json` and the manifest
  it names — confirm **this** table's CSV entry only.
- `<CUR files.artifacts.path>/testbed/run.json` — this table's derived progress
  ledger (critic budgets, PENDING records). Other tables keep their own.
