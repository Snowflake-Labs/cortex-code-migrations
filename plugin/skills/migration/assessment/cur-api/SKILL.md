---
name: cur-api
description: Reads the Code Unit Registry (CUR) of a converted project with `scai assessment api`, a read-only JSON API for finding units, how they depend on each other, their source, parts, conversion status and similar names. Use whenever an assessment task needs facts about what the code contains and how it connects, including finding business use cases.
parent_skill: assessment
license: Proprietary. See License-Skills for complete terms
---

# CUR API

The CUR is the graph of everything the converter found in a project: tables, views, procedures,
macros, scripts, ETL workflows and mappings, BI reports, and the objects they reference that the
project does not hold. `scai assessment api` answers questions about it as JSON. It returns facts.
It knows nothing about use cases, waves or what is worth migrating: you decide that.

It is a hidden command group. It is read-only and writes nothing, to the registry or anywhere else.
Run it from the project directory, which must hold a converted project.

```bash
scai assessment api describe        # every command, filter, field and cap, generated from the parser
scai assessment api units --object-type table --writers 1: --readers :0 --count-only
scai assessment api batch --file queries.json
```

Run `describe` first when in doubt: it is the authority on arguments and accepted values, and this
page only explains how to think about them.

## The model

**A unit** is one thing in the registry. Its default row:

| Field | Meaning |
|---|---|
| `id` | The only handle to use. Copy it from a result; never build or guess one |
| `name`, `database`, `schema` | The canonical name split into parts. Any part can be null |
| `kind` | `databaseObject`, `script`, `etl`, `parameterizedReference`, `custom` (a BI report) |
| `objectType` | `table`, `view`, `procedure`, `macro`, `mapping`, `workflow`, `function`, `schema`, `other`, and more (`describe` lists them) |
| `missing` | The project references it but does not hold it: a stub |
| `inScope` | The registry's migration-scope flag |
| `readers`, `writers` | How many units read it, how many write it |
| `reads`, `writes` | How many units it reads, how many it writes |
| `dependents` | How many units depend on it by any edge |

`kind` says what produced the unit, `objectType` what it is. A BTEQ file is `kind: script` with no
object type; a Teradata macro is `kind: databaseObject`, `objectType: macro`; an Informatica
workflow is `kind: etl`, `objectType: workflow`. A missing stub that nothing could classify has
`objectType: other`.

**An edge** `from -> to` means *from depends on to*. So:

- a process that writes a table: `process -> table`, type `write`;
- a view over a table: `view -> table`, type `read`;
- a workflow that runs a mapping: `workflow -> mapping`, type `read` or `call`;
- a procedure that executes another: type `call`.

A dependency that states no direction counts as `read`; `write` is always explicit.

Hence: the **readers** of a table are the sources of its incoming `read` edges, its **writers** the
sources of its incoming `write` edges; what a process **uses** is its outgoing `read` edges.
`edges --to ID` answers "what depends on this" and `edges --from ID` "what does this depend on".

## Commands

| Command | Use it to |
|---|---|
| `units` | Find units. Filters below combine with AND; a repeated value filter ORs within itself |
| `unit --id ID --include ...` | One unit in full: add `source-meta`, `findings`, `conversion`, `parts`, or `all` |
| `edges` | List edges; `--from`, `--to`, `--type read\|write\|call\|any` |
| `neighbors --id ID --direction up\|down --depth N` | Walk the graph. Every edge of the chosen types is followed, with no stop rule: a control table you walk through takes you everywhere |
| `parts --id ID` | The parts inside an SSIS package or Informatica workflow (tasks, sessions, mappings) and each part's edges |
| `source --id ID --from-line N --lines N` | A window of the unit's source text, at most 1000 lines |
| `stats --group-by kind\|type\|schema\|folder\|database` | Counts under the same filters as `units`, largest group first |
| `batch` | Many queries over one registry load |
| `describe` | This API as JSON |

### Filters for `units` and `stats`

| Filter | Meaning |
|---|---|
| `--kind`, `--object-type` | As above; repeat to allow several |
| `--database`, `--schema` | Canonical, case-insensitive, quotes and brackets ignored |
| `--name TEXT`, `--name-match exact\|contains\|prefix` | Match inside the canonical name; default `contains` |
| `--similar-to NAME`, `--min-similarity 0..1` | Rank by name similarity, best first. `CUSTOMER_DIM`, `DIM_CUSTOMER` and `CUSTOMER_DIM_BKP` land together. Default minimum 0.5 |
| `--missing`, `--present` | Stubs the project lacks, or units it holds |
| `--in-scope`, `--out-of-scope` | The scope flag |
| `--readers`, `--writers`, `--reads`, `--writes`, `--dependents` | Degree ranges `MIN:MAX`, inclusive, either side optional: `1:` at least one, `:0` none |
| `--converted success\|requireAttention\|pendingConversion` | Conversion status; missing stubs and BI units have none |
| `--finding temp_staging\|deprecated_legacy\|testing\|duplicate\|version_conflict` | An exclusion finding recorded on the unit |
| `--folder PATH` | Prefix of the unit's source path |
| `--fields a,b,c` | Keep only these fields |
| `--count-only` | Return just the total |
| `--offset`, `--limit` | Paging; default limit 50, cap 500 |

Lists are ordered by name, then id, so a page never moves between calls.

## The envelope

Every command prints one JSON object:

```json
{ "ok": true, "command": "units",
  "result": { "items": [], "total": 1234, "offset": 0, "limit": 50, "truncated": true, "nextOffset": 50 },
  "elapsedMs": 41 }
```

A failure has `ok: false` and `error: { code, message, hint }`. The hint lists the valid values. A bad
request never returns an empty list, so an empty `items` with `ok: true` means "nothing matches".
Always read `ok` first.

## Cost: use `batch`

Every call loads the registry. On a project of about 100,000 units that is about ten seconds, and the
cost is the same for one query or fifty. So:

- Never run a loop of one-shot calls. Put the queries in a file and use `batch`, up to 50 per call.
- A batch is a JSON array of `{ "id", "command", "args" }`. In `args`, use each argument's `jsonName`
  (`objectType`, `countOnly`, `similarTo`): `describe` lists them.
- The answer is `{ "results": { "<id>": <envelope> } }`. A failed query fails only itself.
- Do not page through everything (every unit, every edge) to compute something over the whole graph.
  About 100,000 units is 200 pages of 500 and 110,000 edges takes minutes. A whole-graph analysis
  belongs in a `scai assessment` command that reads the registry once, as
  `scai assessment use-cases discover` does for business use cases.
- Ask for `--count-only` first when you only need to know how many.
- Use `--fields` to trim rows when you page through a lot of them.

```json
[
  { "id": "written-unread", "command": "units",
    "args": { "objectType": ["table"], "writers": "1:", "readers": ":0", "countOnly": true } },
  { "id": "by-schema", "command": "stats", "args": { "groupBy": "schema", "kind": ["databaseObject"] } },
  { "id": "writers-of-t", "command": "edges", "args": { "to": "<id>", "type": "write" } }
]
```

## Recipes

| Question | Query |
|---|---|
| Tables or views nothing reads, that something feeds | `units --object-type table --object-type view --readers :0 --writers 1:` (views: `--reads 1:` instead of `--writers`) |
| Missing objects | `units --missing`, then `stats --missing --group-by schema` |
| What a process touches | `edges --from ID --type read`, `edges --from ID --type write` |
| What feeds an object | `edges --to ID --type write` for its writers, `neighbors --id ID --direction up --depth N` |
| Who is at the end of a flow | `neighbors --id ID --direction down --depth 50 --edge-types read` |
| An object by name | `units --name ORDERS --name-match exact`; for a close relative, `--similar-to ORDERS` |
| Everything in one subject area | `units --schema SALES`, `stats --group-by schema` for the list |
| What is inside a package | `parts --id ID` |
| What a script really does | `source --id ID` in windows; read it, do not infer from the name |
| What the converter could not handle | `units --converted requireAttention`, then `unit --id ID --include conversion` |

## Reading the registry honestly

The CUR is evidence, not truth. It is built by a deterministic converter and it has known gaps:

- **Qualified names are lost in ETL.** An ETL source file often says `SELECT * FROM TABLE1` with no
  database or schema, because the ETL platform supplied them at run time. The converter cannot match
  that to `DB.SCHEMA.TABLE1`, so it records a stub (often `objectType: other`, `missing: true`) while
  `DB.SCHEMA.TABLE1` and `DB.SCHEMA2.TABLE1` may both exist and be present. A missing stub can be a
  real gap or a reference that resolves to a unit you already have: compare names across `units
  --name`, then decide with evidence (see `business-use-cases`).
- **Parameterized names.** A `parameterizedReference` unit, or a name with `#DBNAME`, `${db}`,
  `<%x%>` or `&db`, names a run-time value. It cannot be resolved without the parameter.
- **A process with no edges, or only edges to missing stubs, is a symptom**, not a finding: the
  drop is probably incomplete or the converter could not read it.
- **Out-of-scope units are still in the graph.** Filter with `--in-scope` when scope matters.
- **Counts are the registry's.** `readers`, `writers` and `dependents` count recorded edges. Edges
  inferred between objects, schemas and databases are not recorded.
- **Containers.** Schema and database units exist as objects but are not data; leave them out of
  object questions (`--object-type` with the types you want).

## Rules

1. Never invent a unit id. Copy every id from a result.
2. Run from the project directory. Read `ok` before using `result`.
3. Prefer `batch`. Never poll the API in a loop of single calls.
4. This API does not write. If a fact is wrong in the registry, report it; do not work around it silently.
5. Report what you could not find as "not found", never as a guess. Say which query came back empty.
