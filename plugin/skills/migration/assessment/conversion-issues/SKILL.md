---
name: conversion-issues
description: Builds the AIM conversion-issues artifact and Jira ZIP from registry SSC-EWI markers, then fills Problem Description.
parent_skill: assessment
license: Proprietary. See License-Skills for complete terms
---

# Conversion issues

Non-interactive child. Do not ask questions. Call `configure` with `project_dir` from the parent, then run the command from that project.

The first command is not the result. It collects issues and leaves `problem_description` empty. Returning after that command, or checking only counts and files, is a failure. Done means the regenerated JSON has `problem_description` filled for every summary row, or there are zero pairs.

## 1. Collect

```bash
scai assessment conversion-issues
```

This reads the code unit registry and converted files, including ETL part SQL. An ETL package is included when the unit or a part has an `SSC-EWI-` issue. It writes every distinct pair. Do not limit the run to a subset.

Each pair is typed for the report tabs and the Jira CSV. Informatica mappings and workflows are both **Informatica**. SSIS packages are **SSIS**. A Teradata BTEQ (or other) script uses its source format, such as **BTEQ**.

The HTML report, the dashboard, and the JSON `panels` list use this tab order:

1. Summary
2. Table, View, Function, Procedure
3. Other SQL objects (Macro, Index, and the rest, alphabetically)
4. Scripts (BTEQ)
5. The ETL platform last (SSIS or Informatica)

Every ETL row's Issue Information in the Jira CSV names its **Target**: `Snowflake Scripting` when `project.yml` `etl_target` is `snowflake_scripting` and the row's platform is in `etl_scripting_platforms` (a list missing there means Informatica), otherwise `dbt`. A project with no `etl_target` converted its ETL to dbt, since `scai code convert` records the target only for Snowflake Scripting.

For an ETL sample, the original-input highlight prefers the SSIS `User_*` variable whose converted SQL holds the marker (the `VariableValue` under `ObjectName`), or the quoted construct / component in an Informatica package. It does not fall back to the first `PropertyExpression` in the file unless the EWI is itself a property-expression issue (`SSC-EWI-SSIS0013`).

It writes:

- `<project_dir>/artifacts/assessment/conversion-issues.json`
- `<project_dir>/artifacts/assessment/conversion-issues/conversion_issues.csv`
- `<project_dir>/artifacts/assessment/conversion-issues/conversion_issues.zip`

Zero `SSC-EWI-` pairs is success: JSON only, no CSV, no ZIP, and no enrichment. Stop there and return `ok`. `ASM0045` (no registry) is `error`, not `skipped`.

## 2. Enrich

Required whenever the summary panel has rows. Read `panels` where `id` is `summary`. For each row, take `code` and `description` only.

For each distinct pair, write a Problem Description that names the construct in the description. Use sources in this order:

1. AIM conversion-issue documentation in the Snowflake migrations documentation
2. The source dialect documentation
3. Snowflake SQL documentation

Do not leave `<!-- ewi-skill:agent-must-fill -->`. Do not write a Recommended Fix.

Entries go in `<project_dir>/artifacts/assessment/conversion-issues/updates.json`:

```json
[{ "code": "SSC-EWI-0040", "description": "THE 'SET XACT_ABORT' CLAUSE IS NOT SUPPORTED IN SNOWFLAKE",
   "problem_description": "..." }]
```

Work in batches of at most 20 pairs. One reply that drafts every pair can pass the model's output-token limit and be cut off before anything is saved. When `updates.json` already exists, keep its entries and research only the rows whose `problem_description` is still empty. For each batch:

1. Take the next 20 or fewer summary rows whose `problem_description` is empty.
2. Save only that batch. When `updates.json` does not exist yet, create it with the batch's entries. Otherwise edit it to append the batch's entries to the array, with a comma after the previous last entry, so the file stays one valid JSON array. Do not rewrite the earlier entries.
3. Run the command in section 3 (Regenerate), then read `conversion-issues.json` again for the rows still empty.

Repeat until no summary row is empty. When the command fails because `updates.json` could not be read or an entry did not match a row, fix that entry in `updates.json` and run it again. That is not an `error` to return.

## 3. Regenerate

```bash
scai assessment conversion-issues --updates artifacts/assessment/conversion-issues/updates.json
```

Run this after each batch, before the HTML report. Each run applies every entry in `updates.json`, so the rows saved by earlier batches stay filled. After the last batch, every summary row must have a non-empty `problem_description`. If any field is empty, fill it in another batch and regenerate. Do not return `ok` while any summary field is empty. The parent does not upload the ZIP. The report shows the ZIP path and the Share issues link.

## Return

JSON only:

```json
{ "sub_skill": "conversion-issues", "status": "ok", "output_json": "<abs>/artifacts/assessment/conversion-issues.json",
  "summary": "<distinct pairs> pairs, <instances> instances", "error": null }
```

Any other failure: `status` `"error"`, `output_json` `null`, `error` `"<message>"`.
