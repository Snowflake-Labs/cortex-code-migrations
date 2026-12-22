#!/usr/bin/env python3
"""Emit `models/sources.yml` for an emitted dbt project.

WHY THIS EXISTS. Measured, not assumed: `dbt parse` on an emitted tree fails with exactly one
error --

    error: dbt1005: Source 'raw.CUSTOMER' not found in project. Searched for 'CUSTOMER'
      --> models/staging/stg_raw__read_customer.sql:12:4

-- and nothing else. The project config, the profiles, every other model and every `ref()`
parse clean. So the whole tree was one missing declaration away from parsing, and every
"emitted N models" figure this project has reported was measuring EMISSION, not runnability.
That distinction was invisible until a parser was actually run.

The engine's own output does emit `models/sources.yml`; the AI-first chain did not.

WHY IT SCANS THE MODELS RATHER THAN THE IR. The declaration has to agree with what the SQL
references, and the SQL is the ground truth for that -- some of it is engine-rendered, some
model-authored at tier 3, and a source name can enter from either. Deriving the list from the
IR instead would let the two disagree, which is the failure this whole project keeps finding:
two artifacts that each look right and do not match. Scanning the emitted `source()` calls
makes disagreement structurally impossible.

Schema and database are NOT invented. The schema is written only when the source document
itself qualifies the table (`FROM dbo.Tasks`) and every qualified mention agrees; otherwise it
is omitted and dbt falls back to the source's `name`. When the schema is known, the database is
the `YOUR_DB` placeholder the native ETL output also writes: `scai code deploy` rewrites it to
the deploy target, so no destination is asserted here. A document that qualifies its tables only
with a logical name (ODI's model code) gets its schema from the map its platform table declares
(`structure.schema_map`, read by schema_map.py) -- the map is the user's decision, never a guess.
When the IR is given, that schema is the one the IR's source element for the table carries: the
emitter mapped it from that element's own qualifier. A document can name the same table as source
and as target under two qualifiers (ODI: CAL_B.T read, CAL_B_TGT.T written), and
a text search for `<qualifier>.T` finds both and so states nothing.

Usage:  emit_sources_yml.py <project-root> [<source-document> [<platform-table> [<ir>]]]
Exit:   0 wrote or nothing to do; 1 could not write
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import schema_map as schema_maps
from identifier_identity import identifier_identity
from identify import load_table

# `{{ source('raw', 'CUSTOMER') }}` in either quote style, whitespace-tolerant.
SOURCE_CALL = re.compile(
    r"""\{\{\s*source\s*\(\s*(['"])(?P<src>[^'"]+)\1\s*,\s*(['"])(?P<tbl>[^'"]+)\3\s*\)\s*\}\}"""
)


PLACEHOLDER_DATABASE = "YOUR_DB"
# A schema identity Snowflake reads back unchanged when written bare (it folds unquoted names to upper).
BARE_IDENTIFIER = re.compile(r"[A-Z_][A-Z0-9_$]*")


def stated_schema(document_text: str, table: str) -> str | None:
    """The schema the document qualifies `table` with, or None when absent or ambiguous."""
    qualified = re.compile(
        r"(?<![\w.\[\"])\[?\"?(?P<schema>[A-Za-z_][\w$]*)\"?\]?\s*\.\s*\[?\"?"
        + re.escape(table)
        + r"\"?\]?(?![\w$])",
        re.IGNORECASE,
    )
    schemas = {m.group("schema").casefold() for m in qualified.finditer(document_text)}
    if len(schemas) != 1:
        return None
    return schemas.pop()


def mapped_schema(document_text: str, table: str, schema_map: dict[str, str]) -> str | None:
    """The schema the platform's schema map gives the document's qualifier of `table`, or None.

    For a document that qualifies tables with a logical name (ODI's model code) whose physical
    schema lives outside it. Each map key is searched as written, so a qualifier inside markup
    (an XML CDATA section) is found. One distinct mapped schema or nothing.
    """
    schemas = {schema for key, schema in schema_map.items()
               if re.search(r"(?<![\w$])" + re.escape(key) + r"\s*\.\s*\[?\"?" + re.escape(table)
                            + r"\"?\]?(?![\w$])", document_text, re.IGNORECASE)}
    return schemas.pop() if len(schemas) == 1 else None


def schema_spelling(name: str | None) -> str | None:
    """The one spelling of *name*'s schema identity (`identifier_identity`), so equal identities compare
    equal as strings: bare when Snowflake folds the identity to itself, else double-quoted in its exact
    case, a `"` in it doubled. `"UPPER"` and `upper` both read `UPPER`; `"lower"` stays `"lower"`. None when unstated."""
    identity = identifier_identity(name)
    if not identity:
        return None
    return identity if BARE_IDENTIFIER.fullmatch(identity) else '"' + identity.replace('"', '""') + '"'


def ir_source_schema(ir: dict, table: str) -> str | None:
    """The schema the IR's source elements reading `table` carry, or None when absent or ambiguous.

    Only source-role nodes: a target that writes a table of the same name under another schema is
    a different relation and says nothing about where the read comes from.
    """
    schemas = {el["SchemaName"] for n in ir.get("nodes", []) if n.get("type") == "source"
               and isinstance(el := n.get("element"), dict) and el.get("SchemaName")
               and str(el.get("TableName", "")).casefold() == table.casefold()}
    return schemas.pop() if len(schemas) == 1 else None


def odi_source_identities(ir: dict) -> dict[str, set[tuple[str, str]]]:
    """Physical identities keyed by the table alias used by the producer's raw source."""
    identities: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for node in ir.get("nodes", []):
        element = node.get("element")
        if not isinstance(element, dict) or element.get("$kind") != "SourceQualifier":
            continue
        if not (table := element.get("TableName")):
            continue
        alias = "".join(char.lower() if char.isalnum() else "_" for char in table).strip("_")
        if not alias or alias[0].isdigit():
            alias = "u_" + alias
        identities[alias].add(tuple(schema_spelling(element.get(field)) or ""
                                    for field in ("SchemaName", "Database")))
    return identities


def split_odi_raw(found: dict[str, set[str]], schema_of: dict[str, str | None]) -> dict[str, str]:
    """Moves for an ODI `raw` whose tables come from 2+ schemas: {table: new source name}.

    One dbt source has one schema, compared by identity (`schema_spelling`: `"UPPER"` is `UPPER`, `"lower"`
    is not `LOWER`). The largest schema group keeps `raw` (ties: the spelling that sorts first); every
    other group becomes `raw__<lower-cased identity>`, suffixed `_2`, `_3`... on collision, so two
    identities that differ only in case still get two source names.
    Unknown-schema tables keep a schema-less `raw`, so every known group moves out of it,
    even when there is only one.
    """
    groups: dict[str, list[str]] = defaultdict(list)
    for table in sorted(found.get("raw", ())):
        if schema := schema_spelling(schema_of.get(table)):
            groups[schema].append(table)
    unknown = any(not schema_spelling(schema_of.get(t)) for t in found["raw"])
    if not groups or (len(groups) == 1 and not unknown):
        return {}
    order = sorted(groups, key=lambda schema: (-len(groups[schema]), schema))
    keeper = None if unknown else order[0]
    taken, moves = set(found), {}
    for schema in order:
        if schema == keeper:
            continue
        base = "raw__" + re.sub(r"[^a-z0-9_]", "_", identifier_identity(schema).lower())
        name, n = base, 1
        while name in taken:
            n += 1
            name = f"{base}_{n}"
        taken.add(name)
        moves.update(dict.fromkeys(groups[schema], name))
    return moves


def schema_lines(spelling: str) -> list[str]:
    """The sources.yml lines placing a source in the schema *spelling* (`schema_spelling`) names.

    A bare spelling is written as is, as before. A quoted one (a lower- or mixed-case name, or one
    with characters an unquoted name cannot hold) is written as a YAML string of its exact case with
    `quoting: schema: true`, so dbt renders it double-quoted and Snowflake reads that schema.
    """
    if BARE_IDENTIFIER.fullmatch(spelling):
        return [f"    schema: {spelling}", f"    database: {PLACEHOLDER_DATABASE}"]
    return [f"    schema: {json.dumps(identifier_identity(spelling))}", f"    database: {PLACEHOLDER_DATABASE}",
            "    quoting:", "      schema: true"]


def rewrite_source_calls(models: Path, moves: dict[str, str]) -> None:
    """Rewrite `source('raw', T)` calls in every model under *models* to the source *moves* names for T."""
    def swap(m: re.Match) -> str:
        new = moves.get(m.group("tbl")) if m.group("src") == "raw" else None
        return m.group(0) if new is None else f"{{{{ source('{new}', '{m.group('tbl')}') }}}}"
    for sql in sorted(models.rglob("*.sql")):
        text = sql.read_text(encoding="utf-8", errors="replace")
        if (updated := SOURCE_CALL.sub(swap, text)) != text:
            sql.write_text(updated, encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3, 4, 5):
        print("usage: emit_sources_yml.py <project-root> "
              "[<source-document> [<platform-table> [<ir>]]]", file=sys.stderr)
        return 1
    root = Path(argv[1])
    document_text = ""
    schema_map: dict[str, str] = {}
    ir: dict = {}
    if len(argv) == 5 and Path(argv[4]).is_file():
        ir = json.loads(Path(argv[4]).read_text(encoding="utf-8"))
    platform = None
    if len(argv) >= 4 and Path(argv[3]).is_file():
        platform = load_table(argv[3])
    if len(argv) >= 3 and Path(argv[2]).is_file():
        document_text = Path(argv[2]).read_text(encoding="utf-8", errors="replace")
        if platform is not None:
            schema_map = schema_maps.load(platform, argv[2])
    models = root / "models"
    if not models.is_dir():
        print(f"   sources.yml: no models/ under {root} — nothing to do")
        return 0

    found: dict[str, set[str]] = defaultdict(set)
    for sql in sorted(models.rglob("*.sql")):
        for m in SOURCE_CALL.finditer(sql.read_text(encoding="utf-8", errors="replace")):
            found[m.group("src")].add(m.group("tbl"))

    if not found:
        print("   sources.yml: no source() calls in any model — nothing to declare")
        return 0

    odi_identities = odi_source_identities(ir) if (platform or {}).get("platform") == "odi" else {}
    # A rerun finds the raw__<schema> sources an earlier run split out; they resolve the same way.
    raw_family = sorted(src for src in found if src == "raw" or src.startswith("raw__"))
    odi_schemas = {}
    for src, table in ((src, t) for src in raw_family for t in sorted(found[src])):
        identities = odi_identities.get(table.casefold(), set())
        if len(identities) > 1:
            print(f"Ambiguous ODI source {src}.{table}: schema/database {sorted(identities)} "
                  "share one dbt source name.", file=sys.stderr)
            return 1
        if identities:
            (schema, _), = identities
            odi_schemas[table] = schema

    out = models / "sources.yml"
    if out.exists() and "SSC-AI-FIRST-GENERATED" not in out.read_text(encoding="utf-8"):
        # Never clobber a declaration the engine wrote. If the engine starts emitting one,
        # this stage must become a no-op rather than a silent overwrite.
        print(f"   sources.yml: {out.name} already exists and is not ours — left untouched")
        return 0

    moves: dict[str, str] = {}
    if odi_schemas and "raw" in found:
        moves = split_odi_raw(found, {t: odi_schemas.get(t) or mapped_schema(document_text, t, schema_map)
                                      or stated_schema(document_text, t) for t in found["raw"]})
    if moves:
        rewrite_source_calls(models, moves)
        for table, name in moves.items():
            found["raw"].discard(table)
            found[name].add(table)
        if not found["raw"]:
            del found["raw"]

    lines = [
        "# SSC-AI-FIRST-GENERATED — declares the sources the emitted models actually reference.",
        "# Derived by scanning source() calls in models/, so it cannot disagree with the SQL.",
        "# schema is written only when the source document qualifies every table of a source",
        "# the same way; database is then the YOUR_DB placeholder scai code deploy rewrites.",
        "version: 2",
        "sources:",
    ]
    for src in sorted(found):
        tables = sorted(found[src])
        if (src in raw_family or src in moves.values()) and odi_schemas:
            schemas = {odi_schemas.get(table) or mapped_schema(document_text, table, schema_map)
                       or stated_schema(document_text, table) for table in tables}
        else:
            schemas = {stated_schema(document_text, table) for table in tables}
            if (len(schemas) != 1 or schemas == {None}) and schema_map:
                schemas = {ir_source_schema(ir, table) or mapped_schema(document_text, table, schema_map)
                           for table in tables}
        # One identity, not one spelling: `"UPPER"` and `UPPER` are the same schema, `"lower"` is not `LOWER`.
        schemas = {schema_spelling(schema) for schema in schemas}
        schema = schemas.pop() if len(schemas) == 1 else None
        lines.append(f"  - name: {src}")
        if schema:
            lines.extend(schema_lines(schema))
        lines.append("    tables:")
        for tbl in tables:
            lines.append(f"      - name: {tbl}")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    total = sum(len(v) for v in found.values())
    print(f"   sources.yml: declared {total} table(s) across {len(found)} source(s) -> "
          f"{out.relative_to(root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
