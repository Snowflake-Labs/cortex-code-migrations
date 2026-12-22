#!/usr/bin/env python3
"""Order every in-unit read of a table another mapping writes after its writers (ODI only).

Usage: python3 cross_mapping_order.py <output-root> --platform <id> [--check] [--json PATH]

The producer orders the reads it emits (cross_mapping_reads.json): the reader's staging model keeps
`source('raw', T)` and gets one `-- depends_on: {{ ref('<writer model>') }}` line per writer. The
stages after it write SQL too -- AI-fill of SSC-EWI-0013 stubs (stage 3b) and the etl-validate
repair loop -- and a model they write can read such a table through a direct `source(..., 'T')` (or
a staging model the producer never emitted), which dbt then runs in no particular order against the
writer. This pass finds those reads and adds the missing lines, in the producer's format and place
(ahead of the text, `ProducerTableReads.OrderAfter`).

For every unit under <output-root> carrying sink_writes.json or cross_mapping_reads.json, and every
model of its dbt projects:
  * the model's mapping is its name after the `stg_<source>__` / `int_` prefix, up to the first `__`
    (the producer's `<mapping>__<component>` model naming);
  * a table's writers are the models the producer's cross_mapping_reads.json names for it, the
    models whose dbt alias (else file stem) is the table, and the ODI flow writers whose
    `-- applies: <mode> <table>` note names it;
  * a `source(<any>, 'T')` read (any quoting, whitespace, case) of a written table T is a
    cross-mapping read unless the model's own mapping writes that same physical T (a self-read,
    untouched); each physical read is judged alone, so a self-read of A.T leaves a read of B.T ordered. Read and
    writer must name the same physical table: the read's schema and database come from the project's
    sources.yml, a writer's from its config(schema=, database=) or its qualified table name; a part
    either side leaves unstated matches anything, so only the table name is then compared;
  * each writer model the read is not already ordered after (any `ref()` to it in the file) gets a
    `depends_on` line, unless the writer already reaches the reader through the ref graph, in which
    case the line would close a cycle: it is not added and the read is reported `ordering-would-cycle`.

Writes <unit>/cross_mapping_order.json: `{"reads": [...]}` in cross_mapping_reads.json's shape, one
entry per read this pass ordered (note `ordered-by-postpass`) or could not (note
`ordering-would-cycle`). Entries from earlier runs are kept, so a re-run over an already-ordered tree
changes nothing and the finding stays. issues/detect.py mints an AIM-REF issue from each note.

--check writes nothing and reports what is missing (integrity_gate's ORDER class uses analyse()).

Verdict line, always printed: `cross-mapping order : reads=<n> ordered=<n> added=<n> cycle=<n>`
(--check: `missing=<n>` instead of `added`). Exit 3 when a read is left unordered (a cycle, or under
--check anything missing), 0 otherwise. Any platform other than ODI: `not applicable`, exit 0.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path

import dbt_sources
from identifier_identity import identifier_identity

PRUNE = {"target", "dbt_internal_packages", "dbt_packages", "logs"}
ODI_PLATFORMS = ("odi", "oracledataintegrator")
REPORT = "cross_mapping_order.json"

SOURCE_CALL = re.compile(
    r"""\{\{\s*source\s*\(\s*(['"])(?P<src>[^'"]+)\1\s*,\s*(['"])(?P<tbl>[^'"]+)\3\s*\)\s*\}\}""", re.I)
CONFIG = re.compile(r"\{\{\s*config\s*\((?P<body>.*?)\)\s*\}\}", re.S)
CONFIG_PART = re.compile(r"""\b(?P<key>schema|database)\s*=\s*(['"])(?P<value>[^'"]+)\2""")
REF_CALL = re.compile(r"""\{\{\s*ref\s*\(\s*(['"])(?P<name>[^'"]+)\1\s*\)\s*\}\}""", re.I)
ALIAS = re.compile(r"""\balias\s*=\s*(['"])(?P<alias>[^'"]+)\1""")
APPLIES = re.compile(r"^--\s*applies:\s*\w+\s+(\S+)\s+on\s+", re.M)
STG_PREFIX = re.compile(r"^stg_[a-z0-9]+?__", re.I)


def is_odi(platform: str | None) -> bool:
    """Return whether *platform* (any case, leading dot allowed) is an ODI platform id."""
    return (platform or "").strip().lstrip(".").casefold() in ODI_PLATFORMS


def depends_on_line(model: str) -> str:
    """Exactly the line ProducerTableReads.OrderAfter writes."""
    return f'-- depends_on: {{{{ ref(\'{model}\') }}}}'


def mapping_of(model: str) -> str | None:
    """`<mapping>` of a `[stg_<src>__|int_]<mapping>__<component>` model, or None."""
    name = STG_PREFIX.sub("", model, count=1)
    if name.startswith("int_"):
        name = name[4:]
    head, sep, _ = name.partition("__")
    return head.casefold() if sep and head else None


def _bare(table: str) -> str:
    return table.rsplit(".", 1)[-1].strip().strip('"').casefold()


def _identity(table: str, schema: str | None = None, database: str | None = None) -> tuple:
    """(database, schema, name); a part not stated is None. A qualified name states its own.

    Schema and database compare by `identifier_identity` (quoted exact, unquoted folded); the name casefolds.
    """
    parts = [p.strip() for p in table.split(".")]
    name, qualifiers = parts[-1].strip('"'), parts[:-1]
    schema = schema or (qualifiers[-1] if qualifiers else None)
    database = database or (qualifiers[-2] if len(qualifiers) > 1 else None)
    return (identifier_identity(database) or None, identifier_identity(schema) or None, name.casefold() or None)


def same_table(a: tuple, b: tuple) -> bool:
    """Same name, and no database or schema both sides state that differs."""
    return a[2] == b[2] and all(x is None or y is None or x == y for x, y in zip(a[:2], b[:2]))


def _project_of(sql: Path) -> Path:
    for parent in sql.parents:
        if parent.name == "models":
            return parent.parent
    return sql.parent


def source_identities(project: Path) -> dict[tuple[str, str], tuple]:
    """{(source, table): identity} from every dbt properties file under project/models.

    Read as YAML (dbt_sources), so a quoted scalar or a trailing comment means what dbt reads. A
    table's `identifier` is its physical name. A file that cannot be read states no identity.
    """
    found: dict[tuple[str, str], tuple] = {}
    models = project / "models"
    for yml in sorted([*models.rglob("*.yml"), *models.rglob("*.yaml")]) if models.is_dir() else ():
        for source in dbt_sources.load_sources(yml) or ():
            name = source.get("name")
            if not isinstance(name, str):
                continue
            schema, database = (str(source[k]) if source.get(k) is not None else None for k in ("schema", "database"))
            for table in source.get("tables") or ():
                if isinstance(table, dict) and isinstance(table.get("name"), str):
                    physical = str(table.get("identifier") or table["name"])
                    found[(name.casefold(), table["name"].casefold())] = _identity(physical, schema, database)
    return found

def units(out_root: Path) -> Iterator[Path]:
    """Yield each unit directory under *out_root* holding sink_writes.json or cross_mapping_reads.json, once."""
    seen = set()
    for name in ("sink_writes.json", "cross_mapping_reads.json"):
        for f in sorted(out_root.rglob(name)):
            if not any(p in PRUNE for p in f.parts) and f.parent not in seen:
                seen.add(f.parent)
                yield f.parent


def unit_models(unit: Path) -> dict[str, Path]:
    """Return the unit's dbt model files by stem, the first found under a `models/` directory winning."""
    found = {}
    for sql in sorted(unit.rglob("*.sql")):
        parts = sql.relative_to(unit).parts
        if "models" in parts[:-1] and not any(p in PRUNE for p in parts):
            found.setdefault(sql.stem, sql)
    return found


def _writers(unit: Path, texts: dict[str, str]) -> dict[str, list[tuple[str, tuple]]]:
    """{bare table: [(writer model, identity of the table it writes)]}."""
    writers: dict[str, list[tuple[str, tuple]]] = {}

    def add(identity, model):
        if model in texts and (model, identity) not in writers.setdefault(identity[2], []):
            writers[identity[2]].append((model, identity))

    try:
        reads = json.loads((unit / "cross_mapping_reads.json").read_text(encoding="utf-8"))
        for r in reads.get("reads") or []:
            for m in r.get("writer_models") or []:
                add(_identity(r.get("table") or ""), m)
    except (OSError, ValueError):
        pass
    for model, text in texts.items():
        if model.startswith(("stg_", "int_")):
            continue
        config = CONFIG.search(text)
        parts = {m.group("key"): m.group("value") for m in CONFIG_PART.finditer(config.group("body"))} if config else {}
        alias = ALIAS.search(text)
        add(_identity(alias.group("alias") if alias else model, parts.get("schema"), parts.get("database")), model)
        for table in APPLIES.findall(text):
            add(_identity(table, None if "." in table else parts.get("schema")), model)
    return writers


def _read_writers(read: tuple, writers: list[tuple[str, tuple]], own: str) -> list[str]:
    """Other mappings' writers one physical read is ordered after; none when it is a self-read.

    A self-read is one whose own mapping writes exactly that identity; a read leaving a part
    unstated is ordered after every other mapping's matching writer.
    """
    matching = [(w, written) for w, written in writers if same_table(read, written)]
    if any(mapping_of(w) == own and written == read for w, written in matching):
        return []
    return [w for w, _ in matching if mapping_of(w) != own]


def _reaches(graph: dict[str, set[str]], start: str, goal: str) -> bool:
    stack, seen = [start], set()
    while stack:
        n = stack.pop()
        if n == goal:
            return True
        if n not in seen:
            seen.add(n)
            stack.extend(graph.get(n, ()))
    return False


Read = tuple[str, Path, str, list[str], list[str], list[str]]


def analyse(unit: Path) -> tuple[list[Read], dict[str, set[str]]]:
    """[(model, path, table, writer_models_needed, writer_models_missing, cycle_writers)], graph."""
    paths = unit_models(unit)
    texts = {m: p.read_text(encoding="utf-8", errors="replace") for m, p in paths.items()}
    graph = {m: {r.group("name") for r in REF_CALL.finditer(t)} for m, t in texts.items()}
    writers = _writers(unit, texts)
    sources: dict[Path, dict] = {}
    found = []
    for model, text in texts.items():
        own = mapping_of(model)
        if own is None:
            continue
        project = _project_of(paths[model])
        declared = sources.setdefault(project, source_identities(project))
        reads = {}
        for call in SOURCE_CALL.finditer(text):
            table = _bare(call.group("tbl"))
            read = declared.get((call.group("src").casefold(), table), _identity(table))
            reads.setdefault(read[2], []).append(read)
        for table, idents in reads.items():
            ws = list(dict.fromkeys(w for read in dict.fromkeys(idents)
                                    for w in _read_writers(read, writers.get(table) or [], own)))
            if not ws:
                continue                      # not written in the unit, or only self-reads
            missing = [w for w in ws if w not in graph[model]]
            cycle = [w for w in missing if _reaches(graph, w, model)]
            found.append((model, paths[model], table, ws,
                          [w for w in missing if w not in cycle], cycle))
    return found, graph


def _merge_report(path: Path, entries: list[dict]) -> None:
    try:
        old = json.loads(path.read_text(encoding="utf-8")).get("reads") or []
    except (OSError, ValueError):
        old = []
    key = lambda e: (e["reader_model"], e["table"], tuple(e["writer_models"]), tuple(e["notes"]))  # noqa: E731
    merged = {key(e): e for e in old}
    merged.update({key(e): e for e in entries})
    if merged:
        path.write_text(json.dumps({"reads": list(merged.values())}, indent=2) + "\n",
                        encoding="utf-8")


def run(out_root: Path, check: bool = False) -> tuple[dict[str, int], list[dict]]:
    """Order every cross-mapping read of every unit; return the totals and the per-unit read entries.

    With *check* nothing is written: missing `depends_on` lines are only counted.
    """
    totals = {"reads": 0, "ordered": 0, "added": 0, "missing": 0, "cycle": 0}
    detail = []
    for unit in units(out_root):
        reads, graph = analyse(unit)
        entries = []
        for model, path, table, ws, missing, cycle in reads:
            totals["reads"] += 1
            add = []
            for w in missing:                 # re-check: an earlier addition may close a cycle
                if _reaches(graph, w, model):
                    cycle.append(w)
                else:
                    add.append(w)
                    graph[model].add(w)
            row = {"unit": str(unit), "model": model, "table": table, "writers": ws,
                   "added" if not check else "missing": add, "cycle": cycle}
            detail.append(row)
            if cycle:
                totals["cycle"] += 1
                entries.append(_entry(model, table, cycle, False, "ordering-would-cycle"))
            if add and check:
                totals["missing"] += 1
            elif add:
                text = path.read_text(encoding="utf-8", errors="replace")
                lines = "".join(depends_on_line(w) + "\n" for w in add if depends_on_line(w) not in text)
                path.write_text(lines + text, encoding="utf-8")
                totals["added"] += 1
                entries.append(_entry(model, table, add, True, "ordered-by-postpass"))
            if not cycle and not (add and check):
                totals["ordered"] += 1
        if entries and not check:
            _merge_report(unit / REPORT, entries)
    return totals, detail


def _entry(model, table, writers, ordered, note):
    return {"reader": model, "reader_model": model, "table": table, "writer_models": writers,
            "ordered": ordered, "notes": [note], "origin": "cross_mapping_order"}


def main(argv: list[str]) -> int:
    """Command-line entry: order the reads under the output root; return the exit status."""
    args, platform, check, json_out = [], None, False, None
    i = 0
    while i < len(argv):
        if argv[i] == "--platform" and i + 1 < len(argv):
            platform, i = argv[i + 1], i + 2
        elif argv[i] == "--json" and i + 1 < len(argv):
            json_out, i = argv[i + 1], i + 2
        elif argv[i] == "--check":
            check, i = True, i + 1
        else:
            args.append(argv[i])
            i += 1
    if len(args) != 1:
        sys.stderr.write(__doc__.split("\n\n")[1] + "\n")
        return 2
    if not is_odi(platform):
        print(f'cross-mapping order : not applicable (platform {(platform or "unstated")})')
        return 0
    totals, detail = run(Path(args[0]), check)
    for row in detail:
        for w in row.get("added", []):
            print(f'   ordered {row["model"]} (reads {row["table"]}) after {w}')
        for w in row.get("missing", []):
            print(f'   UNORDERED {row["model"]} reads {row["table"]}, written by {w}')
        for w in row["cycle"]:
            print(f'   CYCLE {row["model"]} reads {row["table"]}; ordering it after {w} would close a cycle')
    print(f'cross-mapping order : reads={totals["reads"]:d} ordered={totals["ordered"]:d} {("missing" if check else "added")}={totals["missing" if check else "added"]:d} cycle={totals["cycle"]:d}')
    if json_out:
        Path(json_out).write_text(json.dumps({"totals": totals, "reads": detail}, indent=1) + "\n",
                                  encoding="utf-8")
    return 3 if totals["cycle"] or (check and totals["missing"]) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
