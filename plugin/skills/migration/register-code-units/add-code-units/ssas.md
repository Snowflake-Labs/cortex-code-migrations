---
name: add-code-units-ssas
description: Register an SSAS Multidimensional project as one code unit. The SSAS variant of add-code-units - the cube metadata is a single compilation input, so there is no sc-tag splitting, ETL import, or `scai code add`. Triggers: add ssas cube, register ssas project, ssas code add, analysis services cube.
parent_skill: add-code-units
license: Proprietary. See License-Skills for complete terms
---

# Add Local Source Code: SSAS Multidimensional

Entered from `add-code-units/SKILL.md` when the user names an SSAS cube, or when the source
directory holds SSAS Multidimensional files. Replaces Steps 1 through 4 of the common path.

## Step 1: Locate the Project Root

**Do not ask where the SQL files are.** An SSAS project is not SQL. Look for, in order:

1. a `.dwproj` file (SQL Server Data Tools project),
2. a directory holding `.cube`, `.dim` and `.dsv` files,
3. a scripted `.xmla` file or an `.asdatabase` file.

The folder or file found *is* the source path. Use the project root, never a single `.dim`
or `.cube`. A partial project drops the data source view and breaks the conversion.

A **Tabular** model (`.bim`, compatibility level 1200 or higher) is a different model and is
not converted here. A scripted `.xmla` or an `.asdatabase` can hold either kind: it is
Multidimensional only when it contains `<Cube>` elements; TMSL JSON with a `"model"` object is Tabular. It stays a tracked extra (`customKind = ssasCube`, see
`setup/discover-extras/SKILL.md`). Tell the user and stop.

## Step 2: Register

A cube is compiled as one unit. Do **not** run `scai code add` for it: that command classifies
SQL, ETL and dbt files and does not know SSAS. Register through `register_units`:

```
register_units(
  custom_kind="ssas_multidimensional_cube",
  name="<cube name>",
  source_path="<path relative to the project root>",
  object_type="other",
  description="SSAS Multidimensional cube <cube name>; compiled to Snowflake views plus semantic view(s)."
)
```

`custom_kind` must be exactly `ssas_multidimensional_cube`: `main.json` routes on it. The
registry has no semantic-view object type, so `object_type` is `other`; routing reads the
custom kind, not the object type. Only register one unit per cube; if the database holds
several cubes, register each with its own name and give the converter `--cube` later.

`register_units` refuses an id it has already registered. If it does, the cube is registered;
continue with Step 3 using the existing id.

## Step 3: Complete Registration

`register_units` records the unit but does not complete its `registration` task, and the unit
only moves on once it does. Stamp it with the id `register_units` returned:

```
transition_status(status='advance', task='registration', outcome='completed',
                  where="id = '<unit id>'")
```

## Step 4: Hand Off

The unit now walks the `main` machine. `registration` sends it to `ssasOrchestrator`
(`ssas/SKILL.md`), not to `convert`. Tell the user:

> **SSAS cube registered.** I will convert it to Snowflake views and a semantic view next.
> Power BI, dbt and ETL files are optional and are not needed for this step.

Then rejoin `add-code-units/SKILL.md` Step 5 only for any other source code the user supplied.
