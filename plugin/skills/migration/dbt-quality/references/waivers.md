# Configuration and waivers

**⚠️ STOP:** get approval before adding a waiver or changing `.dbt-quality.yml`. To choose rules
for a team, use the `dbt-standards` skill instead.

## Where configuration comes from

One `.dbt-quality.yml` (or `.yaml`) applies to the whole audit: the first found at the audit root
or up to eight folders above it, stopping at the Git root. A project's own file is not read when its
estate is audited. Keys: `thresholds`, `migration`, `disabled_rules`, `ignore`, `exclude_dirs`,
`ddl_paths`, `type_compare`, `ddl_bindings`.

## Waive narrowly

Prefer a narrow waiver to disabling a rule, and record why it is acceptable:

```sql
select id from analytics.public.orders  -- dbt-quality: ignore SSC-EWI-DBTSQL0006
-- dbt-quality: ignore-file SSC-EWI-DBTDOC0002
```

```yaml
# .dbt-quality.yml — for findings with no single line (project- and estate-wide)
ignore:
  - paths: ["models/legacy/**"]
    rules: [SSC-EWI-DBTARC0001]
```

Directives count only inside comments. After code, a directive covers that line; on its own line,
it covers that line and the next non-blank one. Anchor at the reported location (often
`{{ config() }}`). Waived findings stay in the report as suppressed.

## An expected finding is missing

Search for `dbt-quality: ignore` directives, the `ignore:` block of the governing
`.dbt-quality.yml` (possibly in an ancestor folder), and the report's `suppressed` section. Check
`disabled_rules`, which yields skipped checks, not findings. If the user disputes migration
classification, show `projects[].provenance.signals` and offer `migration.mode: native |
lift_and_shift` or `migration.paths`.
