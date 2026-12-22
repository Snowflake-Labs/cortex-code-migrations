"""Declare the sink columns the shipped models fill from the clock or at random (clock_columns.json).

Usage: python3 clock_postpass.py <output-root> [--table <platform-table.json> --doc <source document>]

Runs after the models are final (stage 3c1b). For every unit under <output-root>/ETL/<unit>/ that
carries sink_writes.json, each written table's model (the one whose dbt alias, else file stem, is the
table, and whose config(schema=) is the schema sink_writes.json states, when both state one) is traced column by column back through the models it refs. A column whose value is a bare
clock call (CURRENT_TIMESTAMP(), SYSDATE(), GETDATE(), LOCALTIMESTAMP, NOW(), CURRENT_DATE, possibly
cast) in the model that computes it is a clock column: the original pipeline and the converted one
run at different times, so the test seed excludes it from the comparison. The producer already
declares the stateful sinks' clock columns (SCD2 validity and audit dates); they are kept and merged.

A column whose value is a bare sequence draw (`<[schema.]sequence>.NEXTVAL`, possibly cast) is declared the
same way, and is also listed under the table's `sequence_columns`: the original and the converted run each
draw from their own sequence, so the numbers differ by construction and a compared key would always
mismatch. The seed leaves a `sequence_columns` column out of the comparison key, which a clock or random
column never is. Because that hides the column entirely, a conversion that invents a draw where the source
computed the key must not earn it: the column is declared only when the source confirms it, i.e. the
deterministic IR of --doc (built with --table, the model-authored sidecar left out) fills that column of
that same sink from a sequence draw. The same column name on another sink is not evidence. Without
--table / --doc, or with no such source column, it stays compared.

A column whose value is a bare random generator (UUID_STRING(), RANDOM(), UNIFORM(...), RANDSTR(...))
differs between any two runs the same way, but a conversion could also invent one where the source
computed a value. So it is declared only when the source document confirms it: the model that
computes it stands for a source element whose kind the platform table lists under
`runtime.nondeterministic_transforms` (Hop: RandomValue). Without --table / --doc, or with no such
element, the column stays compared.

Read on the emitted Snowflake SQL, so every AI-First platform gets the clock half; the random half
needs only the platform table's runtime list, the sequence half the source document's IR. Tracing is by column name through `<expr> AS <name>`
and bare `[alias.]<name>` projections; a column computed by anything else (CASE, arithmetic, a
function of the clock) is not declared. Each declared column is recorded with its reason under
`reasons` (`clock`, `sequence` or `nondeterministic: <element>`), which is for the reader. The seed reads
`columns` (excluded from the comparison) and `sequence_columns` (additionally never a comparison key).

Verdict line, always printed: `clock columns : <n> in <m> table(s)`. Exit 0 always.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import sys
from pathlib import Path

import cross_mapping_order as cmo  # the physical-table identity the ordering pass uses
from emit import Emitter
from identify import Identification
from source_sql import is_bare_sequence_draw, sequence_draws

PRUNE = {"target", "dbt_internal_packages", "dbt_packages", "logs"}
_CLOCK = r"(?:CURRENT_TIMESTAMP|LOCALTIMESTAMP|SYSTIMESTAMP|SYSDATE|GETDATE|NOW|CURRENT_DATE)"
_TYPE = r"[A-Za-z_][\w]*(?:\s*\(\s*\d+(?:\s*,\s*\d+)?\s*\))?"
CLOCK_EXPR = re.compile(
    rf"^\(?\s*(?:{_CLOCK}\s*(?:\(\s*\))?(?:\s*::\s*{_TYPE})?"
    rf"|CAST\s*\(\s*{_CLOCK}\s*(?:\(\s*\))?\s+AS\s+{_TYPE}\s*\)"
    rf"|(?:TO_TIMESTAMP_NTZ|TO_TIMESTAMP|TO_DATE)\s*\(\s*{_CLOCK}\s*(?:\(\s*\))?\s*\))\s*\)?$",
    re.IGNORECASE,
)
_RANDOM = r"(?:UUID_STRING|RANDOM|UNIFORM|RANDSTR|NORMAL|ZIPF)"
RANDOM_EXPR = re.compile(
    rf"^\(?\s*(?:{_RANDOM}\s*\([^()]*(?:\([^()]*\)[^()]*)*\)(?:\s*::\s*{_TYPE})?"
    rf"|CAST\s*\(\s*{_RANDOM}\s*\([^()]*(?:\([^()]*\)[^()]*)*\)\s+AS\s+{_TYPE}\s*\))\s*\)?$",
    re.IGNORECASE,
)
REF = re.compile(r"\{\{\s*ref\(\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}")
ALIAS = re.compile(r"alias\s*=\s*['\"]([^'\"]+)['\"]")
COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)
SELECT_LIST = re.compile(r"\bSELECT\b(.*?)\bFROM\b", re.IGNORECASE | re.DOTALL)
IDENT = r"\"?[A-Za-z_][\w$]*\"?"
AS_ITEM = re.compile(rf"^(.*?)\s+AS\s+({IDENT})$", re.IGNORECASE | re.DOTALL)
BARE_ITEM = re.compile(rf"^(?:({IDENT})\.)?({IDENT})$")
REF_ALIAS = re.compile(rf"\{{\{{\s*ref\(\s*['\"]([^'\"]+)['\"]\s*\)\s*\}}\}}\s+(?:AS\s+)?({IDENT})", re.IGNORECASE)

TABLE_ALIAS = re.compile(
    rf"\b(?:FROM|JOIN)\s+(\{{\{{\s*source\(.*?\)\s*\}}\}}|[\w.\"]+)\s+(?:AS\s+)?({IDENT})", re.IGNORECASE | re.DOTALL)
CTE_NAME = re.compile(rf"(?:\bWITH|,)\s*({IDENT})\s+AS\s*\(", re.IGNORECASE)


def _name(identifier: str) -> str:
    return identifier.strip().strip('"').lower()


def _split_items(select_list: str) -> list[str]:
    """Split a SELECT list on top-level commas."""
    items, depth, current = [], 0, []
    for ch in select_list:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            items.append("".join(current).strip())
            current = []
            continue
        current.append(ch)
    if "".join(current).strip():
        items.append("".join(current).strip())
    return items


def model_columns(sql: str) -> dict[str, tuple[str, str]]:
    """Per output column name (lower): its kind and source column; see _projections."""
    return {name: (kind, source) for name, (kind, source, _) in _projections(sql).items()}


def _projections(sql: str) -> dict[str, tuple[str, str, str | None]]:
    """Per output column name (lower): ('clock', ''), ('random', ''), ('sequence', ''),
    ('pass', <source column name>) or ('other', '').

    Every SELECT list in the file is read (CTEs and the final one); a later list overrides an
    earlier one for the same name, so the final projection wins.
    """
    body = JINJA.sub(" ", COMMENT.sub(" ", sql))
    columns: dict[str, tuple[str, str, str | None]] = {}
    for match in SELECT_LIST.finditer(body):
        for item in _split_items(match.group(1)):
            item = " ".join(item.split())
            if as_match := AS_ITEM.match(item):
                expr, name = as_match.group(1).strip(), _name(as_match.group(2))
                if CLOCK_EXPR.match(expr):
                    columns[name] = ("clock", "", None)
                elif RANDOM_EXPR.match(expr):
                    columns[name] = ("random", "", None)
                elif is_bare_sequence_draw(expr):
                    columns[name] = ("sequence", "", None)
                elif bare := BARE_ITEM.match(expr):
                    columns[name] = ("pass", _name(bare.group(2)), bare.group(1) and _name(bare.group(1)))
                else:
                    columns[name] = ("other", "", None)
            elif bare := BARE_ITEM.match(item):
                name = _name(bare.group(2))
                columns.setdefault(name, ("pass", name, bare.group(1) and _name(bare.group(1))))
    return columns


def clock_columns_for(project: Path, table: str) -> list[str]:
    """The columns of *table*'s model in dbt *project* that come from a bare clock call."""
    return [name for name, why in traced_columns_for(project, table) if why == "clock"]


def traced_columns_for(project: Path, table: str, schema: str | None = None) -> list[tuple[str, str]]:
    """(column, reason) for each column of *table*'s model in dbt *project* that comes from a bare clock
    call (reason `clock`), a bare sequence draw (reason `sequence`) or a bare random generator (reason
    `random:<model stem that computes it>`). With *schema*, a model whose config states another schema
    writes another table and is not *table*'s model."""
    models: dict[str, Path] = {}
    for path in sorted((project / "models").rglob("*.sql")):
        if not PRUNE.intersection(path.parts):
            models[path.stem.lower()] = path
    texts = {stem: path.read_text(encoding="utf-8", errors="replace") for stem, path in models.items()}
    sink = None
    wanted = cmo._identity(table, schema)
    for stem, text in texts.items():
        alias = ALIAS.search(text)
        config = cmo.CONFIG.search(text)
        parts = {m.group("key"): m.group("value") for m in cmo.CONFIG_PART.finditer(config.group("body"))} if config else {}
        if cmo.same_table(wanted, cmo._identity(alias.group(1) if alias else stem, parts.get("schema"))):
            sink = stem
            break
    if sink is None:
        return []
    cache: dict[str, dict[str, tuple[str, str, str | None]]] = {}

    def inputs(stem: str, source: str, qualifier: str | None) -> list[str]:
        # Row lineage only: refs in comments (`-- depends_on:`) order the run and are ignored.
        code = COMMENT.sub(" ", texts[stem])
        refs = list(dict.fromkeys(r.lower() for r in REF.findall(code)))
        aliases = {_name(m.group(2)): m.group(1).lower() for m in REF_ALIAS.finditer(code)}
        if qualifier and qualifier in aliases:
            return [aliases[qualifier]]
        if qualifier:
            ctes = {_name(m.group(1)) for m in CTE_NAME.finditer(code)}
            if qualifier in ctes:
                pass  # CTE pass-through: follow the file's single input below
            elif qualifier in refs:
                return [qualifier]
            elif any(_name(m.group(2)) == qualifier and _name(m.group(1)) not in ctes
                     for m in TABLE_ALIAS.finditer(code)):
                return []  # a source()/physical-table alias: not a model's column
        if len(refs) <= 1:
            return refs
        # Several inputs: follow the column only to the one input that projects it, else none.
        having = [r for r in refs if r in texts and source in cache.setdefault(r, _projections(texts[r]))]
        return having if len(having) == 1 else []

    def trace(stem: str, column: str, seen: frozenset[tuple[str, str]]) -> str | None:
        if (stem, column) in seen or stem not in texts:
            return None
        cols = cache.setdefault(stem, _projections(texts[stem]))
        kind, source, qualifier = cols.get(column, ("pass", column, None))
        if kind == "clock":
            return "clock"
        if kind == "random":
            return f"random:{stem}"
        if kind == "sequence":
            return "sequence"
        if kind != "pass":
            return None
        for ref in inputs(stem, source, qualifier):
            if why := trace(ref, source, seen | {(stem, column)}):
                return why
        return None

    out: list[tuple[str, str]] = []
    body = JINJA.sub(" ", COMMENT.sub(" ", texts[sink]))
    finals = list(SELECT_LIST.finditer(body))
    if not finals:
        return []
    for item in _split_items(finals[-1].group(1)):
        item = " ".join(item.split())
        as_match = AS_ITEM.match(item)
        bare = BARE_ITEM.match(item)
        display = (as_match.group(2) if as_match else bare.group(2) if bare else "").strip('"')
        if display and (why := trace(sink, display.lower(), frozenset())):
            out.append((display, why))
    return out


def nondeterministic_models(table: dict, document: str, unit_dir: Path) -> dict[str, str]:
    """Model stem -> source element, for each model of *unit_dir* that stands for an element whose kind
    the platform table lists under runtime.nondeterministic_transforms. Empty when the table lists none
    or the document names no such element."""
    kinds = {k for k in ((table.get("runtime") or {}).get("nondeterministic_transforms") or {})
             if not k.startswith("_")}
    if not kinds:
        return {}
    import element_map  # noqa: PLC0415 - pulls the emitter's naming only when a random column needs it

    built = element_map.build(table, document, str(unit_dir))
    kind_of = {e["element_id"]: e.get("kind", "") for e in built.get("elements", [])}
    return {m["model"].lower(): m["source_element"] for m in built.get("models", [])
            if m.get("source_element") and kind_of.get(m["source_element"]) in kinds}


class _SourceOnlyEmitter(Emitter):
    """The emitter without the model-authored sidecar: what it reads is the source document alone."""

    def _load_sidecar(self) -> dict:
        return {}


def _sink_identity(node: dict) -> tuple | None:
    """The physical table a target node writes, as `cmo._identity`; None for any other node."""
    element = node.get("element") or {}
    if node.get("type") != "target" or not element.get("TableName"):
        return None
    return cmo._identity(str(element["TableName"]), element.get("SchemaName"), element.get("Database"))


def source_sequence_columns(table: dict, document: str) -> set[tuple[tuple, str]]:
    """(sink identity, lower-cased column) for each sink column the source fills from a sequence draw
    (`source_sql.sequence_draws`). A draw on a target's own column is evidence for that target only; a
    draw on an upstream element's column is evidence for the targets its edges reach that carry the
    column by the same name, unless an element on the way recomputes it. Empty, with a printed
    reason, when the document does not emit."""
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            ir = _SourceOnlyEmitter(Identification(table, document)).emit()
    except Exception as exc:  # noqa: BLE001 - any emitter failure only withholds the exemption
        print(f"   source IR not built ({type(exc).__name__}: {exc}); sequence columns stay compared")
        return set()
    nodes = {n.get("id"): n for n in ir.get("nodes", [])}
    downstream: dict[str, list[str]] = {}
    for edge in ir.get("edges", []):
        downstream.setdefault(edge.get("from"), []).append(edge.get("to"))

    def expression(node: dict, column: str) -> str | None:
        """The node's expression for *column* ('' when it carries the column as is); None when absent."""
        element = node.get("element") or {}
        for c in (element.get("OutputColumns") or []) + (element.get("InputColumns") or []):
            if str(c.get("Name") or "").lower() == column:
                return str(c.get("Expression") or "")
        return None

    evidence: set[tuple[tuple, str]] = set()
    for node_id, node in nodes.items():
        for c in (node.get("element") or {}).get("OutputColumns") or []:
            if not (c.get("Name") and sequence_draws(str(c.get("Expression") or ""))):
                continue
            column = str(c["Name"]).lower()
            if (sink := _sink_identity(node)) is not None:
                evidence.add((sink, column))
                continue
            seen, todo = {node_id}, list(downstream.get(node_id, []))
            while todo:
                if (next_id := todo.pop()) in seen or next_id not in nodes:
                    continue
                seen.add(next_id)
                carried = expression(nodes[next_id], column)
                if carried:
                    continue  # recomputed here: not the drawn value any more
                if (sink := _sink_identity(nodes[next_id])) is not None:
                    if carried is not None:
                        evidence.add((sink, column))
                    continue
                todo.extend(downstream.get(next_id, []))
    return evidence


def run(output_root: Path, table: dict | None = None, document: str | None = None) -> tuple[int, int]:
    total_columns = total_tables = 0
    drawn: set[tuple[tuple, str]] | None = None  # source_sequence_columns, read once when a sequence is first traced
    for sink_file in sorted(output_root.rglob("sink_writes.json")):
        unit_dir = sink_file.parent
        if PRUNE.intersection(unit_dir.parts):
            continue
        projects = [p.parent for p in unit_dir.rglob("dbt_project.yml") if not PRUNE.intersection(p.parts)]
        sinks = json.loads(sink_file.read_text(encoding="utf-8")).get("tables", [])
        manifest_path = unit_dir / "clock_columns.json"
        manifest = (json.loads(manifest_path.read_text(encoding="utf-8"))
                    if manifest_path.is_file() else {"tables": []})
        def entry_for(table: str, schema: str | None):
            wanted = cmo._identity(table, schema)
            return next((t for t in manifest.setdefault("tables", [])
                         if cmo.same_table(wanted, cmo._identity(str(t.get("table", "")), t.get("schema")))), None)
        changed = False
        confirmed: dict[str, str] | None = None
        for sink in sinks:
            sink_table = str(sink.get("table", ""))
            sink_schema = sink.get("schema") or None
            found: list[tuple[str, str]] = []
            for project in projects:
                for column, why in traced_columns_for(project, sink_table, sink_schema):
                    if why.startswith("random:"):
                        if confirmed is None:
                            confirmed = (nondeterministic_models(table, document, unit_dir)
                                         if table and document else {})
                        element = confirmed.get(why.split(":", 1)[1])
                        if element is None:
                            continue
                        why = f"nondeterministic: {element}"
                    elif why == "sequence":
                        if drawn is None:
                            drawn = source_sequence_columns(table, document) if table and document else set()
                        wanted = cmo._identity(sink_table, sink_schema)
                        if not any(name == column.lower() and cmo.same_table(wanted, sink)
                                   for sink, name in drawn):
                            continue
                    found.append((column, why))
            if not found:
                continue
            entry = entry_for(sink_table, sink_schema)
            if entry is None:
                entry = {"table": sink_table, "transform": sink.get("transform", ""), "columns": []}
                if sink_schema:
                    entry["schema"] = sink_schema
                manifest["tables"].append(entry)
            for column, why in found:
                if column.lower() not in {c.lower() for c in entry["columns"]}:
                    entry["columns"].append(column)
                    entry.setdefault("reasons", {})[column] = why
                    changed = True
                if why == "sequence" and column.lower() not in {c.lower() for c in entry.get("sequence_columns", [])}:
                    entry.setdefault("sequence_columns", []).append(column)
                    changed = True
            total_tables += 1
            total_columns += len(entry["columns"])
            print(f"   {unit_dir.name}: {sink_table}: {', '.join(entry['columns'])}")
        if changed:
            manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return total_columns, total_tables


def main(argv: list[str]) -> int:
    args = argv[1:]
    options = {}
    while len(args) >= 3 and args[-2] in ("--table", "--doc"):
        options[args[-2]] = args[-1]
        args = args[:-2]
    if len(args) != 1:
        print(__doc__.splitlines()[2])
        return 0
    table = None
    if options.get("--table"):
        try:
            table = json.loads(Path(options["--table"]).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"   platform table not readable ({exc}); random and sequence columns stay compared")
    columns, tables = run(Path(args[0]), table, options.get("--doc"))
    print(f"clock columns : {columns} in {tables} table(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
