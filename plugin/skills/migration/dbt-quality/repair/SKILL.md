---
name: dbt-quality-repair
parent_skill: dbt-quality
description: "Applies reviewed dbt-quality repairs (list, dry run, approve the diff, apply the exact plan_id), then fixes findings with no repair through the marker loop. Use for: fix these dbt-quality findings, repair converted dbt, fix column types against DDL, SSC-EWI-DBT marker, consolidate migrated dbt projects."
---

# Repair dbt-quality findings

A repair is a checked, reviewable edit: the dry run writes a diff and a `plan_id`; only that exact
plan is applied, after the user approves it. Repairs stage changes and never commit. Findings with no
repair go through the marker loop.

## Workflow

### Step 1: List repairs

Call `dbt_quality_repair` with no `issue` (CLI: `scai dbt-quality repair [<root>] --json`). Show the
repairs and match counts per project. Take availability from this list, not from a rule ID. Per-repair
behaviour is in [repairs.md](../references/repairs.md).

### Step 2: Dry run

Call it with the chosen `issue` and `apply: false` (CLI: `scai dbt-quality repair <issue> <root>`).
Fix `project`, `select`, `options`, `allow_dirty` and `verify` now and keep them unchanged through
review. A dry run executes no dbt. To repair chosen findings only, pass a rule ID or level-1 finding
IDs as `ids` (CLI `--id <selector>`, repeatable) instead of `select`.

For column type and collation fixes use `issue: "columns"` with the same DDL inputs as the audit.

### Step 3: Review

Read the returned `report_json` and `changes_diff` paths (MCP: `preview-<combined_plan_id>.json/.diff`
under `.dbt-quality/repair/<issue>/`). Check `complete` and `evidence_write_errors`; if evidence is
missing, explain and stop. `git_steps` (CLI text: `before apply: ...`) lists the Git commands `apply` runs
itself, such as `git init` and `git add` in a folder with no Git work tree: show them as part of what
apply will do, and never run them yourself.

**⚠️ STOP:** show the summary, the diff, and every skip and warning (renames, removals and new files
for `metadata`). Get approval before any model file is changed or staged.

### Step 4: Apply

Call it with `apply: true` and the returned `plan_id` (CLI: repeat with `--apply`). Never reuse an
old plan or change an option: any changed input, scope, option, report or diff needs a fresh dry run
and review. `--allow-dirty` / `allow_dirty` only when the user asks; files the repair edits must
still be clean. A concurrent run fails with `another audit or repair of <root> is running`.

### Step 5: Gate and results

Show the gate result, staged paths and per-rule audit delta. The default gate is `parse` (no
warehouse); `compile` also compiles changed models and dependants; `none` skips dbt. A failed gate
keeps edits and evidence: show the reported `git restore` command, do not run it.

On `needs_dbt`, never switch to `none` or install dbt yourself. **⚠️ STOP:** show these choices and
let the user install one (or explicitly approve the weaker `none` gate):

```bash
uv tool install --python 3.12 dbt
uv tool install --python 3.12 dbt-oss
uv tool install --python 3.12 dbt-core --with dbt-snowflake
uv tool update-shell
dbt --version
```

Full dbt v2 ([license](https://www.getdbt.com/dbt-fusion-engine-license-agreement)), OSS v2, Core
v1. Check `uv tool dir --bin` is on `PATH` before retrying.

**⚠️ STOP:** get approval before another migration audit (it writes markers).

### Step 6: Marker loop for findings with no repair

In a migration project the audit already wrote markers; start at item 4. Otherwise:

Writing markers (`annotate --write`, or `dbt_quality_audit` in a migration project) also creates
the stub entry `- name: <model>` of each model with no properties entry, in its `<model>.yml`
beside the SQL: a new file, or appended to the `models:` of an existing one. A versioned model's
files get none: their entry is the `versions:` of the model's entry.

1. `scai dbt-quality annotate <root>` prints the diff and writes nothing.
2. **⚠️ STOP:** show the diff and get approval.
3. `scai dbt-quality annotate <root> --write` (refuses if a dbt file has uncommitted changes).
4. For each marker `{# SSC-EWI-DBT<PACK><NNNN> - <name>: <subject> #}` (YAML:
   `# SSC-EWI-DBT<PACK><NNNN> - <name>`, optionally followed by `. <what to do>`; Python:
   `# ** SSC-EWI-DBT<PACK><NNNN> - <name>: <subject> **`), run
   `scai dbt-quality rules --code <code>` and fix the construct the marker sits above, after the user
   approves the model change. Leave the marker: the next audit or `annotate` removes fixed ones.
   Commented YAML syntax lines directly under a marker belong to it.
5. Test the change, then audit again. `annotate --remove --write` removes markers in scope. It
   keeps the stub entries and `<model>.yml` files that writing the markers created: remove those by
   hand (or with `git`) if you do not want them.
6. Commit the markers and stubs before `scai dbt-quality repair ... --apply`: the apply refuses
   while the stubs or other dbt files it would write are uncommitted (unless `--allow-dirty`), and
   fills each stub in place.

SnowConvert's own markers (`SSC-EWI-DBT0001`, `SSC-EWI-INF0039`, `!!!RESOLVE EWI!!!`) are not
dbt-quality markers; MIG0001-0003 report them.

### Step 7: Consolidation order for migrated estates

Start here, then adjust to the real dependencies:

1. Hooks that write (INC0010, INC0001-0003, INC0016-0020) first: a hook-written table is not a dbt
   node, so its readers can run before the writer. Make the model the table (`alias`, `schema`,
   `table`/`incremental`) or move the hook's SELECT into a new model; switch readers from
   `source()` to `ref()`; keep a hook only for control rows no model reads.
2. Vars and parameters (PRJ0009-0018): verify sentinel defaults before changing load behaviour.
3. Macro duplication (MAC0010, MAC0015-0017).
4. Project consolidation (PRJ0001-0003, PRJ0006) after ownership is confirmed. In a migration
   project follow [registry-consolidation](../references/registry-consolidation.md).
   **⚠️ STOP:** show the affected units and get approval before any registry patch.

For a false positive or accepted trade-off, see [waivers](../references/waivers.md); get approval
before adding a waiver.

## Stopping Points

- ✋ Step 3: diff review before apply
- ✋ Step 5: dbt install choice; approval before re-auditing
- ✋ Step 6: before `annotate --write` and before each model change
- ✋ Step 7: before any registry patch

## Output

The repairs applied with their `plan_id`, gate result, staged paths, audit delta, the markers fixed by
hand, and what remains with reasons. Never commit or discard edits automatically.
