# Fix a dbt project

`fixCode` for a `kind=etl` unit whose dbt project failed: a failed dbt part at
`deploy` (parse, compile or build), or `auditDbtQuality` failed with
`dbtQuality`. [etl.md](etl.md) still holds. Never call `transition_status`.

`<migrate-objects>` below is [../../../migrate-objects](../../../migrate-objects).

## 1. Read the failure

| Failed task | Read |
|---|---|
| `deploy` | The failed dbt part's error in the deploy reply's `detail` file: the project, the model and the first error |
| `auditDbtQuality` | `extensions.tasks.auditDbtQuality.details.audit`, then the `unit` rows of `.scai/dbt-quality/findings.jsonl` for this unit's projects. The `{# SSC-...DBT... #}` marker above a model line names the finding there. |

Then read the project: `dbt_project.yml`, the active `profiles.yml`
(project-local first), `models/sources.yml`, the failing model's SQL and the
macros it calls. Read neighbouring projects only for naming conventions.

## 2. Which models may be edited

The unit's dbt projects are its `parts[].target.path` with `format: dbt`. An
AI-First unit (`files.source.path` under `source/_etl_aifirst/`): the model's
tier decides, as [etl-comparison.md §3](etl-comparison.md#3-ai-first-the-layer-a-code-fix-belongs-to)
says. A tier-1 model with a `conversion_emitter` or `conversion_ir` brief item is
not edited (`return-to-convert`).

## 3. Repair

| Failure | Do |
|---|---|
| Invalid YAML or Jinja, an unresolved placeholder, a `profile:` naming no `profiles.yml` stanza, a broken macro, a contradicted source declaration | Fix it first: a bootstrap defect hides every later error. |
| A model's SQL fails to parse, compile or build | Edit the named model. |
| A column-contract finding (`SSC-EWI-DBTCOL0002` to `0006`): the model's output column differs from the converted table DDL in type or collation | Cast or collate that column in the model to the DDL's type when that still means what the source means. Never edit the table DDL: another unit deploys it. |
| Any other error-level finding | Do what the finding's remediation says, in the model. |
| A name, database or credential the evidence does not give | Escalate with `needs-user`. No edit. |

`<%NAME%>` is a database binding token that deploy resolves. Keep it, and never replace it with a literal database name.

Derive names only from the target path, project convention, the registry or the
failure. Never write a password, token or private key; keep `env_var`
references. Keep `ref()` and `source()` targets, comments, materialization and
the SnowConvert override layer unless the failure proves one wrong. Never use
constants, `NULL`, `WHERE FALSE`, deleted predicates or a weaker test to make a
command pass. Never clear a finding by editing `.dbt-quality.yml`, adding a
waiver or deleting a marker; the next audit removes the markers of fixed
findings.

## 4. Check before the push

In this order; a failing check is not pushed:

1. `dbt parse --project-dir "<target.path>"` and `dbt compile --project-dir "<target.path>"`,
   with the project's existing profile.
2. A tier-2 or tier-3 model edited (AI-First): the Gate B recheck of
   [etl-comparison.md §3](etl-comparison.md#3-ai-first-the-layer-a-code-fix-belongs-to).
   The edit is not accepted without a passing recheck: on a failing one,
   escalate with `recheck.json`; the record's `status` is `failed`.
3. `auditDbtQuality` failed only: `walk_run(op="dbt_quality_audit")`, the
   audit again. Ignore the reply's `fix` text. Read this unit's verdict in the
   reply. This unit still failing with the same finding is the etl.md "Stop"
   rule; a new finding goes back to §3; `dbtQualityInputs` is escalated with
   `needs-user`. Only a passing audit is followed by the push. Re-read the
   edited models after the audit; it rewrites markers.

Record `dbt parse`, `dbt compile` and `gate_b recheck` in the attempt's
`checks` (etl.md "Record"); `failure_class` is `sql` or `dbtQuality`.

## 5. Push

- `auditDbtQuality` failed: do not deploy. `walk(action="done")`; the machine
  reads the audit's stamp and deploys.
- `deploy` failed: etl.md "Push" (`walk_run(op="deploy")`).
