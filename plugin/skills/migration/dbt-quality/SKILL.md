---
name: dbt-quality
description: "Audits dbt projects for static quality issues (SSC-EWI/FDM/PRF-DBT findings) and applies reviewed repairs. Use whenever the user wants to audit, lint, health-check or review a dbt project or estate, validate one model or schema file, explain a dbt-quality rule, mark findings in files, fix one or all findings, or check converted model columns against DDL. Triggers: audit my dbt project, dbt anti-patterns, review the converted dbt output, validate this model, lint this dbt file, SSC-EWI-DBT, fix dbt-quality findings, repair converted dbt, fix all findings, set up editor tasks."
---

# dbt quality

A static analyzer for dbt: it parses Jinja and SQL locally, returns findings, writes an HTML report,
can write `SSC-EWI-DBT*` markers into files, and repairs mechanical findings. It never runs models or
connects to a warehouse.

## Routing

**First action:** read the sub-skill file that matches the request, before any other tool call, and
follow it from its first step. This router has no workflow of its own; the tables below are
reference for the sub-skills.

| User intent | Load |
| --- | --- |
| "Audit my project", "assess this estate", HTML report, "why did this fire?" | [audit/SKILL.md](audit/SKILL.md) |
| "Fix these findings", "repair converted dbt", fix column types, consolidate migrated projects (marker loop) | [repair/SKILL.md](repair/SKILL.md) |
| "Fix all findings", "repair everything" with dbt subagents | [repair-all/SKILL.md](repair-all/SKILL.md) |
| "Check this one model", lint, CI gate, Problems panel, editor tasks | [validate/SKILL.md](validate/SKILL.md) |
| False positive, waiver, "expected finding is missing" | [references/waivers.md](references/waivers.md) |
| Registry and dbt folders disagree, project merge | [references/registry-consolidation.md](references/registry-consolidation.md) |
| "Which rules should we enforce?", tune `.dbt-quality.yml` | the `dbt-standards` skill (`../dbt-standards/SKILL.md`) |
| `auditDbtQuality` state-machine task | `../migrate-objects/migrate-etl/DBT_QUALITY_AUDIT.md` |

Point users who want install, CI or troubleshooting docs at [README.md](README.md).

## Core rules

1. **Audit is not repair.** An audit reports; a repair changes files, and only after the user
   approves its diff. A finding is evidence to review, not permission to edit.
2. **The tool decides what a finding is.** Get a rule's meaning and remediation from the report's
   `rules` map or `scai dbt-quality rules --code <rule_id>`, not by reading analyzer code.
3. **Report only what the tool returned.** Never invent a finding, and never call a clean partial
   run "fully validated": skipped checks and input gaps are not passes.
4. **A saved decisions file is approval.** A `DbtQualityDecisions.<ts>.json` the user saved from the
   report and moved into `reports/` approves its *Ignore permanently* items. `audit` loads the newest
   one and writes their `managed_by: decisions` waivers itself; do not add those waivers by hand.
   Pass `--no-decisions` only when the user asks for an audit without them.

## Tools

dbt-quality ships with scai. The MCP tools and the CLI share one core and one latest result.

| Surface | Use |
| --- | --- |
| `dbt_quality_audit` (migration MCP) | Migration project, after `configure`; its one optional argument is `include_models`. Audits every registry dbt project with its DDL, writes markers and `reports/DbtQualityReport.<ts>.html` + `DbtQualityFindings.<ts>.json`, returns level 0 (`totals`, `rules`, `effort`, `repairable`, `delta`, `markersSkipped`). The `auditDbtQuality` task passes `where`. `include_models: true` embeds model source in the HTML, as `--include-models` does: only after the user approves source inclusion. |
| `dbt_quality_findings` (migration MCP) | Reads the latest result one level at a time; never audits. See [findings levels](references/findings-levels.md). |
| `dbt_quality_repair` (migration MCP) | Lists repairs, dry-runs one, or applies the exact reviewed `plan_id`. Repairs: `bom`, `comment-trim`, `collate`, `cast-placeholder`, `empty-config`, `columns`, `sql-comments`, `alias`, `folder-config` and `metadata`. `safe` preplans the seven automatic steps; it never includes review-class aliases, folder settings or metadata. |
| `scai dbt-quality <command>` | Outside a migration project, for read-only previews, CI and editors: `audit`, `findings`, `lint`, `validate`, `rules`, `annotate`, `repair`, `setup-tasks`. `<command> --help` lists options. |
| `scai dbt-quality rules [--code <id>]` | Every rule with tier and level, or one rule's description, remediation and examples. |

## Limits

- No naming-convention validator: a migrated model may keep its source name; MIG0007 only flags ETL-instance names.
- Static rules are not dialect or business-result validation; run the project's dbt build and tests after a change.
- Migration detection may suppress `architecture` findings for converted code; that is scope policy, not proof of correctness.

## Stopping Points

Every write is gated in the sub-skill that performs it: see the ⚠️ STOP markers and the Stopping
Points section of [audit](audit/SKILL.md), [repair](repair/SKILL.md),
[repair-all](repair-all/SKILL.md) and [validate](validate/SKILL.md).

## Output

Report paths (or the checked file), scope, every coverage gap, and a short list of evidence-backed
fixes. Say whether model text was included and whether output is in a durable folder. Do not call
edits validated until the project's checks and a fresh audit have run.
