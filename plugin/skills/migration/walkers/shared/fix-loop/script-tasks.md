# SSC-EWI-SSIS0004 — Script Tasks (SSIS source)

SnowConvert cannot translate an SSIS Script Task (C# or VB.NET), or a few other
control-flow elements. For each it writes a `!!!RESOLVE EWI!!! /*** SSC-EWI-SSIS0004`
marker, the original DTSX as comments, and a `NULL;`. The marker fails deploy.
Never comment it out: the package would run on as if the script had succeeded.

```
SCRIPT = uv run --project <dir> python <dir>/scripts/script_tasks.py
<dir>  = <pluginDir>/skills/migration/migrate-objects/etl-flow-validate/resolve-scripts
```

Every call takes `--project-dir <projectDir> --unit-id <objectId>`.

## 1. Inventory

`$SCRIPT inventory`. One entry per open block: task path, type, language,
`classification`, signals, the variables it reads and writes, `scope`, and the
`Main()` body. Leave `inactive_parts` alone: SnowConvert already commented
out their container. A non-empty `unlocated_parts` (the registry names a block
the file lacks) is not yours to fix: escalate with it.

## 2. Decide each block

| Class | Action |
|---|---|
| `disabled` (never runs in SSIS) | `remove` |
| `notification` (only mail or a log) | `eliminate` |
| `external` (HTTP, file share, connection, Excel, process, or not a Script Task) | `raise` |
| `variables_only` | `replace` with Snowflake Scripting, or `raise` |

You may move a block to a stricter action, never a looser one. Never guess what
the script means: when unsure, `raise`.

A `replace` translates `Main()` into statements that run in place of the block:

- Write `Dts.Variables["User::X"].Value = expr;` →
  `CALL public.UpdateControlVariable('User_X', '<scope>', TO_VARIANT(<expr>));`
  (`::` → `_`, `<scope>` from the inventory).
- Read: the variable the task body already declares (`:User_X`), or
  `public.GetControlVariableUDF('User_X', '<scope>')`.
- `DateTime.Now` → `CURRENT_TIMESTAMP()`, string `+` → `||`, ternary → `IFF`,
  `if` → `IF … END IF;`.
- `Dts.TaskResult = (int)ScriptResults.Failure` on a path → `RAISE` on that path.

Give each `replace` a one-line `summary`.

## 3. Apply, then check

Write `<projectDir>/<files.artifacts>/script-tasks/plan.json`:

```json
{ "decisions": [
  { "block": "Package\\Set Status", "action": "replace", "summary": "sets User::ScriptStatus to OK",
    "sql": "CALL public.UpdateControlVariable('User_ScriptStatus', 'Package', TO_VARIANT('OK'));" },
  { "block": "Package\\Call API", "action": "raise" }
] }
```

`$SCRIPT apply --plan <plan.json>` writes everything or nothing. Exit 4 names
what it refused (a missing decision, a looser action, a dropped variable write,
a changed task tag or `CREATE`): fix the plan and apply again. Never edit the
blocks by hand.

`$SCRIPT check` must exit 0 before you push. Not 0 after a fixed plan: escalate
with its output.

## 4. Push

`walk_run(op="deploy")`, as etl.md says. Then:

- No `raise` in the plan: `walk(action="done")`. The machine retries deploy.
- Any `raise`: the block now fails its task by name (`ssis0004_not_migrated`,
  `SSC-EWI-SSIS0004: <block> needs manual migration`), so the package cannot pass
  as if it ran. It still needs a person: `walk(action="escalate", cause="sql")`
  naming each raised task path and its signals, with asks offering
  `migrate by hand` and `accept the raise`. Never `walk done` it yourself.

`guidance:` that accepts the raise: `walk(action="done")`. A later failure
that carries `ssis0004_not_migrated` is that raise firing, not a new defect:
never edit the raise away. Without such guidance, escalate as above; with it,
escalate with asks offering `unvalidated`, a person's call you never make.
