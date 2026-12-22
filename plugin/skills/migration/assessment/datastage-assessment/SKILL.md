---
name: datastage-assessment
description: Analyze IBM DataStage sequence and parallel jobs replatformed to dbt projects in Snowflake with the `scai assessment etl` commands, from the Code Unit Registry, SnowConvert ETL.* outputs and source DSX files. Classifies each review entry, scores migration complexity, and produces JSON for the parent assessment multi-report.
parent_skill: assessment
license: Proprietary. See License-Skills for complete terms
---

# IBM DataStage Assessment

**Snowflake AIM for Data Warehouses** replatforms IBM DataStage jobs to dbt projects in Snowflake: parallel jobs become dbt models, and sequence jobs become the Snowflake orchestration that runs them. This skill analyzes those jobs from their source DSX exports and SnowConvert assessment CSV reports to generate migration analysis with job classification and complexity. Every step runs a `scai assessment etl` command with `--platform datastage`.

**Review entries.** Each sequence job is one entry, reviewed with every parallel job it runs. A parallel job that no sequence runs is an entry of its own. A child sequence a sequence runs is reviewed as its own entry, not inside its parent.

---

## Sub-Agent Mode

When invoked from the parent `assessment` skill as a sub-agent, the parent provides a context block with the fields below. The `review_mode` field controls which steps run.

| Field | Required | Notes |
|---|---|---|
| `project_dir` | yes | absolute path to the SCAI project root |
| `output_dir` | except with `review-batch` | `<project_dir>/artifacts/assessment/etl`; the CLI writes the assessment JSON there, and `ai_datastage_summary.html` goes beside it |
| `review_mode` | yes | `generate-only`, `review-batch`, `summary-only`, or `auto-review-all` |
| `parent_review_mode` | with `generate-only` from the parent | always `generate-only` during assessment. On-demand review may send `auto-review-all` later. |
| `batch_size` | with `review-batch` | how many pending entries this agent reviews, at most 10 |
| `assessment_json` | with `review-batch` and `summary-only` | the absolute JSON path the generate child returned. Return it as `output_json`; the commands find the artifact themselves, so never pass it to them |

DataStage has one conversion target, dbt, so there is no target to record: `scai assessment etl generate` writes `summary.conversion_mode = dbt`. Snowflake credentials are not required.

**Branching by `review_mode`:**

- `generate-only` — run Steps 1–2. Return the JSON path `generate` printed and the `stats` counts; do not review jobs or write the AI summary.
- `review-batch` — run Step 3 for at most `batch_size` entries, each taken from `pending`. Do not generate and do not write the AI summary. Return `ok` when every entry you took is DONE, or when `pending` reports none left.
- `summary-only` — run Step 4 only, then `scai assessment etl stats --platform datastage`, and report its total, done and pending counts.
- `auto-review-all` — direct entry only; the parent assessment never sends it. Run all four steps. Stop only when `stats` reports no pending entries.

**On completion**, return **JSON only**:

```json
{
  "sub_skill": "datastage-assessment",
  "status": "ok",
  "output_json": "<abs path generate printed, or assessment_json>",
  "summary": "<one-line: total entries, classified count, pending count>",
  "error": null
}
```

On failure: `"status": "error"`, `"error": "<message>"`.

## On-demand AI analysis

Assessment never reviews jobs. When the user later asks AIM to run AI
analysis on DataStage (analyze jobs, analyze ETL, and the like):

1. **Ask first.** Do not start review in that reply. This is a question AIM
   must wait on, not a default to all.
2. If that message already names one or more jobs, confirm those names
   and skip the menu.
3. Otherwise ask this, with the pending count from
   `scai assessment etl stats --platform datastage` when you have it (about
   **60s per job**, because each entry is scanned and written back on its
   own):

   > N DataStage jobs have no AI analysis yet. Each takes about 60 seconds.
   >
   > Do you want AI analysis for:
   > 1. All of them
   > 2. Some of them
   > 3. One job

   Do not start review until they answer. If they pick some or one and have
   not named jobs, ask which names next.
4. Then stay in this turn. Run review batches of at most **10 entries**, one
   after another, never side by side, as subagent-dispatch.md § DataStage
   says. Then the summary child.
5. Do not start this from the assessment scope card.

## Important Notes

- **No help command**: the `scai assessment etl` commands are hidden (AI-agent only). `--help` returns "No help available". They are documented in this skill only.
- **Always pass `--platform datastage`** to `pending`, `scan-package`, `update`, `stats`, `summary` and `ai-summary`. `generate` needs no platform when DataStage is the project's one ETL platform: it reads it from the Code Unit Registry.
- **Auto-detection**: run every command from the project root. Each one finds the newest `artifacts/assessment/etl/datastage_assessment_analysis_<timestamp>.json` itself; do not pass a JSON path.
- **Single argument for scan-package**: pass only the entry's relative path, as `pending` printed it.

## Rules

1. **Use ONLY the `scai assessment etl` commands**
   - Generation and tracking go through `generate`, `pending`, `scan-package`, `update`, `stats`, `summary` and `ai-summary`
   - DO NOT create custom scripts to read or manipulate the JSON file
   - DO NOT use grep, jq, or other tools to parse the JSON directly

2. **One entry, one analysis**
   - Analyze each entry from its own `scan-package` output and source DSX files, whatever the volume; never batch or reuse
     analysis text across entries, because the report presents each entry's analysis on its own.

3. **One writer, one entry at a time**
   - Run the per-entry loop yourself, in this agent, one entry after another. Never split the entries across
     sub-agents, Task calls, background jobs or shell loops, and never run two `scai assessment etl` commands at once.
   - Each `update` loads the whole assessment JSON, changes one entry and writes it back under a lock. Progress is
     saved after every `update`, so a later run resumes from `pending`.
   - In `review-batch` mode the parent sends the batches one after another, never side by side.

4. **Follow ONLY Provided Analysis Methods**
   - Use ONLY the workflow defined in this skill

5. **Complete ALL Steps of the selected mode**
   - When the user selected AI analysis (`auto-review-all`), Step 4 (AI Summary) is MANDATORY before the assessment finishes
   - Every checkpoint of the selected mode must be completed

6. **Report Generation via Parent Skill ONLY**
   - The multi-report generator in the parent skill (`../SKILL.md`) is the ONLY approved method
   - The parent passes the JSON path `generate` printed as `--datastage-json`

7. **Stop when a command fails**
   - If a `scai assessment etl` command exits non-zero, show that error and stop. Two exits are not failures: `pending` exiting 1 means no entry is pending, and `update` refusing an analysis (`ASM0019`) means rewrite that analysis and run `update` again
   - Do not write `ai_datastage_summary.html` or any other HTML after a failed `generate` or `summary`

---

## Workflow

Copy this checklist and track your progress:

```
Analysis Progress:
- [ ] Step 1: Locate and Validate Input Files
- [ ] Step 2: Generate JSON Analysis
- [ ] Step 3: Analyze DataStage entries (sub workflow)
- [ ] Step 4: Draft AI summary (HTML AI summary)
```

## Step 1: Locate Input Files (auto-detected)

**Do NOT prompt the user for paths.** `scai assessment etl generate` resolves its inputs from `project_dir`:

| Input | Auto-resolution |
|-------|-----------------|
| DataStage units | The Code Unit Registry at `<project_dir>/registry/`: units with kind `etl` and platform DataStage |
| `ETL.Elements.csv`, `ETL.Issues.csv` | Newest pair in `<project_dir>/.scai/reports/SnowConvert/`, then `reports/SnowConvert/`, then `Reports/SnowConvert/` |
| DataStage source dir | `<project_dir>/source/_etl/` (DSX exports, `jobs/sequence/` and `jobs/parallel/`) |
| Converted output | `<project_dir>/snowflake/_etl/` (dbt models for parallel jobs, orchestration SQL for sequences) |
| Output dir | `<project_dir>/artifacts/assessment/etl/` (created by `generate`) |

**Validation (silent — only surface a problem if it fails):** when `generate` fails with `ASM0014`, the registry has no in-scope DataStage units: return to the parent and ask it to re-run register (`code add`) then `convert`.

---

## Step 2: Generate JSON Analysis

From the project root:

```bash
scai assessment etl generate --review-mode <parent_review_mode>
```

When the registry also lists SSIS packages or Informatica units, `generate` assesses that platform instead and warns; add `--platform datastage` to assess DataStage.

It prints the absolute path of the assessment JSON it wrote; that path is `output_json`. It writes two files with one timestamp to `<project_dir>/artifacts/assessment/etl/`:
- `datastage_assessment_analysis_<timestamp>.json` — the assessment data the report reads
- `datastage_dag_model_<timestamp>.json` — the sequence and parallel job graphs the report draws

`--review-mode` records what the user selected as `summary.review_mode`: `parent_review_mode` when the parent sent it, else your own `review_mode` when it is `generate-only` or `auto-review-all`. Never pass the generate phase's own `generate-only` when the parent sent `parent_review_mode=auto-review-all`: the report would then treat the run as generate-only (analyzer complexity, no pending count) instead of listing the entries still pending. Under `generate-only` the banner says "AI analysis pending" and shows each entry's complexity.

If it exits non-zero, stop and show its error. Do not write an HTML file.

## Step 3: Analyze DataStage Entries

This step is a sub workflow to analyze entries individually. After this, continue with step 4.

**Important:** To analyze entries, follow the detailed instructions in [references/writing_analysis.md](references/writing_analysis.md). This reference explains:
- What to read from the DSX files (job records, stage types, links, activities)
- How to classify entries (with concrete criteria for each category)
- Required analysis format and minimum lengths

### Sub-Workflow: Analyze Each Entry

For each pending entry (in `review-batch` mode, at most `batch_size` of them):

1. Get the next pending entry. It prints `Name: <name> | Kind: <sequence|parallel> | Relative Path: <JOB_PATH>`, or exits 1 when none is pending:

```bash
scai assessment etl pending --platform datastage
```

2. Scan it. The output names the entry's source DSX, its activities or stages, the parallel jobs it runs with their DSX files, its child sequences, its converted output and its issues:

```bash
scai assessment etl scan-package --platform datastage '<JOB_PATH>'
```

3. Analyze the entry:
   - Read the source DSX of the entry and of every parallel job the scan named
   - Examine the sequence's activities and their order, and each parallel job's stages and links
   - Identify custom code (BuildOp, routines, BASIC transformer code), exec commands, SQL overrides and external connections
   - Classify the entry based on the criteria in [references/writing_analysis.md](references/writing_analysis.md)

4. Write analysis following the **mandatory format** in [references/writing_analysis.md](references/writing_analysis.md).

   **Note:** Analysis is validated. If the format is wrong, `update` fails with `ASM0019` and guidance; nothing is saved.

5. Save it:

```bash
scai assessment etl update --platform datastage '<JOB_PATH>' \
  --ai-status DONE \
  --classification "Data Transformation" \
  --ai-analysis "<ANALYSIS_TEXT>"
```

`--classification` is one of: Ingestion, Data Transformation, Configuration & Control, Mixed: Ingestion + Transformation.

6. Repeat until no pending entries remain (or the batch is done), then check:

```bash
scai assessment etl stats --platform datastage
```

---

## Step 4: Draft AI Summary

**DO NOT SKIP THIS STEP.** The AI Summary is required before finishing the assessment.

**Required Actions:**

1. Run the summary command to get all signals:

```bash
scai assessment etl summary --platform datastage
```

2. Read the guide: [references/ai_summary_guide.md](references/ai_summary_guide.md)

3. Generate summary file: `<project_dir>/artifacts/assessment/etl/ai_datastage_summary.html`
   - Follow the structured HTML template in the guide
   - Include all 6 sections: Workload Overview, Classification Breakdown, Sources & Destinations, Complexity Drivers, Recommended Migration Approach, Key Risks
   - Use real data from the summary command output
   - Use inline styles (not CSS classes) since this is an embedded HTML snippet
   - **IMPORTANT: The file must be a fragment only** — do NOT include `<!DOCTYPE>`, `<html>`, `<head>`, `<body>`, or `<h1>` tags.

4. Register the summary in the JSON, with the absolute path:

```bash
scai assessment etl ai-summary --platform datastage "<project_dir>/artifacts/assessment/etl/ai_datastage_summary.html"
```

**Verification Checklist:**
- [ ] `<project_dir>/artifacts/assessment/etl/ai_datastage_summary.html` exists and is non-empty
- [ ] Summary includes all 6 sections from the guide template
- [ ] Summary uses specific numbers (not vague terms like "many")
- [ ] Summary registered with `ai-summary` command

**Completion:**
Do not report success until every verification item passes. If the HTML file is
missing or empty, finish Step 4 before returning to the parent. If registration
fails, report an error instead of `"ok"`.

Report to user:
- Total entries analyzed
- JSON file location: the path `generate` printed, under `<project_dir>/artifacts/assessment/etl/`
- Go to main workflow in parent skill
