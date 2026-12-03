---
name: dbt-consolidation
description: Collect one dbt consolidation choice before SSIS, Informatica and IBM DataStage dbt conversions. Consolidate SSIS projects and models by package, consolidate every SSIS package into one dbt project, consolidate Informatica projects and models by folder, consolidate every Informatica folder into one dbt project, consolidate DataStage jobs by DataStage project, or retain the per-Data-Flow/per-mapping/per-parallel-job layout. Supplies `--consolidate-dbt-projects` or, when only SSIS or only Informatica is on dbt, `--consolidate-as-single-dbt-project` for `scai code convert`. Load from `convert` or `code-conversion-only` only when ETL will emit dbt.
parent_skill: migration
license: Proprietary. See License-Skills for complete terms
---

# dbt Consolidation

Load this skill from `convert` or `code-conversion-only` only when:

- `source/_etl/` contains **SSIS** (`.dtsx`) **and** the user chose the **dbt** target (not Snowflake Scripting), or
- `source/_etl/` contains **Informatica** PowerCenter XML **and** the user chose the **dbt** target (not Snowflake Scripting), or
- `source/_etl/` contains **IBM DataStage** (`.dsx`). DataStage has no other target: it always emits dbt.

Do **not** load this skill for Informatica Snowflake Scripting, SSIS Snowflake Scripting, AI-First "Something else" ETL, or when `source/_etl/` is empty. When a project has several platforms and some chose Snowflake Scripting, ask only about the platforms on dbt.

Consolidation defaults **on** after the question unless the user chooses the per-object layout (SSIS: one dbt project per Data Flow; Informatica: one dbt project per mapping; DataStage: one dbt project per parallel job). Still ask before convert. Accepting the recommended default sets `CONSOLIDATE_DBT_PROJECTS`.

Every workload asks **one** consolidation question. `--consolidate-dbt-projects` consolidates SSIS by package, Informatica by folder and DataStage by DataStage project. `--consolidate-as-single-dbt-project` writes one dbt project for the whole workload. It is offered only when SSIS alone or Informatica alone is on dbt. Never offer it for DataStage: `scai` writes one dbt project per DataStage project for that flag too, so the choice would not do what it says. The two flags are mutually exclusive. When more than one platform is on dbt, ask once and apply that answer to all of them; do not offer or pass the single-project flag on that question.

## Workflow

Detect platform from `source/_etl/` (`.dtsx` = SSIS; Informatica XML = Informatica; `.dsx` = DataStage). When `SSIS_SCRIPTING_MODE` is set, treat SSIS as absent: those packages are not becoming dbt. When `SCRIPTING_MODE` is set, treat Informatica as absent the same way.

- **Informatica dbt only** (no other platform on dbt): ask the question in "Informatica dbt only".
- **SSIS dbt only**: ask the question in "SSIS only".
- **DataStage only**: ask the question in "DataStage only".
- **More than one platform on dbt**: ask the question in "More than one platform on dbt".

### Informatica dbt only

Say to the user (verbatim):

> *"Consolidating by folder writes one dbt project per PowerCenter folder (`--consolidate-dbt-projects`). Mappings in that folder share the project, and each mapping's models stay under `models/<mapping>/`, tagged with the mapping name. The other choices write one dbt project per mapping, or one dbt project for the whole workload. Consolidating into a single dbt project writes one dbt project for the entire workload (`--consolidate-as-single-dbt-project`). Models stay grouped by folder and mapping inside that project (`models/<folder>/<mapping>/`, tagged `<folder>__<mapping>`). It is not the default."*

Then ask via `ask_user_question` (`multiSelect = false`):

> "How should Informatica dbt projects and models be organized? (1 is recommended)"
>
> 1. **Consolidate dbt projects and models by folder** (default)
> 2. **Generate 1 project per mapping**
> 3. **Consolidate into a single dbt project**

### SSIS only

Say to the user (verbatim):

> *"Consolidation is the recommended default for SSIS. It writes one dbt project per SSIS package (`{PackageName}Dbt/`) instead of one project per Data Flow (`--consolidate-dbt-projects`) and consolidates sequential models within that project. You review and deploy fewer dbt projects and models. Choose another layout only if you want a separate project and models for each Data Flow, or one project for the whole workload. Consolidating into a single dbt project writes one dbt project for the entire workload (`--consolidate-as-single-dbt-project`). Models stay grouped by package and Data Flow inside that project. It is not the default."*

Then ask via `ask_user_question` (`multiSelect = false`):

> "How should SSIS dbt projects and models be organized? (1 is recommended)"
>
> 1. **Consolidate dbt projects and models by package** (default)
> 2. **Generate 1 project per Data Flow**
> 3. **Consolidate into a single dbt project**

### DataStage only

Say to the user (verbatim):

> *"Consolidation is the recommended default for IBM DataStage (Preview). It writes one dbt project per DataStage project instead of one per parallel job (`--consolidate-dbt-projects`). Each job's models stay under `models/<job>/` in that project, and the Snowflake task graphs of sequence jobs select them by tag. Choose the other layout only if you want a separate dbt project for each parallel job."*

Then ask via `ask_user_question` (`multiSelect = false`):

> "How should DataStage dbt projects and models be organized? (1 is recommended)"
>
> 1. **Consolidate dbt projects and models by DataStage project** (default)
> 2. **Generate 1 project per parallel job**

Do **not** offer a single-dbt-project choice. Do **not** set `CONSOLIDATE_AS_SINGLE_DBT_PROJECT` or pass `--consolidate-as-single-dbt-project`.

### More than one platform on dbt

Say to the user (verbatim), keeping only the sentences for the platforms on dbt:

> *"Consolidation is the recommended default. For SSIS it consolidates dbt projects and models by package (`{PackageName}Dbt/`) instead of one project per Data Flow. For Informatica it consolidates projects and models by PowerCenter folder instead of one project per mapping. For DataStage it consolidates projects and models by DataStage project instead of one project per parallel job (`--consolidate-dbt-projects`). Choose the other layout only if you want separate projects and models for each Data Flow, mapping and parallel job."*

Then ask via `ask_user_question` (`multiSelect = false`), naming only the platforms on dbt. With SSIS and Informatica:

> "How should dbt projects and models be organized? (1 is recommended)"
>
> 1. **Consolidate by SSIS package and Informatica folder** (default)
> 2. **Generate 1 project per Data Flow and per mapping**

With DataStage among them, add it to both choices: "DataStage project" to option 1 and "per parallel job" to option 2, for example **Consolidate by Informatica folder and DataStage project** and **Generate 1 project per mapping and per parallel job**.

Do **not** offer a single-dbt-project choice. Do **not** set `CONSOLIDATE_AS_SINGLE_DBT_PROJECT` or pass `--consolidate-as-single-dbt-project`. The flag is offered only when SSIS alone or Informatica alone is on dbt.

For DataStage only and for more than one platform on dbt:

- On **1**, including when the user accepts the recommended default, set `CONSOLIDATE_DBT_PROJECTS = true` for the calling skill.
- On **2** only, leave `CONSOLIDATE_DBT_PROJECTS` unset. Do **not** pass `--consolidate-dbt-projects` or `--consolidate-as-single-dbt-project`.

For Informatica dbt only and for SSIS only:

- On **1**, including when the user accepts the recommended default, set `CONSOLIDATE_DBT_PROJECTS = true`. Leave `CONSOLIDATE_AS_SINGLE_DBT_PROJECT` unset.
- On **2**, leave both unset. Do **not** pass `--consolidate-dbt-projects` or `--consolidate-as-single-dbt-project`.
- On **3**, set `CONSOLIDATE_AS_SINGLE_DBT_PROJECT = true` and leave `CONSOLIDATE_DBT_PROJECTS` unset. Pass `--consolidate-as-single-dbt-project` only. The calling skill still appends the other platform's scripting flag when that platform is on Snowflake Scripting.

Never pass both consolidation flags.

Then return to the calling skill. Do not ask another consolidation question.

## Option Reference

| Option | Description |
|--------|-------------|
| `--consolidate-dbt-projects` | Recommended default. SSIS: consolidate projects and sequential models by package at `{PackageName}Dbt/` instead of one project per Data Flow. Informatica: one dbt project per folder instead of one per mapping, with models under `models/<mapping>/`. DataStage: one dbt project per DataStage project instead of one per parallel job, with models under `models/<job>/`; sequence-job tasks run it with `--select tag:<job>`. Pass when the user chooses that consolidation, including the recommended default. Leave unset for the per-Data-Flow/per-mapping/per-parallel-job layout and for the single-project choice. Ignored for Informatica Snowflake Scripting. Mutually exclusive with `--consolidate-as-single-dbt-project`. |
| `--consolidate-as-single-dbt-project` | SSIS dbt only or Informatica dbt only, when the user chooses **Consolidate into a single dbt project**. One dbt project for the whole workload (`etl_dbt_project`). SSIS models stay grouped by package and Data Flow. Informatica models stay grouped by folder and mapping (`models/<folder>/<mapping>/`, tagged `<folder>__<mapping>`). Never for DataStage, which it consolidates by DataStage project only. Do not pass it with `--consolidate-dbt-projects`, for the shared answer when more than one platform is on dbt, or for the platform that chose Snowflake Scripting. It combines with the other platform's scripting flag. |

## CHECKPOINT Addendum

After the calling skill's conversion CHECKPOINT, also confirm:

- [ ] exactly one consolidation question was asked
- [ ] the convert flag matches the answer: `--consolidate-dbt-projects` only for package, folder or DataStage-project consolidation; neither flag for the per-Data-Flow/per-mapping/per-parallel-job layout; `--consolidate-as-single-dbt-project` only when SSIS-only or Informatica-only chose the single dbt project

- [ ] after convert, the registry check in [registry-consolidation](../dbt-quality/references/registry-consolidation.md) ran: every dbt target holds `dbt_project.yml`, and a unit targets every deployable dbt project

Then return to the calling skill.
