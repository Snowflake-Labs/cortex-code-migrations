---
name: add-code-units-etl
description: Import ETL into the project during register. SSIS, Informatica PowerCenter and IBM DataStage (Preview) go under source/_etl via scai code add. Every other platform goes under source/_etl_aifirst and is registered as kind=etl. The platform question is the fixed chooseEtlPlatform setup card. Triggers from add-code-units Step 4.
parent_skill: add-code-units
license: Proprietary. See License-Skills for complete terms
---

# Add Local Source Code — ETL

Entered from `add-code-units/SKILL.md` Step 4. Rejoin that skill at Step 5.
This file is the only place the ETL import steps live.

**Skip this entire step for a dbt project.** If Step 1 found `dbt_project.yml`, do **not** ask the
ETL question — a dbt workload has no SSIS or Informatica packages, and asking it is a defect. Go
straight to Step 5 without calling `ask_user_question`.

ETL belongs in the project from register onward. SSIS, Informatica PowerCenter and IBM
DataStage (Preview) land in `source/_etl/` via `scai code add`. Every other ETL platform
(Apache Hop, Pentaho, or any other platform the user names) lands in
`source/_etl_aifirst/<platform>/`, and its units are registered in the Code Unit Registry
with `kind: etl` and `source.objectType: workflow` via the MCP `create_registry_unit` tool.
The two roots stay apart because the native `EtlFileClassifier` owns `source/_etl/` and only
understands SSIS `.dtsx`, PowerCenter XML repo exports and DataStage `.dsx` exports. Routing
other platforms' files through it would mis-arrange them.

This file is entered only when `has_etl_code` is `true`: the user already said yes on the extras
card, so never ask a standalone ETL yes/no. The platform question is a fixed setup card
(`chooseEtlPlatform`), not a question you write. Read `etl_platforms` from `configure()`:

- **Set:** it holds the comma-separated values the user picked (`ssis`, `informatica`,
  `datastage`, `hop`, `pentaho`, `another`, or a name they typed). Do not ask the platform
  again.
- **Not set:** call `progress_setup()` with no answers. When it returns the
  `chooseEtlPlatform` prompt, handle it as setup/SKILL.md step 3 says: with
  `shown_on_card: true` end the turn; otherwise ask it in one `ask_user_question` call
  (`multiSelect = true`) with the question and every option's label and description
  exactly as served, and submit with `progress_setup(answers={"etl_platforms": "..."})`.
  Only if `progress_setup()` does not return that prompt, ask the card below in one
  `ask_user_question` call, copying it word for word, then save the answer with
  `configure(etl_platforms="<comma-separated values>")`.

Never shorten, reword or drop an option's description: the "AI-First approach, not
native support" sentence must reach the user on every AI-First option, and "(Preview)" on
IBM DataStage. Never name, as examples or suggestions, any ETL platform other than SSIS,
Informatica PowerCenter, IBM DataStage, Apache Hop and Pentaho.

<!-- platform-card:begin (must match chooseEtlPlatform in setup.json) -->
> "Which ETL platform is your ETL code from? Select all that apply."
>
> - **SSIS**: SQL Server Integration Services .dtsx packages. Native support: converted directly, not through the AI-First approach.
> - **Informatica PowerCenter**: PowerCenter XML repository exports. Native support: converted directly, not through the AI-First approach.
> - **IBM DataStage (Preview)**: DataStage .dsx job exports (parallel and sequence jobs). Native support (Preview): converted directly to dbt projects orchestrated by Snowflake tasks, not through the AI-First approach.
> - **Apache Hop (AI-First, not native support)**: Hop pipelines and workflows (.hpl, .hwf). AI-First approach, not native support: a model-assisted conversion with narrower coverage than SSIS and Informatica PowerCenter; each converted job is trusted only after it passes validation against the original.
> - **Pentaho (AI-First, not native support)**: Pentaho transformations and jobs (.ktr, .kjb). AI-First approach, not native support: a model-assisted conversion with narrower coverage than SSIS and Informatica PowerCenter; each converted job is trusted only after it passes validation against the original.
> - **Another ETL platform (AI-First, not native support)**: Any other ETL tool; you name it next. AI-First approach, not native support: a model-assisted conversion with narrower coverage than SSIS and Informatica PowerCenter; each converted job is trusted only after it passes validation against the original.
<!-- platform-card:end -->

Handle each picked platform in turn:

- **SSIS / Informatica Power Center / IBM DataStage:** compare the ETL folder to `<INPUT_PATH>`
  (the import root from Step 1, not a `sql/` child of it):
  - If it is **the same as, or inside, `<INPUT_PATH>`** — including `etl/` next
    to `sql/` under the folder the user named — Step 3 already imported it.
    `code add` classifies and promotes ETL anywhere under the input path, not
    just at its root. Proceed to Step 5 without running a second `code add`.
  - Only if ETL lives **outside** that tree (a genuinely separate folder) run:

    ```bash
    scai code add -i <ETL_PATH> --json
    ```

    Do **not** pass `--overwrite` here — the SQL is already in `source/` and would be
    wiped. Launch it with `run_in_background=true`, or set the bash tool `timeout` to at least `900000` (15 minutes). The default 120 second timeout kills the process. If it times out, runs in the background or fails, handle it as
    [Step 3 of the skill](SKILL.md#if-the-import-times-out-or-runs-in-the-background) says.

  Getting the containment check wrong is not silently destructive: re-adding files
  already in `source/` fails with `ADD0007` (a conflict listing the offending files)
  rather than creating duplicate registry entries. But it is a dead end for the user,
  so check containment rather than plain path equality.

  `code add` arranges the packages into `source/_etl/`. Confirm they landed there
  before continuing.

- **Apache Hop / Pentaho / Another ETL platform:**
  1. For **Apache Hop** or **Pentaho**, the slug is `hop` or `pentaho`; check it against
     the files (`.hpl` / `.hwf` are `hop`, `.ktr` / `.kjb` are `pentaho`), and when the
     folder holds both, register each set separately. For **Another ETL platform**, ask
     "Which ETL platform is it?" as a plain question with no examples, accept the name
     the user gives, and store it as a lower-case slug.
     For Hop, `hop` and `apacheHop` are the same intake: the helper vendors under
     `source/_etl_aifirst/hop/` and enumerates `units[].platform` as `apacheHop`.
  2. Ask for the folder path containing the platform's source documents.
  3. Copy losslessly into `source/_etl_aifirst/<platform>/` by invoking the enumeration
     helper — do **not** hand-copy files and do **not** run `scai code add` for these
     files. The helper is a lossless copy plus a per-document enumeration; it does
     **not** write any parallel manifest. Registration goes through the MCP
     `create_registry_unit` tool in step 4 below.

     ```bash
     python3 "<PLUGIN_ROOT>/register-code-units/scripts/import_aifirst_etl.py" \
       --platform <PLATFORM_SLUG> \
       --source "<ETL_PATH>" \
       --json
     ```

     `<PLUGIN_ROOT>` is this skill's grandparent directory
     (`.../plugin/skills/migration`). Add `--overwrite` if the user is re-importing on
     purpose. The helper is stdlib-only and runs anywhere Python 3.10+ is on PATH.
  4. Read back the JSON envelope. Its `units` array holds one entry per source
     document, each with the fields `create_registry_unit` needs: `unit_id`, `name`,
     `platform`, `format`, `source_file` (project-relative). Query those deterministic
     IDs first. For an ID that already exists, verify that its platform, format, and
     `files.source.path` exactly match the envelope and do not recreate it. Stop on a
     mismatch. For each missing ID, call with that unit's envelope fields — pass
     `units[i].platform` as `platform`, not the asked slug. Hop's envelope platform
     is `apacheHop`.

     ```
     create_registry_unit(
       unit_id="<UNIT_ID>",
       name="<NAME>",
       platform="<UNIT_PLATFORM>",
       format="<FORMAT>",
       source_file="<PROJECT_RELATIVE_SOURCE_PATH>"
     )
     ```

     The MCP tool stamps `kind: etl`, `source.objectType: workflow`, keeps unlisted
     platforms under `extensions.sourcePlatform` (never faked as SSIS or Informatica),
     and refuses to overwrite an existing id. The query-before-create rule makes an
     identical re-import idempotent while preserving that refusal for collisions.

     Do **not** call `register_units` for these units and do **not** pass
     `customKind`. `register_units` creates `kind: custom` units without
     `files.source.path`, which is the exact shape this register step must not write.

  5. Verify each unit reached the registry with the shape convert expects.
     Query by the envelope `unit_id`:

     ```
     query_registry(
       where="id = '<UNIT_ID>'",
       fields="id,kind,source,files,extensions"
     )
     ```

     Confirm `kind: "etl"`, `source.objectType: "workflow"`, and a
     `files.source.path` equal to the vendored source file, and
     `extensions.sourcePlatform` equal to the envelope platform. A Hop unit may also
     have `source.platform = apacheHop`; do not set or change either with
     `update_registry`. If any of that is missing, stop and tell
     the user. There is no side manifest to fall back to.

  Repeat steps 3–5 once per platform if the migration has more than one AI-First ETL
  source. Do not mix `source/_etl/` and `source/_etl_aifirst/<platform>/` for the same
  platform — SSIS / Informatica PowerCenter / IBM DataStage files live only under `source/_etl/`, and
  everything else lives only under `source/_etl_aifirst/`.

