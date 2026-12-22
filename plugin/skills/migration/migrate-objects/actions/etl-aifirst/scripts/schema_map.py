#!/usr/bin/env python3
"""The physical schema each logical qualifier of a document maps to, when its platform declares one.

A platform whose export names tables only by a logical qualifier (ODI: `MODEL.DATASTORE`) declares
`structure.schema_map` in its table: the suffix of a JSON object beside the document, keyed by
qualifier. The user states it; registration copies it with the document. A platform that declares
none reads no map, so its output is unchanged.

Usage:
  schema_map.py --table <platform table> --source <document>

Prints {"file": <map path>, "qualifiers": [...], "missing": [...]}: the qualifiers the document
uses and those the map does not state yet. Prints {} when the platform declares no map.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from identify import Identification, load_table

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET


def spec(table: dict) -> dict | None:
    """Return the platform table's `structure.schema_map` specification, or None when it declares none."""
    return (table.get("structure") or {}).get("schema_map")


def map_path(table: dict, document: str) -> Path | None:
    """Return the schema map file beside *document*, or None when the platform declares no map."""
    s = spec(table)
    return Path(str(document) + s["file_suffix"]) if s else None


def load(table: dict, document: str) -> dict[str, str]:
    """Return the qualifier-to-schema map stated beside *document*; empty when there is none."""
    path = map_path(table, document)
    return json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else {}


def qualifiers(table: dict, root: ET.Element) -> list[str]:
    """The logical qualifiers the parsed document's qualified names use, sorted."""
    attr = spec(table)["qualified_name_attr"]
    found = {name.rpartition(".")[0].strip("[]`\"") for n in root.iter() if (name := n.get(attr))}
    return sorted(q for q in found if q)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry: print the map file and the qualifiers it is missing; return the exit status."""
    parser = argparse.ArgumentParser(prog="schema_map.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--table", required=True)
    parser.add_argument("--source", required=True)
    args = parser.parse_args(argv)

    table = load_table(args.table)
    if spec(table) is None:
        print("{}")
        return 0
    used = qualifiers(table, Identification(table, args.source).root)
    stated = load(table, args.source)
    json.dump({"file": str(map_path(table, args.source)), "qualifiers": used,
               "missing": [q for q in used if not stated.get(q)]}, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
