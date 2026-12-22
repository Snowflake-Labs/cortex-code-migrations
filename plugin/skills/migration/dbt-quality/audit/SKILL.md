---
name: dbt-quality-audit
parent_skill: dbt-quality
description: "Runs a dbt-quality audit of one dbt project or a whole estate and reports its findings, gaps and HTML report. Use for: audit my dbt project, assess this estate, dbt anti-patterns, review the converted dbt output, why did this rule fire, quality report."
---

# Audit a dbt project or estate

An audit reports findings. In a migration project it also writes markers into models, so it is a
write and needs approval. It never repairs or rewrites column expressions.

## Workflow

### Step 1: Establish scope

Ask what to audit if it is unclear. To compare projects (fragmentation PRJ0001-0003, var conflicts
PRJ0012, copied macros MAC0015/0016, duplicated logic MAC0010/SQL0002), audit the common estate
root: a single-project root cannot see cross-project collisions.

### Step 2: Choose the run

- **Migration project** (a `.scai/config/project.yml` at or above the path):
  **⚠️ STOP:** `dbt_quality_audit` writes a marker above each warning, error and deploy-blocking
  finding, as SnowConvert writes EWIs. Tell the user and get approval to write. If the user wants no
  edits, use the CLI form below instead.
  After approval, call `dbt_quality_audit` with no arguments (or only `include_models`, below). To audit only one folder, or add
  inputs, use `scai dbt-quality audit <path inside the project>` (`--estate` for the whole registry;
  `--ddl`, `--project`, `--binding`, `--config` only add inputs).
- **Outside a migration project, or no edits approved:**
  **⚠️ STOP:** ask for an output folder (outside the user's repo unless they say otherwise), then run
  `scai dbt-quality audit <path> -o <folder>`. It edits no models.
- `--include-models` (`include_models: true` on `dbt_quality_audit`) puts model source in the HTML.
  **⚠️ STOP:** pass it only after the user agrees that sharing the report shares that source. The
  Source view shows each file as `annotate --write` would leave it, Information markers included,
  while `dbt_quality_audit` writes only warning, error and deploy-blocking markers.
  A stub `<model>.yml` that `annotate --write` would create or extend is shown as the write
  leaves it, marked planned.

A concurrent run fails with `another audit or repair of <root> is running`; wait, then retry. An
unchanged estate returns the cached result.

### Step 3: Report inputs

Tell the user every line of `inputs.gaps`: each is a project, table or binding the run could not
use, so a check did not run. Also say what `inputs.skipped` lists (`bin/`, `obj/`, backups,
`.dbtignore`, `exclude_paths`): skipped on purpose, not gaps.

A `missing_dbt_project` gap, an "unregistered project" gap, or a non-zero `inputs.registry_check`
means registry and folders disagree. Do not treat it as noise; follow
[registry-consolidation](../references/registry-consolidation.md).

### Step 4: Read findings by level

Follow [findings levels](../references/findings-levels.md): start from level 0, then one rule, then
one finding. Read each finding on three axes:

| Axis | Values | Meaning |
| --- | --- | --- |
| `kind` | `EWI`, `FDM`, `PRF` | Issue / possible functional difference / performance |
| `level` | `error`, `warning`, `information` | Confirm the evidence before acting |
| `severity` | `critical`, `high`, `medium`, `low` | Impact if the concern applies |

Before reporting a suggestion, spot-check two or three against the actual files. Compare
`per_model` or `delta` across runs only when scope and settings match.

### Step 5: Report

Group findings that share a fix, use real identifiers once confirmed (`unique_key='order_line_id'`),
order dependent fixes (hook writes INC0010 before consolidation), and state a concrete consequence,
not "violates best practice". Keep the summary proportional; do not inflate risk or the confidence of
a clean result.

When the user shares the HTML: it is a static, offline viewer that needs JavaScript (a sandboxed
preview may show only a notice); browser edits change a copy only, so never mark a finding resolved
from one. Review paths and evidence before sharing.

The reader decides findings in the report: *Will address* (`apply`), *Ignore once* or *Ignore
permanently* with a reason. *Save decisions* downloads `DbtQualityDecisions.<YYYYMMDD.HHMMSS>.json`;
the reader moves it into the migration project's `reports/` (or the `-o` folder). Nobody applies it
by hand: the next audit there loads the newest one and prints `Decisions loaded from <path>`, and
`findings` levels 1 and 2 show each finding's `decision`. `--decisions <file>` (MCP `decisions`)
loads another file; `--no-decisions` (MCP `no_decisions`) loads none. *Ignore permanently* items
become `managed_by: decisions` waivers in `.dbt-quality.yml`; `--allow-dirty` (MCP `allow_dirty`)
writes them when that file has uncommitted changes. Offer fixes for `apply`
findings first and skip `ignore_once` and `ignore_permanently` ones. Items whose finding is gone are
`resolved`, items of a replaced rule `orphaned`. A file that is not JSON or has no `decisions` array
stops the audit with exit code 2 (`--no-decisions` audits without it); a bad item is skipped with a
warning.

In a migration project, show the markers written:
`jq -r '.summary.changes[]' .scai/dbt-quality/DbtQualityFindings.json`.

To fix findings, load [repair/SKILL.md](../repair/SKILL.md).

## Stopping Points

- ✋ Before `dbt_quality_audit` (writes markers into models)
- ✋ Before choosing the `-o` folder or writing into the user's repo
- ✋ Before `--include-models`

## Output

Report paths, scope, `inputs.gaps`, `inputs.skipped`, totals quoted from `summary.findings_total`,
the top rules by impact over effort, and the spot-checked suggestions.
