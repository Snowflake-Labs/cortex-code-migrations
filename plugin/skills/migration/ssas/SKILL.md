---
name: ssas-orchestrator
description: >
  Converts an SSAS Multidimensional cube to a Snowflake physical view layer and
  semantic view(s). A deterministic converter writes the views, the semantic-view
  YAML and DDL, and a gaps report; the agent deploys and verifies the output on
  Snowflake and reports what is left for a person. Invoked automatically by main.json's
  `ssasOrchestrator` task for a unit registered with
  `source.customKind = ssas_multidimensional_cube`.
parent_skill: migration
license: Proprietary. See License-Skills for complete terms
---

# SSAS Cube Conversion Orchestrator

**This skill is invoked automatically** by `main.json`'s `ssasOrchestrator` task once the
cube is registered (see `register-code-units/add-code-units/ssas.md`). The user does not
trigger it manually.

The conversion is deterministic. The converter turns the cube into views and one semantic view
per fact, plus companion semantic views for YTD, prior-period and flattened cases, rendered as YAML and DDL from the same model. Anything it can't convert exactly goes to
the manifest's `gaps` for a person; it never guesses, and nothing in the output is for you to edit.

Never edit `deploy_all.sql`, `validation.sql` or `semantic_views/*.yaml`. A wrong view or semantic view is a converter defect:
escalate it (below).

dbt, ETL and external files are optional. Do not ask for them.

---

## Step 0: Orient

Call `configure(project_dir="<current directory>")` if not already configured, then
`transition_status(status='started', task='ssasOrchestrator', where="id = '<unit id>'")`.
Tell the user:

> **SSAS cube conversion**: I found an SSAS Multidimensional cube and will convert it to
> Snowflake views plus semantic views. Steps:
> 1. Locate the cube and the target.
> 2. Run the converter.
> 3. Read the manifest.
> 4. Deploy and verify on Snowflake.
> 5. Report.

Mark each step `— done`, `— next` or `— pending`, as the dbt skill does.

---

## Step 1: Locate Inputs

1. **Cube project.** Take `source_path` from the registered unit
   (`query_registry(where="source.customKind = 'ssas_multidimensional_cube'")`). It is a
   `.dwproj`, a directory, an `.xmla` or an `.asdatabase`.
2. **Converter.** This skill owns the converter package. Set `<SSAS_SKILL_DIR>` to the
   absolute directory containing this `SKILL.md` and run it with
   `uv run --project <SSAS_SKILL_DIR> python -m ssas_semantic_view_converter`.
3. **Source tables.** The database and schema holding the migrated tables the cube's data
   source view reads (`--source-database`, `--source-schema`). If SnowConvert renamed tables,
   pass a mapping file with `--mapping` (format in `references/converter.md`; how each SSAS
   behaviour maps to Snowflake in `references/semantics/README.md`).
4. **Target.** The database and schema for the generated views and semantic views
   (`--target-database`, `--target-schema`); default the database to the project's
   `snowflake_database`. Ask once for the schema and the semantic view base name (`--name`)
   if unset.

---

## Step 2: Run the Converter

```bash
uv run --project "<SSAS_SKILL_DIR>" python -m ssas_semantic_view_converter convert "<SOURCE_PATH>" \
  --out "<project_dir>/artifacts/ssas/<cube>" \
  --source-database "<SRC_DB>" --source-schema "<SRC_SCHEMA>" \
  --target-database "<TGT_DB>" --target-schema "<TGT_SCHEMA>" \
  --name "<SV_NAME>"
```

A non-zero exit code, or no `manifest.json` in the output folder: show stderr verbatim and
stop with `transition_status(status='advance', task='ssasOrchestrator', outcome='failed',
error='infra', where="id = '<unit id>'")` when `uv` or Python is missing, or escalate (below)
when the converter itself fails.

Every many-to-many dimension is bridged through its intermediate measure group; there is
nothing to configure. Report every entry in the manifest's `bridges`: each one is `ambiguous` or
`unsupported` (resolved bridges are not listed). Bridges give a dimension several join paths in a single view, so the
converter writes one semantic view per fact.

Companion outputs keep SSAS results the fact semantic views can't express on their own. All of
them are ordinary views plus semantic views, deployed by `deploy_all.sql`; nothing needs a stored
procedure or a client-side router:

- **Flattened views** (`flattened_views` in `manifest.json`): a semi-additive metric
  (LastNonEmpty) can't cross a bridge in Snowflake, so each bridged attribute gets its own
  semantic view with that metric. Route "balance by customer segment" there. Limit them with
  `--flatten-attribute "<Dimension>.<Attribute>"` (repeatable).
- **YTD families** (member and contribution views in `deploy_all.sql`): one semantic view per
  supported YTD member, answering at every source hierarchy level, including periods without facts.
- **Prior-period families** (member and contribution views in `deploy_all.sql`): one
  semantic view per prior-year or growth member, using ParallelPeriod's positional cousin rule. A
  period row shows when the current or the prior value exists; growth there is `-prior`.

Facts with no bridge row are excluded by the generated instructions (filter the bridged member
`IS NOT NULL`, listed in the manifest's `bridged_dimensions`). When captions are not unique, request
the identity key dimensions too, or members that share a caption are merged into one row. Each
semantic view carries only the dimensions its measure group uses in the cube. Two roles that share
a column name (`DATE.YEAR`, `OPEN_DATE.YEAR`) come back as `DATE_YEAR` and `OPEN_DATE_YEAR`.
Metrics and KPIs that combine facts in different semantic views stay open `cross_fact_metric` and
KPI gaps. Hierarchyless YTD resolves when its display-folder siblings agree on one hierarchy (R3); otherwise it is a gap that lists the candidates, bound with `--calculated-hierarchy MEMBER=DIMENSION/HIERARCHY`.
Prior-period and growth metrics have no value at a total (SSAS returns NA). `IIF(d = 0, NULL, n / d)`
becomes `n / NULLIF(d, 0)`: NULL for a zero or empty divisor, never 0.

If you convert more than one cube at once from parallel subagents, give each its own output folder;
the migration MCP keeps a single project directory per session.

`production_ready` also requires artifact-bound deployment, data-check, parity and security
evidence. A supplied `--snowflake-verified` flag alone is not sufficient.

---

## Step 3: Read the Manifest

Read `<out>/manifest.json`. It is the contract.

| Field | What to do |
|---|---|
| `status` | `blocked`: a structural error or an open `rerun` gap. Re-run Step 2 with the option the gap names; if it stays `blocked`, do not deploy and do not stamp the task: escalate (below). `needs_review`: the conversion is finished and a person owns the open gaps. This is not a stop: do Step 4, then report the gaps and stamp the task completed. `complete`: do Step 4, then stamp the task completed. |
| `cube`, `source`, `target` | The cube converted, where the views read the migrated tables, and where they are created. Name them in the report. |
| `semantic_views` | One entry per semantic view: `name`, `fqn` and its `yaml` file. Report every name; Step 4 queries each `fqn`. |
| `gaps`, `gap_counts` | Every gap with its message and owner, and the counts by status and owner: `rerun` (Step 2 again) or `human` (report them). |
| `errors`, `issue_counts` | The structural errors behind a `blocked` status, and issues by severity. `issue_counts.warning` is converted but worth a look: many-to-many bridges, window metrics, rates SSAS sums; `conversion_report.md` lists them by category. |
| `bridges` | Many-to-many bridges a person must review (`ambiguous` or `unsupported`). |
| `flattened_views`, `bridged_dimensions` | Where a semi-additive metric by a bridged attribute is answered, and the dimensions each view reaches through a bridge (filter them `IS NOT NULL`). |
| `snowflake_verified`, `production_ready`, `verification` | Written by `validate` after Step 4; both start false. |

---

## Step 4: Deploy and Verify on Snowflake

Use a **scratch schema** the user named, never a production schema, and run each file as a
multi-statement script. If your SQL client substitutes variables (`&name`), turn that off:
source data often holds literals such as `'E&O'`.

1. Run `deploy_all.sql`: the views, the family views, then every semantic view. Creating a
   semantic view validates its YAML, so the script must finish without an error.
2. Run `validation.sql` with the parallel runner (needs the `execution` extra):
   ```bash
   uv run --project "<SSAS_SKILL_DIR>" --extra execution python -m ssas_semantic_view_converter run-validation --out "<out>" --connection <name> --parallel 8
   ```
   It writes `<out>/validation_results.json` and exits 1 when any must-be-zero check is non-zero
   (`duplicate_keys`, `orphan_rows`, `case_collisions`, `null_members`, `violations`, `gaps`,
   metric-parity `diff`, ...) or a check errors. Report each `fail` and `error` with its
   description and query. `snow sql -f validation.sql` also works, sequentially and much slower
   on a large cube; see `references/converter.md` for tuning `--parallel`.
3. Query each semantic view in `manifest.json`'s `semantic_views` once (one metric by one
   dimension).

When all of these pass, record it:

```bash
uv run --project "<SSAS_SKILL_DIR>" python -m ssas_semantic_view_converter validate --out "<out>" --snowflake-verified
```

`validate` recomputes the status from the manifest's `gaps` and `errors` and stamps `snowflake_verified`. It accepts a
`complete` or `needs_review` conversion and refuses a `blocked` one (exit 1).
`production_ready` becomes true only when the status is `complete`, this step passed and the
artifact-bound evidence is present. With no Snowflake access, say so and leave
`snowflake_verified` false.

---

## Step 5: Report, Honestly

Tell the user:

> **SSAS cube conversion complete.**
>
> Semantic views: `<names>` in `artifacts/ssas/<cube>/semantic_views/`
> Status: `<status>`; production ready: `<yes/no>`
> Open gaps: `<count by who>`; items to review: `<warning count>`

State what was and was not checked:

- **Checked:** the YAML validates on Snowflake; keys are unique and relationships drop no
  rows; additive metrics equal the same aggregate over the views; each semantic view answers a query.
- **Not checked:** the numbers have **not** been compared with the cube itself (there are no
  MDX results). Say this in the report.
- **Known differences from SSAS:** the (All) total of a prior-year or growth metric is not
  available; a many-to-many slice can sum to more than the total; SSAS roles are not converted.

List every `human` gap still open or marked `unresolvable`, with its message.

---

## Completion

Stamp `completed` when the status is `complete` or `needs_review`, Step 4 has run or you have
said there is no Snowflake access, and Step 5 lists every open `human` gap.

```
transition_status(status='advance', task='ssasOrchestrator', outcome='completed',
                  where="id = '<unit id>'")
```

`needs_review` is that finished state when a person still owns something the converter cannot
close: an unconverted measure or calculated member, an MDX SCOPE assignment, a KPI, a named set,
a default member, writeback, or a cross-fact metric. This is not a stop. Name each one in the
report. An SSAS role is not one of these. It is listed in the conversion report as a loss, because
a semantic view cannot carry it, and it does not keep the status off `complete`.
`ssasOrchestrator` has no following task, so leaving it open would not hand those gaps to anyone.
This is the same shape as dbt repointing, which stamps completed and lists its `needs-user` items.

Do not stamp `completed` while the status is `blocked`.

A converter crash, a status that stays `blocked` after re-running Step 2, or a generated view that
Snowflake rejects is a converter defect, not something to patch here:

```
transition_status(status='escalate', task='ssasOrchestrator',
                  asks=["Fix the converter and re-run", "Accept the cube as partially converted"],
                  reason="<the error and the file it came from>", where="id = '<unit id>'")
```
