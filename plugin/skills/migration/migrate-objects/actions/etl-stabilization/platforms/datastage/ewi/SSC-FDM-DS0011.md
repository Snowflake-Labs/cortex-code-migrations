# SSC-FDM-DS0011 — Parameter Set Referenced but Not in the Source

A parallel job refers to a DataStage parameter set that was not in the source given to the converter. The converter cannot read the set's fields, so it declares them empty in `dbt_project.yml`.

## Quick Reference

| Aspect | Detail |
|--------|--------|
| Marker type | Issue report entry (`ETL.Issues.csv`); no inline marker in the model |
| Breaks compilation? | **No** (but the run uses empty values) |
| Frequency | Occasional (once per job that refers to the set) |
| Common action | Add the parameter set to the source and re-convert, or fill the values by hand |

## Identification

The issues report has rows like:

```
SSC-FDM-DS0011, DATASTAGE PARAMETER SET '' IS USED BUT NOT DEFINED IN THE SOURCE CODE PROVIDED TO … ITS FIELDS ARE DECLARED EMPTY IN dbt_project.yml.
```

The set name between the quotes can be empty. The unit is the job (`<project>.<job>.<job>`). The effect shows in the parameters the job's models use (`SSC-FDM-DS0006`).

## Context

DataStage keeps parameter sets as separate catalog items (`catalogs/parameter-sets` in the export). A job export does not include them unless they were selected. Value files (DEV, TEST, PROD) are separate again.

## Decision Tree

1. **Is the set in the project's source?** Look in `catalogs/parameter-sets` of the export. If it is there, the conversion did not read it: re-run the conversion with it in scope.
2. **Not in the source?** Ask the user to export it, with the value file for the target environment (`SSC-FDM-DS0014`).
3. **Cannot be exported?** Fill the values by hand under `vars:` and say where they came from.

## Fix Patterns

### Pattern 1: Add the set and re-convert (preferred)

Add the parameter set export to the source folder and convert again. `vars:` then has real values, and the sequence graph's `CONFIG` too.

### Pattern 2: Fill the values by hand

```yaml
# dbt_project.yml (after)
vars:
  FlyDocs_ParameterSet.pIntermediateDatasetDir: ''
  FlyDocs_ParameterSet.pBatchSize: '1000'
```

Take values from the DataStage environment. Remove an entry nothing reads. Do not copy encrypted values (`{iisenc}`).

## Key Points

- This FDM does **not** break compilation. The risk is a run with empty values.
- Fix it once for the project, not once per job.
- Do **NOT** mark the element done until the parameters its models use have values (`SSC-FDM-DS0006`).
