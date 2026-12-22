#!/usr/bin/env python3
"""The target datastores an ODI export declares, for the integrity gate's SINKS check.

Kept out of integrity_gate.py, which reads no source document itself: the gate imports this module
only for ODI, whose sink writes cannot be checked against the models without the export's targets.
"""
from __future__ import annotations

import schema_map
from identifier_identity import identifier_identity
from identify import Identification, load_table


def document_targets(source: str, table_path: str) -> list[tuple[str, str]]:
    """Read ODI target datastores directly from the export, without invoking the emitter."""
    if not source or not table_path:
        raise ValueError("ODI sink coverage needs --source and --table")
    platform_table = load_table(table_path)
    schema_spec = schema_map.spec(platform_table)
    if not schema_spec:
        raise ValueError("ODI platform table has no datastore schema-map specification")
    attribute = schema_spec["qualified_name_attr"]
    schemas = schema_map.load(platform_table, source)
    identified = Identification(platform_table, source)
    targets = set()
    logical_targets = {}
    for element in identified.elements.values():
        if element.kind_raw != "DATASTORE" or element.role not in ("TARGET", "TRANSFORMATION"):
            continue
        qualifier, _, table = element.table_attrs.get(attribute, "").rpartition(".")
        if not table or not qualifier:
            raise ValueError(f"cannot identify the datastore for ODI target {element.instance_name}")
        schema = identifier_identity(schemas.get(qualifier.strip('[]`"'), ""))
        logical_targets.setdefault(table.upper(), {})[qualifier.upper()] = schema
        targets.add((schema, table.upper()))
    for table, qualifiers in logical_targets.items():
        if len(qualifiers) > 1 and not all(qualifiers.values()):
            raise ValueError(f"ODI target {table} has multiple logical qualifiers without a complete schema map")
    return sorted(targets)
