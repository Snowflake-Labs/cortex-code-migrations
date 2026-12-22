#!/usr/bin/env python3
"""Emit CUR write edges from the producer's `sink_writes.json`.

For a platform whose table sets `sink_writes_from_producer`: the producer states every target it
writes, with the table and the write mode, so this needs no document parser of its own. The verbs
per mode are the ones hop_write_deps.py records for the Hop transform that writes that way.

  append, replace, replace_if_rows  INSERT
  upsert, merge                     INSERT + UPDATE
  insert_only, combination          INSERT + MERGE
  update_only                       UPDATE
  delete                            DELETE
  synchronize                       INSERT + UPDATE + DELETE
  scd2                              INSERT + UPDATE
  none                              (no edge: the writer changes no row; ODI only)

Usage:
  sink_write_deps.py --sink-writes <unit>/sink_writes.json

Prints a JSON array to stdout, one edge per (schema, table) with the union of its verbs:
  [{"schema": "ODI_TGT", "table": "emp_salary_tgt", "relationTypes": ["INSERT"],
    "transform": "EMP_SALARY_TGT", "mode": "replace"}]
`schema` is the one the producer states for the target ("" when it states none); the same table
name under two schemas is two tables and two edges. `transform` and `mode` are the table's first writer. A table with more than one writer also lists
every writer, in file order, under `writers` ([{"transform", "mode"}]).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from identifier_identity import identifier_identity

_VERBS = {
    "append": ["INSERT"],
    "replace": ["INSERT"],
    "replace_if_rows": ["INSERT"],
    "upsert": ["INSERT", "UPDATE"],
    "merge": ["INSERT", "UPDATE"],
    "insert_only": ["INSERT", "MERGE"],
    "combination": ["INSERT", "MERGE"],
    "update_only": ["UPDATE"],
    "delete": ["DELETE"],
    "synchronize": ["INSERT", "UPDATE", "DELETE"],
    "scd2": ["INSERT", "UPDATE"],
    "none": [],
}
_VERB_ORDER = ("INSERT", "UPDATE", "DELETE", "MERGE")


def write_targets(sink_writes: Path | str) -> list[dict[str, object]]:
    """One edge per (schema, table), in file order. A mode with no known verbs raises: never guessed."""
    by_table: dict[tuple[str, str], dict[str, object]] = {}
    for t in json.loads(Path(sink_writes).read_text(encoding="utf-8")).get("tables") or []:
        verbs = _VERBS[t["mode"]]
        if not verbs:
            continue
        schema = t.get("schema") or ""
        key = (identifier_identity(schema), t["table"].casefold())
        edge = by_table.get(key)
        if edge is None:
            by_table[key] = {"schema": schema, "table": t["table"], "relationTypes": list(verbs),
                             "transform": t["transform"], "mode": t["mode"]}
            continue
        merged = set(edge["relationTypes"]) | set(verbs)  # type: ignore[arg-type]
        edge["relationTypes"] = [v for v in _VERB_ORDER if v in merged]
        writers = edge.setdefault("writers", [{"transform": edge["transform"], "mode": edge["mode"]}])
        writers.append({"transform": t["transform"], "mode": t["mode"]})  # type: ignore[union-attr]
    return list(by_table.values())


def main(argv: list[str] | None = None) -> int:
    """Command-line entry: print the write edges of a sink_writes.json; return the exit status."""
    parser = argparse.ArgumentParser(prog="sink_write_deps.py",
                                     description="List the producer's stated table writes as write-deps "
                                                 "for update_registry(field=dependencies.dependsOn).")
    parser.add_argument("--sink-writes", required=True, help="the unit's sink_writes.json")
    args = parser.parse_args(argv)
    path = Path(args.sink_writes)
    if not path.is_file():
        print(f"error: not a file: {path}", file=sys.stderr)
        return 2
    try:
        targets = write_targets(path)
    except (ValueError, KeyError) as exc:
        print(f"error: {path}: {exc!r}", file=sys.stderr)
        return 2
    json.dump(targets, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
