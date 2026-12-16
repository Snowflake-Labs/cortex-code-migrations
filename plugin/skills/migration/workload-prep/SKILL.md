---
name: workload-prep
description: Once the user continues into migration setup, make sure no in-scope object depends on a missing or out-of-scope one before the migration walk. Fix what the project's sources prove, and ask the user about the rest (provide the missing object, out of scope, another object, or dropping a call). Triggers: workload prep, prepWorkload, missing dependencies, resolve missing objects.
license: Proprietary. See License-Skills for complete terms
---

# Workload prep

The setup machine routes here once the user has chosen to continue into
migration setup, after git and before the sandbox profile. The goal: **no
in-scope object depends on a missing object, or on one out of scope.**
Otherwise the walk later stops on each of them, one object at a time.

`progress_setup()` moves past this step only when none is left. Its
`missing_dependencies` is the list: each missing id, its name with its
`database` (and, read through a linked server, its `server`), whether the
registry holds a stub for it, and the in-scope objects that use it, each with
its own `database`. An entry with `outOfScope: true` is an object taken out of
scope, with a missing object behind it, that in-scope objects still use: they
would wait on it for good. (An out-of-scope object with nothing missing behind
it is not listed: the walk lets its callers through when Snowflake already has
it.) An entry with `unresolved: true` is a missing edge the code unit registry
records on a step of its caller (`part`: the step's name and type, with
`relationTypes`) but resolves to no object, so it has no name of its own: an
SSIS Execute Package task whose child package was not delivered, or a procedure
an Execute SQL task runs that SnowConvert could not place. On an ETL step only
what it executes is listed: the tables a data flow or an Informatica source,
target or lookup reads or writes are not, since the walk does not wait on them.
That list is the whole job. A stub that nothing in scope needs is not on it.

## Work through the list

Read how each caller uses the missing object (`files.source`, the converted
SQL), then:

- **Not an object** — a table variable or a CTE the caller defines itself
  (dynamic SQL included): remove that edge from the caller. A `#temp` table's
  stub never reaches the list; the walk does not wait on it either.
- **Another spelling of a unit that exists** (brackets, quotes, case, trailing
  spaces, default schema, catalog tokens) in the same database, with exactly one match: point
  the edge at that unit. It is the same object, so this needs no yes.
- **DDL in the project but no unit** (look under `source/` for its `CREATE`,
  `unknown_type/` folders included, before calling it missing): register that
  file (`../register-code-units/add-code-units/SKILL.md`, Steps 2–3), then
  re-convert (below).
- **Out of scope, its callers left in scope** — a cascade that stopped short.
  If the user already agreed to take it out along with what depends on it,
  take those callers out too; otherwise ask: bring it back into scope
  (`update_registry(field="inScope", status="true", objects="<id>")`, which
  puts its missing object back on the list), or take its callers out with it.
- **Unresolved** (`unresolved: true`) — read the step `part.name` in the
  caller's source (`files.source`, the `.dtsx`) to name what it runs: the
  child package's path or the procedure. Tell the user
  that name and the step. The registry links it to nothing, so never point it
  at a unit or remove it by guess: ask the user to provide that file (then
  re-convert, below; adding it links the step to it), or take the caller out
  of scope. When the package shows the step names no delivered object (a name
  built from a variable or expression, a platform object such as an `msdb`
  procedure), also offer
  keeping the package and dropping that edge, with the user's yes.
- **Anything else** — ask the user.

A name lives where the source database looks it up: in the entry's
`database`, or its caller's when it has none (spelled any way: brackets, case,
catalog tokens). A unit of the same name in another database is another
object, and so is any unit for an entry with a `server`: neither is a
spelling.

A placeholder database (`defaultdb`, `database_unspecified`) holds the files
the import could not place, so a unit there may be the object a name in
another database points to, or a same-named object from elsewhere: the project
can't tell. Never link one unasked or recommend it. Ask about those names on
their own, only where exactly one placeholder unit has the same schema and
name, each with that unit's file: the user knows their delivery.

Make the first three fixes before you ask, even when an answer might make
some of them moot: they need no yes, so they are never an option on the card.

Edit an edge by rewriting the caller's list. Read it with `query_registry`
(fields `id,dependencies`), then write it back with every other entry kept as
read:

```
update_registry(field="dependencies.dependsOn", objects="<caller id>",
                depends_on='<the array>')
```

An SSIS package keeps its edges on its steps, so an edge on a step (an
entry's `part`, or a caller whose own list does not hold it) is edited in its
`parts`: read the package with fields `id,parts`, then write the whole array
back with every step as read, changing only that step's
`dependencies.dependsOn`:

```
update_registry(field="parts", objects="<package id>", value=<the parts array>)
```

Write a few callers at a time: one call per caller, at most three in a reply.
Each call rewrites a whole list, so ten in one go take a minute or more to
write with nothing on screen, and the app takes that silence for a stalled
session and restarts it before the call runs.

Take objects out of scope with
`update_registry(field="inScope", status="false", objects="<ids>")`. Out of
scope goes up the chain: everything in scope that depends on the object,
transitively, goes too. `update_registry` changes only the ids you pass, so
pass the whole chain, found from the units' `dependencies.dependsOn` and each
of their `parts[].dependencies.dependsOn` (an SSIS package keeps every edge on
its steps), not `requiredBy`, which can lag behind it. Whatever you miss comes back on the
list as `outOfScope`.

## Talk to the user

Before the card, tell the user what you fixed and why, then what is left: for
each group, the names (over ten, the first ten and the count), what uses them,
and why the sources can't settle it. Count from the registry, not from a
summary. Write it as your reply's text, before the `ask_user_question` call:
what you draft in your thinking never reaches the user.

Then ask about what is left, one question per kind of case. Names in a
database the project doesn't hold never share a question with names in one it
holds. Each question's own text starts with its count and the first ten names,
each with its database ("42 tables in Ledger (Ledger.dbo.Orders, …, and 32 more)
are used by 75 objects"): the card is what the user reads when it comes up.
Usually the choices are:

- take it out of scope, along with what depends on it;
- provide the source: the user adds files, you re-convert;
- use another object instead;
- keep the caller and drop the call.

Never offer a stub, mock or placeholder object for a missing object: the
user provides the real one, or its callers change as above.

Each option covers exactly the objects it names and says what it changes,
counted: "22 objects leave scope: 11 views, 8 procedures, 3 functions". A
caller with a different likely answer (its call is dead code, so it could stay
without it) gets its own question, not a place inside another option. Never
fold a judgment call (another object, dropping a call) into an option
with other changes.

Recommend what the evidence supports, and say why. When the evidence doesn't
settle it, recommend nothing and say what would. Never recommend providing the
source: whether more files exist is the user's knowledge, not the
project's. The source platform's own
objects (SQL Server's `sys.*` views, `master` and `msdb` procedures such as
`xp_cmdshell`) are never part of a delivery: recommend keeping their callers
and dropping only that link. A name in a database the
project doesn't hold, or read over a database link or from another server, is
its own question, with nothing recommended: an object of the same name
elsewhere is another object, and taking the callers out of scope is one of its
options.

Rules:

- Work only from the sources in the project. Do not extract from the source
  connection; more source is the user's call.
- Do not edit `files.source` or anything under `source/`.
- Only with the user's yes: pointing an edge at a different object, dropping
  a reference to a real object, taking anything out of scope.
- Never write, import or mark a stub, mock or placeholder object for a
  missing object, in prep or for the walkers.
- Tell the user every change you made.
- Do prep yourself, with no sub-agents: only you can ask the user, and only
  your messages reach the chat.

## Re-convert (when the user adds files)

1. Follow `../register-code-units/add-code-units/SKILL.md` Steps 2–3 for each
   path (`split_code`, then `scai code add -i <path> --json`). Do not re-ask
   how they want to register code.
2. Run `scai code convert` with the same settings and flags as
   `../convert/SKILL.md` Step 4, without `--overwrite-working-directory`, so
   only the new units convert.
3. `scai code add` recomputes every unit's dependencies, so check the list
   again: earlier edge fixes may need redoing.

## Finish

After any change, refresh the migration plan (waves), because waves read
`dependsOn`. Do not regenerate the assessment report: it stays as setup wrote it.
Execution waves and the business plan are separate; refresh them in this order:

- **Execution waves (every planning mode):** run `scai assessment waves --json`.
  This assigns `planning.wave` and `planning.waveRank`, including newly supplied
  dependencies. Reuse the original execution command's options (`--min-size`,
  `--max-size`, repeated `--prioritize`, `--no-category-waves`). On resume,
  recover them from `metadata.parameters` in the latest
  `assessment/waves_analysis_*.json`: `minSize`, `maxSize`, `prioritizePatterns`
  and `categoryWavesEnabled` (false means `--no-category-waves`). If there was
  no execution-wave analysis, use the command's defaults. Keep the assessment's
  planning mode; assigning execution waves does not replace its business plan.
- **Business use cases (default):** after execution waves succeed, run
  `scai assessment waves plan --json`.
  If the plan used `--use-case`, `--object` or `--wave-size`, pass those options
  again with the same selected ids and order. On resume, recover the use-case
  and object ids from the existing
  `artifacts/assessment/waves/wave-plan.json` seeds in wave order, before
  overwriting it. This refreshes the business-plan artifact; it does not write
  registry execution waves. Check that newly supplied dependencies have
  execution wave assignments and that their callers follow them. If a
  selected seed is no longer deployable, report it; do not silently replace
  the user's choice.
- **Size-based:** the execution-wave command above is the complete refresh;
  no business-plan command is needed. A leftover size-wave artifact does not
  establish the chosen planning mode. Never replace the default business plan
  with size-based planning during prep.

When nothing is left, tell the user what changed, in your reply's text,
*before* the last `progress_setup()`: as soon as it returns, the app can put up
the next setup card and cut off anything said after it. Then call
`progress_setup()`. If it still names `prepWorkload`, go back to the list; otherwise continue as
`../setup/SKILL.md` describes.
