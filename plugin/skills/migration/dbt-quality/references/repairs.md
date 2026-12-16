# Repair notes

Read the note for a repair before showing its dry run. Every repair ends with an annotate pass over
the files it changes, in the same diff and `plan_id`: they gain markers for remaining findings and
lose those of fixed ones.

| Repair | Class | Fixes | Notes for review |
| --- | --- | --- | --- |
| `bom` | automatic | PRJ0025 | |
| `comment-trim` | automatic | SQL0015 | Removes only the next Jinja tag's left trim after an executable SQL line comment. |
| `collate` | automatic | SQL0016 | Rewrites complete operands to lower-case function form with a parse check. Standalone `collate` also lists review-only positions; `safe` takes only automatic matches. Spans crossing Jinja statements are skipped as `jinja_control_boundary`: never expand that control flow by hand. |
| `cast-placeholder` | automatic, needs DDL | MIG0011 | Uses migration or configured DDL bound to the reviewed plan. |
| `empty-config` | automatic | MAT0013 | |
| `sql-comments` | automatic | SQL0017 | Default pattern is case-sensitive `^Source:`; change with CLI `--pattern` / MCP `options.pattern`. Lines inside Jinja comments/raw blocks or with Jinja delimiters are skipped: show these skips. |
| `columns` | automatic | COL0005, COL0008, ... | Column type and collation against DDL; pass the audit's DDL inputs. Use it, not legacy `fix-columns --write`. |
| `alias` | review, needs dbt | PRJ0024 | Not in `safe`. |
| `folder-config` | review, needs dbt | MAT0012, MAT0006 | Not in `safe`. |
| `metadata` | review, needs dbt | ARC0008, ... | See below. |

Rule IDs are abbreviated (`PRJ0025` is `SSC-EWI-DBTPRJ0025`); `...` means more rules — the repair list shows each repair's matches.

`safe` plans every automatic step against the preceding in-memory outputs before the first write;
a planning or baseline-gate failure writes nothing, and a post-write failure stops later steps and
keeps staged edits and evidence.

## `metadata`

Brings properties to the standard in one plan: one `<model>.yml` beside each model (new where
missing), `_<source>__sources.yml` beside the models that read each source (`git mv` / `git rm`,
`git init` + `git add` first when needed), `dbt_constraints` and `dbt_semantic_view` in
`packages.yml`, contracts, `data_type` and DDL keys, `CHECK` tests and source-comment descriptions
for models with a scai DDL table, and `+persist_docs`.

- Show every rename, removal and new file in review.
- A plan that edits a package file runs `dbt deps` before its parse; baseline dependencies must be installed.
- `dbt_constraints.primary_key` implies NOT NULL; a plain `unique` test is not a primary key.
- New files carry one-line YAML markers with commented syntax: fill the placeholder, or delete only the `#` of the syntax lines.
- It reads dbt Hub for package ranges; offline it uses bundled versions and warns.

## dbt gate evidence

dbt calls time out after 120 s; inspect `timed_out`, `stdout_truncated`, `stderr_truncated` and
`cleanup_errors`. `compile` selects changed models (`path:<model>`) and does not certify descendants.
An untracked rename or removal source is refused, since Git holds no copy of it.
