---
name: dbt-quality-validate
parent_skill: dbt-quality
description: "Checks one dbt model or properties file with dbt-quality, lints a project for CI or the editor Problems panel, and sets up VS Code tasks. Use for: validate this model, lint this dbt file, check this schema.yml, CI gate for dbt-quality, Problems panel, editor tasks."
---

# Validate a file, lint, editor tasks

## Workflow

### Step 1: Validate one file

```bash
scai dbt-quality validate path/to/models/gold/dim_customers.sql   # .sql or .py model
scai dbt-quality validate path/to/models/gold/_gold__models.yml  # .yml/.yaml properties file
scai dbt-quality validate --strict path/to/model.sql              # exit 1 on an error finding
```

- A model runs only model-scoped rules; project and portfolio rules are skipped, not passed.
- A `.yml`/`.yaml` file (properties, `dbt_project.yml`, `packages.yml`) audits its project and
  reports the findings located in that file. An unparseable YAML file exits 1.
- Exit 0 is not "fully validated". It is also what you get for a path that is not a discovered model,
  is outside a dbt project, has another extension, or does not exist. If nothing is reported on a
  file with known problems, check that it sits under the project's model paths below a
  `dbt_project.yml`.

Report "No active findings from the model-scoped checks that ran" when that is what it shows, and use
`lint` or the [audit](../audit/SKILL.md) when the question needs broader coverage.

### Step 2: Lint a project (CI, editors)

```bash
scai dbt-quality lint <project> [--format json] [--min-level warning] [--strict]
```

One line per finding: `path:line:col:endLine:endCol: level: [RULE-ID] message -> fix`. `--strict`
exits 1 on active error findings only. Do not read `--format json` for a whole project into context;
filter it.

### Step 3: Editor tasks

**⚠️ STOP:** `setup-tasks` writes `.vscode/tasks.json`. Ask first, unless the user asked for editor
setup.

```bash
scai dbt-quality setup-tasks [PATH]
```

It adds `dbt: quality suggestions` and a 5-minute watch task at the dbt project root, keeping other
tasks. It exits 1 without `dbt_project.yml` or on invalid JSON (comments unsupported). `scai` must be
on the editor's PATH; diagnostics appear after the task runs. Tell the user to reload the window.

## Stopping Points

- ✋ Step 3: before writing `.vscode/tasks.json`

## Output

The checked file or project, the findings returned, which scopes did not run, and the exit status.
