#!/usr/bin/env python3
"""The columns of a target table that the mapping does not state, read from the project's table DDL.

An ODI mapping states the attributes it maps. A target table can have more columns, and an incremental
insert lists all of them, so a mart that omits one fails the deploy. Nothing in the
export names such a column; the customer's DDL does. The scai project keeps it under
`source/<database>/<schema>/table/<table>.sql`, and the driver is given the project root in
`AIFIRST_TESTBED_PROJECT`.

`annotate` states, on each IR target, the table columns the mapping leaves out as `UnstatedTableColumns`.
The producer reads that beside `OutputColumns` and selects each as a typed NULL. A column the database
fills itself (DEFAULT, IDENTITY, GENERATED, AUTOINCREMENT, or a virtual `AS (...)`) is never NULLed: a NULL
would overwrite its value, and dbt's INSERT cannot omit it, so it is listed as `DatabaseFilledColumns` and the
producer refuses the writer for repair. Opt-in with the same
table flag as the rest of the rule (`unmapped_target_columns_are_null`). Nothing is guessed: no DDL, two
candidate DDLs, or a DDL with no readable column list states nothing, and a note says which.
"""
from __future__ import annotations

import re
from pathlib import Path

from source_sql import _top_level

# A table constraint or index, by its shape: a column may be named PERIOD, KEY or INDEX. KEY/INDEX
# need a column list, so `KEY VARCHAR2(10)` (a type length) stays a column.
_NOT_A_COLUMN = re.compile(r"""(?ix)^(?:
    constraint\s+\S | primary\s+key\b | foreign\s+key\b | check\s*\( | period\s+for\b
  | unique\s*\( | unique\s+(?:key|index)\b | like\s+[A-Za-z_"\[]
  | (?:key|index)\s*\( | (?:key|index)\s+(?:[A-Za-z_][\w$#]*\s+)*\(\s*[A-Za-z_"\[]
)""")
_CREATE_TABLE = re.compile(r"(?is)\bcreate\b[^()]*?\btable\b[^(]*\(")
_COLUMN = re.compile(r'(?s)\s*(?:"([^"]+)"|([A-Za-z_][A-Za-z0-9_$#]*))\s+([A-Za-z_][A-Za-z0-9_]*)\s*(?:\(\s*(\d+)\s*(?:,\s*(-?\d+)\s*)?[^)]*\))?')
_QUOTED = re.compile(r"'(?:[^']|'')*'")
_NUMERIC = {"NUMBER", "NUMERIC", "DECIMAL", "INTEGER", "INT"}
# A clause after the type that makes the database fill the column when an INSERT omits it.
_FILLED = re.compile(r"(?i)\b(?:default|identity|generated|autoincrement|auto_increment)\b|\bas\s*\(")


def _without_comments(ddl: str) -> str:
    """`ddl` with each `--` and `/* */` comment replaced by a space; comment markers inside a quoted
    literal ('' escapes a quote) or a quoted identifier are text."""
    out, i, n = [], 0, len(ddl)
    while i < n:
        ch = ddl[i]
        if ch in "'\"":
            end = i + 1
            while end < n:
                if ddl[end] == ch:
                    if ch == "'" and ddl[end + 1:end + 2] == "'":
                        end += 2
                        continue
                    break
                end += 1
            out.append(ddl[i:end + 1])
            i = end + 1
        elif ddl.startswith("--", i):
            end = ddl.find("\n", i)
            out.append(" ")
            i = n if end < 0 else end
        elif ddl.startswith("/*", i):
            end = ddl.find("*/", i + 2)
            out.append(" ")
            i = n if end < 0 else end + 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def ddl_columns(ddl: str) -> list[dict]:
    """The columns of the first CREATE TABLE in `ddl`, as IR columns, or [] when they cannot all be read.

    A column the database fills itself carries `"DatabaseFilled": True`."""
    text = _without_comments(ddl or "")
    head = _CREATE_TABLE.search(text)
    if not head:
        return []
    start = head.end()
    depth, end, quote = 1, None, None
    for i in range(start, len(text)):
        ch = text[i]
        if quote:
            quote = None if ch == quote else quote
            continue
        if ch in "'\"":
            quote = ch
            continue
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth == 0:
            end = i
            break
    if end is None:
        return []
    body = text[start:end]
    commas = [i for i, ch in _top_level(body) if ch == ","]
    columns = []
    for a, b in zip([-1, *commas], [*commas, len(body)]):
        item = body[a + 1:b].strip()
        if not item or _NOT_A_COLUMN.match(item):
            continue
        m = _COLUMN.match(item)
        if not m:
            return []
        name, bare, base, precision, scale = m.groups()
        column = {"Name": name or bare, "DataType": base.upper()}
        if base.upper() in _NUMERIC and precision:
            column["Precision"] = int(precision)
            column["Scale"] = int(scale or 0)
        if _FILLED.search(_QUOTED.sub("''", item[m.end():])):
            column["DatabaseFilled"] = True
        columns.append(column)
    return columns


def _candidates(project: Path, table: str, schema: str | None) -> list[Path]:
    found = sorted(p for p in (project / "source").glob("**/table/*.sql") if p.stem.lower() == table.lower())
    if schema:
        return [p for p in found if p.parent.parent.name.lower() == schema.lower()]
    return found


def annotate(ir: dict, project_root: str | Path | None) -> list[str]:
    """Adds `UnstatedTableColumns` to each IR target whose table has DDL columns the mapping omits.

    Returns the notes to print, one per target it looked at that it could not or did state."""
    if ir.get("unmapped_target_columns_are_null") is not True or not project_root:
        return []
    project = Path(project_root)
    if not project.is_dir():
        return []
    notes = []
    for node in ir.get("nodes") or []:
        element = node.get("element") or {}
        if element.get("$kind") != "TargetTransformation" or not element.get("TableName"):
            continue
        table = str(element["TableName"]).split(".")[-1].strip('"')
        paths = _candidates(project, table, element.get("SchemaName"))
        if not paths:
            notes.append(f"{table}: no DDL for this table under {project}/source; its unstated columns are unknown")
            continue
        if len(paths) > 1:
            notes.append(f"{table}: more than one DDL matches ({', '.join(str(p.relative_to(project)) for p in paths)}); "
                         "not guessing between them")
            continue
        columns = ddl_columns(paths[0].read_text(encoding="utf-8", errors="replace"))
        if not columns:
            notes.append(f"{table}: {paths[0].relative_to(project)} has no column list that can be read")
            continue
        stated = {c.get("Name", "").lower() for c in element.get("OutputColumns") or []}
        omitted = [c for c in columns if c["Name"].lower() not in stated]
        filled = [c["Name"] for c in omitted if c.get("DatabaseFilled")]
        omitted = [c for c in omitted if not c.get("DatabaseFilled")]
        if filled:
            # dbt's incremental INSERT names every column of the existing table, so the producer refuses this writer.
            element["DatabaseFilledColumns"] = filled
            notes.append(f"{table}: the database fills these (DEFAULT, identity or generated), which dbt's INSERT "
                         f"cannot leave out; refused for repair: {', '.join(filled)}")
        if omitted:
            element["UnstatedTableColumns"] = omitted
            notes.append(f"{table}: {len(omitted)} column(s) in {paths[0].relative_to(project)} that the mapping "
                         f"does not state: {', '.join(c['Name'] for c in omitted)}")
    return notes
