# Assessment Sub-Agent Dispatch

Read this file in full after `assessment_inputs` is complete. Substitute every
placeholder and use absolute paths, except `staged_pbits` (see §6.8).

Assessment is two phases. The parent already called `configure(project_dir=...)`.
Deterministic `scai assessment` commands run from `project_dir` as parallel
shells — no Task, no per-analysis `configure`. Sub-agents are only for work
that needs an LLM. After each Task dispatch, call
`hub(mode="wait", confirm=true, cursor=<last>)`. Do not call
`agent_output(wait=true)`, and do not end the turn. Ending the turn exits a
headless session and kills every child. Before waiting, tell the user what is
running, where to watch it and how completion is signalled. Write one line each
time a wait returns: the analyses that finished, or what is still running (see
SKILL.md Step 5).

When `data_lineage.dispatch` is true and `staged_pbits` is non-empty, Power BI
enrichment is a Task first; then the CLI fan-out; then conversion issues (a
Task) beside the size-based `scai assessment waves`; then business use cases
last. When `staged_pbits` is empty, skip that Task:
the parent runs `scai assessment data-lineage` in the CLI fan-out. Business
use cases are one agent the parent dispatches (§ Business use cases, after the
fan-out).

## Contents

- Common contract
- Parent CLI fan-out
- LLM runners
- Business use cases runner, after the fan-out

## Common contract

- Never run an excluded analysis, a `review_mode: skip` analysis, or conversion issues when `conversion_issues.run` is false.
- CLI analyses do not call `configure`. LLM children call
  `configure(project_dir=...)`; MCP state is not inherited. A child that
  cannot load the tool, or whose call fails, stops and returns `error`
  saying so; it never continues without it.
- A Task child of the default sub-agent type reaches this plugin's MCP tools
  (`configure`, `query_registry` and the rest) once it has called `configure`,
  so no other type is needed. Never run an analysis in the parent because you
  doubt that: dispatch it.
- Tell every child it is non-interactive and must not ask questions.
- Each analysis writes only its own artifacts; never registry/source/other-child
  output.
- Every analysis row is JSON only:

```json
{
  "sub_skill": "<name>",
  "status": "ok | skipped | error",
  "output_json": "<absolute path> | null",
  "summary": "<one-line counts or skip reason>",
  "error": "<message> | null"
}
```

Data Lineage adds `manifest`; business use cases add `workload`, `use_cases`,
`candidates` and `health`.
After a Task dispatch, call
`hub(mode="wait", confirm=true, cursor=<last>)`. Do not end the parent turn.
The parent reports each analysis as it finishes (see SKILL.md Step 5).

## Parent CLI fan-out

From `project_dir`, start every in-scope command in **one** tool-use message
as parallel shells, then wait until they have all exited. Do not wrap them in
Task. Synthesize each row of the common JSON contract from the exit code and
the newest matching artifact. Exit 0 and a non-empty artifact is `ok`.
`ASM0031`, `ASM0024`, and `ASM0034` are `skipped`, not `error`. Any other
non-zero exit is `error` with the command's message.

### Object exclusion

```bash
scai assessment object-exclusion
```

Newest `artifacts/assessment/object_exclusion_analysis_*.json`; summary from
its temp/staging/deprecated/testing/duplicate counts.

### Effort estimates

```bash
scai assessment effort-estimate
```

Newest `artifacts/assessment/effort-estimates-*.json`; DDL/hour totals.
`ASM0031` is skipped, not error.

### Anti-patterns

Run only for SQL Server, Redshift, Oracle, Teradata, and Vertica.

```bash
scai assessment anti-patterns
```

Newest `artifacts/assessment/anti-patterns-*.json`; bucket/flag/unit counts.
`ASM0024` is skipped, not error.

### Dynamic SQL

Always run on a full assessment. Do not skip it because `assessment_options`
omitted Dynamic SQL.

With `output_dir=<project_dir>/assessment/json`:

```bash
scai assessment sql-dynamic generate --project-dir <project_dir> --output <output_dir>/sql_dynamic_analysis.json
```

`review_mode` is generate-only. Do not start AI review from assessment. If
the user asked for AI review in this session, dispatch the
`analyzing-sql-dynamic-patterns` child after this command: Copy prompts map
to auto-review-all or review-batch as that skill says. That child calls
`configure(project_dir)` only if this session has not already configured
that project.

### One ETL generate per project

A project has one ETL platform, and `scai assessment etl generate` writes only
that platform's artifact. Run `scai assessment etl generate` exactly once per
assessment: the SSIS command when SSIS is in scope, the Informatica command
when Informatica PowerCenter is, the DataStage command when IBM DataStage is.
Never two, and never a second generate for the same project.

**SSIS generate**, always `--review-mode <parent_review_mode>` where
`parent_review_mode` is `generate-only`. Resolve `etl_assessment_skill_dir`
first: the absolute directory of `etl-assessment/SKILL.md` under this plugin.

```bash
scai assessment etl generate --review-mode <parent_review_mode>
```

Locate newest `ETL.Elements.*.csv` and `ETL.Issues.*.csv`; auto-detect
replatform sources when the snapshot path is empty. Then render DAG HTML from
the newest `dag_model_*.json` with:

```bash
uv run --project "<etl_assessment_skill_dir>" python "<etl_assessment_skill_dir>/scripts/dag_renderer/render_dags.py" "$dag_model"
```

Never pass `project_dir` as `--project`. The etl-assessment row's
`output_json` is the newest `etl_assessment_analysis_*.json`.

**Informatica generate**, always `--review-mode <parent_review_mode>` where
`parent_review_mode` is `generate-only`. Read
`etl_informatica_target` from `<project_dir>/.scai/config/plugin.yml` first.
If it is missing or differs from `informatica_target`, do not run generate;
the Informatica row is `error: "Informatica target not recorded"` (see
input-collection.md § 5.3b). If generate exits non-zero, that row is `error`
with its message and write no HTML.

```bash
scai assessment etl generate --review-mode <parent_review_mode>
scai assessment etl stats --platform informatica
```

Keep the JSON path generate printed: it is `assessment_json` for later
review/summary Tasks and `--informatica-json` for the report. Under
`generate-only` this parent generate is the only Informatica step.

**DataStage generate**, always `--review-mode <parent_review_mode>` where
`parent_review_mode` is `generate-only`. DataStage converts to dbt only, so
there is no target to record. If generate exits non-zero, the DataStage row is
`error` with its message and write no HTML.

```bash
scai assessment etl generate --review-mode <parent_review_mode>
scai assessment etl stats --platform datastage
```

Keep the JSON path generate printed: it is `assessment_json` for later
review/summary Tasks and `--datastage-json` for the report. Under
`generate-only` this parent generate is the only DataStage step.

### Discovery

Run only for SQL Server, Teradata, or Redshift when mode is `have_extract`
and paths are non-empty. For `skip`, synthesize `skipped by user`. For `later`,
synthesize `capture SQL provided; re-run assessment with the .xel files` on
SQL Server, `probe and export SQL provided; re-run assessment with the
metrics file` on Teradata, or `extract SQL provided; re-run assessment with
the Redshift metrics file` on Redshift.

```bash
scai assessment workload-insights --input <abs path> [--input <abs path> ...]
```

Exactly one `--input` per path. Newest
`artifacts/assessment/workload-insights-*.json`. `ASM0034` is skipped. Exit 0
plus a written artifact is `ok` even when stdout reports a large/long parse or
skipped-row warnings from a Teradata or Redshift extract. Never copy input
files into the project.

### Data Lineage without Power BI templates

When `data_lineage.dispatch` is true and `staged_pbits` is empty:

```bash
scai assessment data-lineage
```

Verify the stable non-empty `artifacts/assessment/data-lineage.json`.
`manifest` is null.

## LLM runners

### Conversion issues

```text
Read and follow plugin/skills/migration/assessment/conversion-issues/SKILL.md.
You are a non-interactive sub-agent. Do not ask questions.
Context: project_dir.
Call configure(project_dir). The first command only collects issues and leaves
problem_description empty. That is not done.
Run scai assessment conversion-issues. Research the summary-panel pairs in
batches of at most 20. Save each batch to
artifacts/assessment/conversion-issues/updates.json (keep an existing file,
append, do not rewrite earlier entries) and rerun after each batch:
scai assessment conversion-issues --updates artifacts/assessment/conversion-issues/updates.json
Read conversion-issues.json again after each run. Return ok only when every summary row has
problem_description non-empty, or when there are zero pairs. Do not return ok after
the first command. ASM0045 is error, not skipped. Do not upload the ZIP.
```

**Beside size-based waves.** Once the CLI fan-out has exited, dispatch this Task
and run `scai assessment waves` from `project_dir`, with no options, in the same
tool-use message. Start the Task first, run the shell, then call
`hub(mode="wait", confirm=true, cursor=<last>)` until the Task returns.
Conversion issues reads `Issues`, `Parts` and file paths and writes only
`artifacts/assessment/conversion-issues*`. `waves` writes only `planning.wave`
and `planning.waveRank`. The registry takes concurrent readers and writers, so
the two do not wait on each other.

- `waves` writes `planning.wave` and `planning.waveRank` on every deployable
  object, in category packs of about 100–200 objects. When it fails, add its
  error to the Business use cases row and continue. It does not stop the Task.
- When conversion issues fails, its row is `error`. It does not stop `waves`.
- When `assessment_conversion_issues` is not `yes`, run `waves` alone.
- Business use cases start only after both have returned.

### SSIS

SSIS AI review is on demand, after the parent CLI generate, in up to two Task
dispatches, so that no agent holds more packages than it can read in full:

1. **Generate**, run by the parent in the CLI fan-out (§ Parent CLI fan-out),
   always `--review-mode <parent_review_mode>` with
   `parent_review_mode=generate-only`. This is the only SSIS step during
   assessment.
2. **Review batches**, only when the user later asks AIM to analyze packages
   and has answered all, some, or one (and which names, for some or one).
   Do not start review until they answer. Tell them it takes about **60s per
   package**. As soon as generate has returned `ok`, run
   `scai assessment etl summary` from the project root and take every package
   listed `PENDING` under "AI Analysis per Package" that the user asked for.
   Split those paths, in listed order, into
   batches of at most **10 packages**, and send one review child per batch,
   one at a time: send the next batch only after the
   previous review child has returned. With no PENDING packages, go straight
   to the summary.
3. **Summary**, alone, once every review child has returned.

The fan-out is not complete until the last SSIS dispatch has returned.
Never run two review children at once: each `etl update` rewrites the whole
assessment JSON, and parallel reviewers each hold their own context, which
exhausts a laptop's memory on a large estate. Each child saves its packages
with `etl update`, so never merge their outputs yourself.

Generate:

(parent CLI, not a Task). Resolve `etl_assessment_skill_dir` first:
the absolute directory of `etl-assessment/SKILL.md` under this plugin.
`parent_review_mode=generate-only`.

```bash
scai assessment etl generate --review-mode <parent_review_mode>
uv run --project "<etl_assessment_skill_dir>" python "<etl_assessment_skill_dir>/scripts/dag_renderer/render_dags.py" "$dag_model"
```

Never pass `project_dir` as `--project`.

Review batch (one per batch of at most 10 package paths):

```text
Read and follow plugin/skills/migration/assessment/etl-assessment/SKILL.md.
You are a non-interactive sub-agent. Do not ask questions.
Context: project_dir, ssis_target=dbt|scripting, review_mode=review-batch,
package_paths=[<relative package path>, ...],
etl_assessment_skill_dir=<absolute directory containing etl-assessment/SKILL.md>.
Call configure(project_dir, etl_ssis_target=<ssis_target>). For each path in
package_paths, in order: run scai assessment etl scan-package '<path>', read
its whole output, write that package's analysis from it, and run
scai assessment etl update for that path only. Never run pending, never touch
a package outside package_paths, never reuse text from another package, and
never shorten, grep or skip scan output. If update refuses an analysis,
rescan that package and rewrite it. If you cannot finish every path, return
error naming the paths still PENDING. Return the common JSON contract for
etl-assessment with the newest etl_assessment_analysis_*.json and
done/pending counts for package_paths.
```

Summary:

```text
Read and follow plugin/skills/migration/assessment/etl-assessment/SKILL.md.
You are a non-interactive sub-agent. Do not ask questions.
Context: project_dir, output_dir=<project_dir>/artifacts/assessment/etl,
ssis_target=dbt|scripting, review_mode=summary-only,
etl_assessment_skill_dir=<absolute directory containing etl-assessment/SKILL.md>.
Call configure(project_dir, etl_ssis_target=<ssis_target>). Run Step 4 of the
child skill: scai assessment etl summary, write
<output_dir>/ai_ssis_summary.html, and register it with
scai assessment etl ai-summary. Then run scai assessment etl stats. Return
the common JSON contract for etl-assessment with the newest
etl_assessment_analysis_*.json and total/done/pending counts from stats.
```

### Informatica

Informatica AI review runs in two Task dispatches after the parent CLI
generate, like SSIS, so that no agent holds more workflows than it can read
in full:

1. **Generate**, run by the parent in the CLI fan-out, always
   `--review-mode <parent_review_mode>` with
   `parent_review_mode=generate-only`. Keep the JSON path it prints: it is
   `assessment_json` for later on-demand dispatches and `--informatica-json`
   for the report. This is the only Informatica step during assessment.
2. **Review batches**, only when the user later asks AIM to analyze workflows
   and has answered all, some, or one (and which names, for some or one). Do
   not start review until they answer. Tell them it takes about **60s per
   workflow**. As soon as generate has returned `ok`, run
   `scai assessment etl stats --platform informatica` from the project root.
   While it reports pending workflows the user asked for, send one review child
   with `batch_size=10`, and send the next only after it has returned. Run
   `stats` again after each one. Stop when no requested workflow is pending,
   or when a batch returned `error` or left the pending count unchanged.
3. **Summary**, alone, once the last review child has returned, only for
   on-demand analysis. Under assessment `generate-only` the parent generate is
   the only Informatica step.

The fan-out is not complete until the last Informatica dispatch has returned.
Never run two review children at once: each `etl update` rewrites the whole
assessment JSON under its lock. Each child saves its workflows with
`etl update`, so never merge their outputs yourself.

Generate:

(parent CLI, not a Task).
`parent_review_mode=generate-only`.
From the project root run `scai assessment etl generate --review-mode <parent_review_mode>`.
If it exits non-zero, return error with its message and write no HTML.
Then run `scai assessment etl stats --platform informatica`. Return the common
JSON contract for informatica-assessment with output_json set to the path
generate printed.

Review batch (one at a time, each up to 10 workflows):

```text
Read and follow plugin/skills/migration/assessment/informatica-assessment/SKILL.md.
You are a non-interactive sub-agent. Do not ask questions.
Context: project_dir, informatica_target=dbt|scripting,
review_mode=review-batch, batch_size=10,
assessment_json=<path the generate child returned>.
Call configure(project_dir, etl_informatica_target=<informatica_target>).
Then read etl_informatica_target from <project_dir>/.scai/config/plugin.yml.
If it is missing or differs from informatica_target, return error naming both
values and run nothing else.
Up to batch_size times: run scai assessment etl pending --platform informatica
(exit 1 means none is pending: stop), run
scai assessment etl scan-package --platform informatica '<path>', read the
source XML it names in full, write that workflow's analysis, and run
scai assessment etl update --platform informatica for that path only. Never
reuse text from another workflow and never skip scan output. If update
refuses an analysis, rewrite it and run update again. If you cannot finish a
workflow you took, return error naming it. Return the common JSON contract
for informatica-assessment with output_json=assessment_json and the
done/pending counts from scai assessment etl stats --platform informatica.
```

Summary:

```text
Read and follow plugin/skills/migration/assessment/informatica-assessment/SKILL.md.
You are a non-interactive sub-agent. Do not ask questions.
Context: project_dir, output_dir=<project_dir>/artifacts/assessment/etl,
informatica_target=dbt|scripting, review_mode=summary-only,
assessment_json=<path the generate child returned>.
Call configure(project_dir, etl_informatica_target=<informatica_target>).
Then read etl_informatica_target from <project_dir>/.scai/config/plugin.yml.
If it is missing or differs from informatica_target, return error naming both
values and run nothing else.
Run
Step 4 of the child skill: scai assessment etl summary --platform informatica,
read the AI summary guide, write <output_dir>/ai_informatica_summary.html, and
register its absolute path with
scai assessment etl ai-summary --platform informatica. These actions are
required. If summary exits non-zero, return error and
write no HTML. If ai-summary exits non-zero, return error. Then run scai assessment etl stats --platform informatica. Return error
rather than ok when the summary HTML is missing or empty. Return the common
JSON contract for informatica-assessment with output_json=assessment_json and
total/done/pending counts from stats.
```

### DataStage

DataStage AI review follows the Informatica flow: the parent generate during
assessment, then review batches and a summary only on demand. Each review
entry is a sequence job with the parallel jobs it runs, or a parallel job no
sequence runs.

1. **Generate**, run by the parent in the CLI fan-out (§ One ETL generate per
   project). Keep the JSON path it prints: it is `assessment_json` for later
   on-demand dispatches and `--datastage-json` for the report. This is the
   only DataStage step during assessment.
2. **Review batches**, only when the user later asks AIM to analyze jobs and
   has answered all, some, or one (and which names, for some or one). Do not
   start review until they answer. Tell them it takes about **60s per job**.
   Run `scai assessment etl stats --platform datastage` from the project root.
   While it reports pending entries the user asked for, send one review child
   with `batch_size=10`, and send the next only after it has returned. Run
   `stats` again after each one. Stop when no requested entry is pending, or
   when a batch returned `error` or left the pending count unchanged.
3. **Summary**, alone, once the last review child has returned, only for
   on-demand analysis.

Never run two review children at once: each `etl update` rewrites the whole
assessment JSON under its lock.

Review batch (one at a time, each up to 10 entries):

```text
Read and follow plugin/skills/migration/assessment/datastage-assessment/SKILL.md.
You are a non-interactive sub-agent. Do not ask questions.
Context: project_dir, review_mode=review-batch, batch_size=10,
assessment_json=<path the generate child returned>.
Up to batch_size times: run scai assessment etl pending --platform datastage
(exit 1 means none is pending: stop), run
scai assessment etl scan-package --platform datastage '<path>', read the
source DSX files it names in full, write that entry's analysis, and run
scai assessment etl update --platform datastage for that path only. Never
reuse text from another entry and never skip scan output. If update
refuses an analysis, rewrite it and run update again. If you cannot finish an
entry you took, return error naming it. Return the common JSON contract
for datastage-assessment with output_json=assessment_json and the
done/pending counts from scai assessment etl stats --platform datastage.
```

Summary:

```text
Read and follow plugin/skills/migration/assessment/datastage-assessment/SKILL.md.
You are a non-interactive sub-agent. Do not ask questions.
Context: project_dir, output_dir=<project_dir>/artifacts/assessment/etl,
review_mode=summary-only, assessment_json=<path the generate child returned>.
Run Step 4 of the child skill: scai assessment etl summary --platform datastage,
read the AI summary guide, write <output_dir>/ai_datastage_summary.html, and
register its absolute path with
scai assessment etl ai-summary --platform datastage. These actions are
required. If summary exits non-zero, return error and
write no HTML. If ai-summary exits non-zero, return error. Then run scai assessment etl stats --platform datastage. Return error
rather than ok when the summary HTML is missing or empty. Return the common
JSON contract for datastage-assessment with output_json=assessment_json and
total/done/pending counts from stats.
```

### Discovery

See Parent CLI fan-out § Discovery. Do not dispatch a Task for it.

### 6.7 data-lineage-runner prompt

Dispatch this Task only when `data_lineage.dispatch` is true **and**
`staged_pbits` is non-empty. With no templates the parent already ran
`scai assessment data-lineage` in the CLI fan-out. **Resolve
`catalog_helper_path` and `assessment_skill_dir` before you dispatch.**
`catalog_helper_path` is `data-lineage/scripts/query_cur_catalog.py` under the
directory the parent `SKILL.md` lives in, made absolute. `assessment_skill_dir`
is that same directory, also absolute — the `--project` root
`stage_powerbi_inputs.py` already uses. The child runs from `project_dir`, so a
relative helper path is invalid.

```text
Read and follow plugin/skills/migration/assessment/data-lineage/SKILL.md.
You are running in sub-agent mode — do NOT ask the user any questions.

Context:
- project_dir: <abs_path>
- staged_pbits: <project-relative .pbit paths>
- manifest_path: <project_dir>/artifacts/assessment/powerbi/manifest.json
- catalog_helper_path: <abs_path to data-lineage/scripts/query_cur_catalog.py>
- assessment_skill_dir: <abs_path to the directory this SKILL.md lives in>

staged_pbits are project-relative because that is the spelling the CLI and the
manifest match on. Resolve each against project_dir before opening it. Do not
rewrite them as absolute paths to satisfy §6.8 rule 2; they are identities, not
paths to open. Every path you pass to a shell command is absolute; every path
you write into the manifest is project-relative.

1. Call configure() with project_dir.
2. With no staged_pbits skip extraction/enrichment and go to step 7.
3. Otherwise run scai assessment powerbi extract from project_dir.
   ASM0039 means templates were found but none extracted into a usable model:
   skip Power BI enrichment, not Data Lineage, and continue to step 7.
   ASM0037 writes no artifact at all; ASM0038 and ASM0040 are errors.
4. Inspect every extracted report separately and infer direct database-object
   dependencies with evidence.
5. First qualify each identity with every schema and database justified by the
   evidence. Match references from project_dir; make one call per object type:
     uv run --project "<assessment_skill_dir>" \
       python "<catalog_helper_path>" --project-dir "<project_dir>" \
       --object-type <TYPE> --name "<object>" [--name "<object>" ...]
   --object-type is REQUIRED and applies to every --name in the call, so make
   one call per object type and pass every name of that type in it. Do NOT
   group by report. `--project` is `assessment_skill_dir`, never `project_dir`.
   Do NOT read the artifact's curCatalog yourself.
   Apply the FIRST rule that matches, in this order. The conditions overlap on
   purpose; the order settles it, so stop at the first hit:
   a. exactCount == 1: use that candidate id. Wins outright.
   b. exactCount > 1: omit and report.
   c. truncated → omit and report.
   d. reconcilableCount == 0: author a missingObject.
   e. reconcilableCount == 1 and "fullyComparable": true: that IS your object;
      use its id. Do NOT author a stub — enrich rejects it as a collision — and
      do not re-query hoping for an exact match.
   f. reconcilableCount > 1, or "fullyComparable": false: omit and report.
   Never guess. Include report, object, candidate ids, and evidence for every
   omission in the summary. Carry on with the remaining dependencies.
6. Author schema-v1 manifest_path, run
   scai assessment powerbi enrich --manifest <manifest_path>, and verify
   artifacts/assessment/powerbi/enrichment.json says succeeded.
7. Run scai assessment data-lineage and verify the stable non-empty
   artifacts/assessment/data-lineage.json.

Never write registry state, never invent a code unit id, author requiredBy, or
author a topological rank. CLI-owned writes from `scai assessment powerbi enrich`
are allowed.

Return JSON only:
{
  "sub_skill": "data-lineage",
  "status": "ok | skipped | error",
  "output_json": "<project_dir>/artifacts/assessment/data-lineage.json | null",
  "manifest": "<absolute authored manifest path> | null",
  "summary": "<graph counts, enrichment counts, and omitted references>",
  "error": "<message> | null"
}
```

No reporting layer is still `ok`. When extraction cannot produce a usable
model, omit enrichment but still build the graph. Unresolved references that
were safely omitted are successful output and must remain in the summary.

### Business use cases, after the fan-out

The last part of the assessment, after the CLI fan-out, and after conversion issues and the size-based
`scai assessment waves` have returned. It reads the exclusion findings and Power BI dependencies the
earlier steps wrote. One agent:

**Use case discovery**: one Task, below. It runs `scai assessment use-cases discover`, reviews the
candidates the way a migration engineer would, writes `review.json` and returns the use cases it named.
The parent runs no `waves` command for use cases: not `anchors`, `catalog`, `use-cases` or `plan`.

```text
Read and follow plugin/skills/migration/assessment/business-use-cases/SKILL.md
in assessment mode.
You are a non-interactive sub-agent. Do not ask questions.
Context:
- project_dir: <abs_path>
- assessment_skill_dir: <abs_path to the directory the assessment SKILL.md lives in>
- context (optional; absolute paths, read in place, never copied; send only the
  kinds the user was asked, taken from business_use_cases.context):
    scheduler: {mode: have_files | skip | later, paths: [...]}   # Informatica in scope
    agent_jobs: {mode: have_files | skip | later, paths: [...]}  # SSIS in scope
    usage: {mode: have_files | skip | later, paths: [...]}
Call configure(project_dir); if it cannot be called, return error and stop.
Run scai assessment use-cases discover from project_dir, read the workload and
health blocks, look through the candidates with scai assessment use-cases list,
read the source of what you review with scai assessment api (see
cur-api/SKILL.md), and write artifacts/assessment/use-cases/review.json. Run
scai assessment use-cases check and fix every problem it lists, at most three
rounds. Never edit candidates.json or the
registry. Never invent a code unit id. No command, password,
connection string or host name is copied from a context file. Return the
skill's JSON.
```

When the child returns `error`, fail the Business use cases row with its error. Build the row from the child's
return and the files, never from its text: `output_json` is `review.json`, `use_cases` and `candidates` are
copied from `review.json` and `candidates.json`. The report and the dashboard read the same two files; the
parent presents the use cases itself (SKILL.md Step 8) and does not claim a wave plan for them.

### 6.8 Common rules for every dispatch

1. **Enrichment before the CLI fan-out.** When `data_lineage.dispatch` is true
   and `staged_pbits` is non-empty, send the `data-lineage` Task alone first
   and wait. Then run the parent CLI fan-out. With no templates, run
   `scai assessment data-lineage` in that CLI fan-out.
2. **Absolute paths only** in every context block, **except `staged_pbits`**.
   Those stay project-relative because that is the identity `extract` /
   `enrich` and the manifest match on.
3. **LLM children call `configure()` themselves** — do not assume MCP state is
   inherited. CLI analyses do not call it.
4. **Each analysis writes only its own output JSON** and does not hand-edit
   the registry, source SQL, or other analyses' artifacts. CLI commands the
   skill tells it to run may write the registry (`scai assessment powerbi
   enrich`, `scai assessment object-exclusion` and `scai assessment waves`
   do). Those CLI-owned writes are allowed, and they are ordered:
   enrichment completes before object exclusion runs, and both complete
   before the parent runs `scai assessment waves`.
5. **JSON return only** — free-form text in the report is harder to consume
   reliably.
6. **Conversion issues beside size-based waves.** After the CLI fan-out, send
   the conversion-issues Task and `scai assessment waves` in one tool-use
   message. Neither reads what the other writes.
7. **Business use cases last.** After the CLI fan-out, every other LLM child
   and `scai assessment waves` have returned, dispatch the one
   business-use-cases Task. Nothing else runs beside it.

After a Task dispatch, call `hub(mode="wait", confirm=true, cursor=<last>)`.
Do not call `agent_output(wait=true)`, and do not end the turn.
