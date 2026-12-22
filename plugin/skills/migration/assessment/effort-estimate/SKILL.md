---
name: effort-estimate
description: Generates migration effort estimates by running `scai assessment effort-estimate`, which writes JSON for the assessment multi-report. Supports SQL Server, Redshift, Teradata, Oracle, and Vertica. Informatica mappings are a row on those projects, the same as SSIS packages.
parent_skill: assessment
license: Proprietary. See License-Skills for complete terms
---

# Effort Estimates

Thin wrapper over `scai assessment effort-estimate`. SCAI reads the code-unit registry, bands every object by complexity, prices each band against the dialect's rate card, and writes one timestamped JSON the parent assessment multi-report consumes.

- **Supported dialects:** SQL Server, Redshift, Teradata, Oracle, Vertica. They price tables, views, procedures, functions, SSIS packages, and Informatica mappings. Any other dialect aborts with `ASM0031` — report `skipped`, not an error.

## Run

```bash
scai assessment effort-estimate
```

Writes `<project_dir>/artifacts/assessment/effort-estimates-YYYYMMDD_HHMMSS.json`. Return that path to the parent; the multi-report auto-discovers it from `--project-dir`. Never parse or rewrite the file.

## Sub-agent contract

The parent assessment skill runs this command itself during a full
assessment. When invoked standalone, call `configure` with `project_dir`
from the context block. Take no user prompts. On completion return **JSON only**:

```json
{
  "sub_skill": "effort-estimate",
  "status": "ok",
  "output_json": "<abs path to effort-estimates-*.json>",
  "summary": "<one-line: \"<ddl_objects> priced objects (in scope, missing references not counted)\", total_estimated_hours>",
  "error": null
}
```

- Unsupported dialect (`ASM0031`): `status` `"skipped"`, `output_json` `null`, `error` `null`.
- Any other failure: `status` `"error"`, `output_json` `null`, `error` `"<message>"`.
