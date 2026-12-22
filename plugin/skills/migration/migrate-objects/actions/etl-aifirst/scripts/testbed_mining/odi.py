"""Oracle Data Integrator 12c Smart Export (SunopsisExport XML) adapter.

The document is NOT parsed here. The existing ODI reader (`fieldtextdoc.py`, the
NAMED_CHILD_TEXT_XML front-end) is driven by `structure.document_model` of
`platforms/platform_odi.json`, exactly as every other caller of `docmodel.parse`
drives it. That reader lifts each `<Field name="X">` onto its record, retags records
by class (SnpMapComp, SnpMapAttr, ...), reparents by stated owner IDs and copies the
table-declared one-hop dereferences (odi_datastore, odi_datatype, odi_expression,
odi_ref_*) plus the connection marks (odi_in_conns / odi_out_conns). This adapter only
reads that projected tree.

A datastore is a SOURCE when no connection enters it and a TARGET when none leaves it;
ODI states no other direction. A datastore is named by model code (MODEL.DATASTORE);
the physical schema comes from the user-stated `<doc>.schemas.json` (schema_map.py) and
is never guessed. Knowledge modules and physical nodes carry no data model by design;
they are recorded as diagnostics.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import docmodel
import identify
import schema_map

from testbed_mining import types as T
from testbed_mining.model import (
    Branch,
    ColumnRef,
    JoinEdge,
    MinedColumn,
    MinedPackage,
    MinedTable,
    MiningResult,
    PredicateNode,
    TableIdentity,
)
from testbed_mining.predicate import Dialect, decompose, operand_columns

PLATFORM = "odi"
CONSTRUCT_KIND = "FILTER"
ROOT_TAG = "SunopsisExport"
MAPPING_CLASS_SUFFIX = ".SnpMapping"
# scripts/testbed_mining/odi.py -> etl-aifirst/platforms/platform_odi.json
PLATFORM_TABLE = Path(__file__).resolve().parents[2] / "platforms" / "platform_odi.json"

DIALECT = Dialect(
    comparisons={
        "=": "=",
        "<>": "<>",
        "!=": "<>",
        "^=": "<>",
        "<": "<",
        ">": ">",
        "<=": "<=",
        ">=": ">=",
    },
    and_tokens=frozenset({"AND"}),
    or_tokens=frozenset({"OR"}),
    identifier_quotes=(('"', '"'),),
    string_quotes=("'",),
)

_STRING_TYPES = {
    "VARCHAR2", "VARCHAR", "NVARCHAR", "NVARCHAR2", "CHAR", "NCHAR", "CHARACTER",
    "CHARACTER VARYING", "TEXT", "STRING", "CLOB", "NCLOB", "LONG",
}
_INT_TYPES = {"INTEGER", "INT", "BIGINT", "SMALLINT", "BYTEINT", "TINYINT"}
_FLOAT_TYPES = {"FLOAT", "DOUBLE", "DOUBLE PRECISION", "REAL", "BINARY_FLOAT", "BINARY_DOUBLE"}
_TIMESTAMP_TYPES = {
    "TIMESTAMP", "TIMESTAMP WITH TIME ZONE", "TIMESTAMP WITH LOCAL TIME ZONE",
    "TIMESTAMPTZ", "TIMESTAMP_NTZ", "TIMESTAMP_TZ", "TIMESTAMP_LTZ", "DATETIME",
}
_BINARY_TYPES = {"BINARY", "VARBINARY", "RAW", "BLOB", "LONG RAW"}
_PLAIN_REF = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_$#]*)\.([A-Za-z_][A-Za-z0-9_$#]*)\s*$")
_NULL_TEST = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_$#]*(?:\.[A-Za-z_][A-Za-z0-9_$#]*)?)\s+IS\s+(NOT\s+)?NULL\s*$",
    re.IGNORECASE,
)
_EQUI = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_$#]*)\.([A-Za-z_][A-Za-z0-9_$#]*)\s*=\s*"
    r"([A-Za-z_][A-Za-z0-9_$#]*)\.([A-Za-z_][A-Za-z0-9_$#]*)\s*$"
)


def sniff(path: str | Path) -> bool:
    """Root is <SunopsisExport> AND some <Object> is an SnpMapping."""
    try:
        depth = 0
        for event, el in ET.iterparse(str(path), events=("start", "end")):
            if event == "end":
                depth -= 1
                continue
            depth += 1
            tag = el.tag.rsplit("}", 1)[-1]
            if depth == 1 and tag != ROOT_TAG:
                return False
            if tag == "Object" and (el.get("class") or "").endswith(MAPPING_CLASS_SUFFIX):
                return True
    except (ET.ParseError, OSError):
        return False
    return False


def _int(value: str | None) -> int | None:
    return int(value) if value and value.strip().lstrip("-").isdigit() else None


def map_type(datatype: str | None, length: str | None = None, scale: str | None = None) -> T.TypeInfo | None:
    """<TECH>.<TYPE> + Length/Scale -> neutral type. None = not mappable (caller notes it).

    Mapped on the base name after the last '.', independent of technology:
    the Snowflake-targeted export states NETEZZA.numeric / varchar / timestamp
    for the same columns the Oracle export states as ORACLE.*.
    """
    _, _, name = (datatype or "").rpartition(".")
    name = name.strip().upper()
    if not name:
        return None
    n, s = _int(length), _int(scale)
    n = n if n and n > 0 else None
    if name in _STRING_TYPES:
        return T.make_type("VARCHAR", T.STRING, n)
    if name in _INT_TYPES:
        return T.make_type("NUMBER", T.INTEGER, n, 0)
    if name in ("NUMBER", "NUMERIC", "DECIMAL"):
        if s == 0:
            return T.make_type("NUMBER", T.INTEGER, n, 0)
        return T.make_type("NUMBER", T.NUMBER, n, s)
    if name in _FLOAT_TYPES:
        return T.make_type("FLOAT", T.NUMBER)
    if name == "DATE":
        return T.make_type("DATE", T.DATE)
    if name in _TIMESTAMP_TYPES:
        tz = "TIME ZONE" in name or name in ("TIMESTAMPTZ", "TIMESTAMP_TZ", "TIMESTAMP_LTZ")
        return T.make_type("TIMESTAMP_TZ" if tz else "TIMESTAMP_NTZ", T.DATE)
    if name == "BOOLEAN":
        return T.make_type("BOOLEAN", T.BOOLEAN)
    if name in _BINARY_TYPES:
        return T.make_type("BINARY", T.BINARY)
    return None


def _split_top(text: str, word: str) -> list[str] | None:
    """Split on a keyword at paren depth 0 outside quotes; None if parens/quotes do not balance."""
    parts, depth, start, i, n = [], 0, 0, 0, len(text)
    pat = re.compile(rf"\b{word}\b", re.IGNORECASE)
    while i < n:
        c = text[i]
        if c in "'\"":
            end = text.find(c, i + 1)
            if end < 0:
                return None
            i = end + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth < 0:
                return None
        elif depth == 0 and (m := pat.match(text, i)) and (i == 0 or not text[i - 1].isalnum()):
            parts.append(text[start:i])
            i = start = m.end()
            continue
        i += 1
    if depth:
        return None
    parts.append(text[start:])
    return parts


def _load_platform_table() -> dict:
    return identify.load_table(str(PLATFORM_TABLE))


class OdiMiner:
    """Mine one ODI export for the testbed: its tables, filter branches, join edges and derived columns."""
    def __init__(self, path: str | Path, object_name: str | None, ir: dict | None):
        self.path = Path(path)
        self.object_name = object_name or self.path.name
        self.ir = ir
        self.diagnostics: list[str] = []
        self.table = _load_platform_table()
        self.doc = docmodel.parse(self.table, str(self.path))
        self.schema_map_file = schema_map.map_path(self.table, str(self.path))
        self.schemas = schema_map.load(self.table, str(self.path))
        if not self.schemas:
            self._note(
                f"schema map {self.schema_map_file.name if self.schema_map_file else '<none>'} "
                "absent: table identities keep the bare datastore name (model code not resolved)"
            )
        self.mappings = list(self.doc.root.iter("SnpMapping"))
        self.attr_by_id: dict[str, tuple[ET.Element, ET.Element]] = {}  # IMapAttr -> (attr, comp)
        self.comp_by_name: dict[tuple[str, str], ET.Element] = {}       # (IMapping, Name) -> comp
        for mapping in self.mappings:
            for comp in mapping.iter("SnpMapComp"):
                self.comp_by_name[(mapping.get("IMapping") or "", comp.get("Name") or "")] = comp
                for attr in comp.iter("SnpMapAttr"):
                    if attr.get("IMapAttr"):
                        self.attr_by_id[attr.get("IMapAttr")] = (attr, comp)
        self.identities: dict[int, TableIdentity] = {}
        self.col_types: dict[int, dict[str, T.TypeInfo]] = {}

    def _note(self, msg: str) -> None:
        if msg not in self.diagnostics:
            self.diagnostics.append(msg)

    # -- roles / identity --------------------------------------------------

    @staticmethod
    def _is_datastore(comp: ET.Element) -> bool:
        return (comp.get("TypeName") or "").upper() == "DATASTORE"

    @staticmethod
    def _is_source(comp: ET.Element) -> bool:
        return bool(comp.get("odi_out_conns")) and not comp.get("odi_in_conns")

    @staticmethod
    def _is_target(comp: ET.Element) -> bool:
        return bool(comp.get("odi_in_conns")) and not comp.get("odi_out_conns")

    def identity(self, comp: ET.Element) -> TableIdentity:
        """Return the physical identity of a datastore component, cached; a fallback identity when it names none."""
        key = id(comp)
        if key in self.identities:
            return self.identities[key]
        qualified = comp.get("odi_datastore")
        if not qualified:
            name = comp.get("Name") or "?"
            self._note(f"DATASTORE {name!r}: no SnpMapRef QualifiedName; fallback identity")
            ident = TableIdentity(name=name, is_fallback=True)
        else:
            model, _, store = qualified.rpartition(".")
            schema = self.schemas.get(model) if model else None
            if schema:
                ident = TableIdentity(name=f"{schema}.{store}")
            else:
                if self.schemas and model:
                    self._note(f"schema map states no schema for model {model!r}; {store!r} left unqualified")
                ident = TableIdentity(name=store)
        self.identities[key] = ident
        return ident

    def _attr_type(self, attr: ET.Element, owner: str) -> T.TypeInfo:
        dt = attr.get("odi_datatype")
        tech = (dt or "").rpartition(".")[0].strip()
        if tech and tech.upper() != "ORACLE":
            self._note(f"datatypes stated in technology {tech.upper()!r} (not ORACLE); mapped by base type name")
        t = map_type(dt, attr.get("Length"), attr.get("Scale"))
        if t is None:
            self._note(f"{owner}.{attr.get('Name')}: datatype {dt!r} not mapped; VARIANT/unknown")
            return T.UNKNOWN
        return t

    # -- tables -------------------------------------------------------------

    def tables(self) -> list[MinedTable]:
        """Return the mined source and target tables of every mapping, noting datastores whose role is unstated."""
        out: list[MinedTable] = []
        for mapping in self.mappings:
            for comp in mapping.iter("SnpMapComp"):
                name = comp.get("Name") or "?"
                if not self._is_datastore(comp):
                    continue
                if not self._is_source(comp):
                    if not self._is_target(comp):
                        self._note(f"DATASTORE {name!r}: no connection states its role; not mined")
                    continue
                ident = self.identity(comp)
                cols, types = [], {}
                for attr in comp.iter("SnpMapAttr"):
                    col = attr.get("Name")
                    if not col:
                        continue
                    t = self._attr_type(attr, name)
                    types[col] = t
                    req = attr.get("IsRequired")
                    cols.append(MinedColumn(col, t, nullable=None if req is None else req != "1"))
                self.col_types[id(comp)] = types
                if not cols:
                    self._note(f"source DATASTORE {name!r}: no attributes stated; table has no columns")
                out.append(MinedTable(identity=ident, columns=cols, origin=f"{mapping.get('Name')}/{name}"))
        return out

    # -- column resolution --------------------------------------------------

    def _source_of(self, comp: ET.Element, attr_name: str) -> ColumnRef | None:
        if self._is_datastore(comp) and self._is_source(comp):
            t = self.col_types.get(id(comp), {}).get(attr_name)
            return ColumnRef(self.identity(comp), attr_name, t or T.UNKNOWN)
        return None

    def _refs_of(self, expr: ET.Element) -> dict[str, ColumnRef]:
        """`COMP.ATTR` text -> source column, via each SnpMapExprRef's stated IRefMapAttr."""
        out: dict[str, ColumnRef] = {}
        for ref in expr.iter("SnpMapExprRef"):
            hit = self.attr_by_id.get(ref.get("IRefMapAttr") or "")
            text = ref.get("RefText") or ""
            if hit is None:
                continue
            attr, comp = hit
            cref = self._source_of(comp, attr.get("Name") or "")
            if cref is not None and text:
                out[text.upper()] = cref
        return out

    def _qualifier(self, refs: dict[str, ColumnRef]):
        def qualify(token: str) -> str | None:
            r = refs.get(token.upper())
            return f"{r.table.name}.{r.column}" if r else None

        return qualify

    def _decompose(self, text: str, refs: dict[str, ColumnRef]) -> PredicateNode | None:
        qualify = self._qualifier(refs)
        node = decompose(text, DIALECT, qualify)
        if node is not None:
            return node
        # The shared grammar has no IS [NOT] NULL atom. Only a pure top-level conjunction is
        # split here; any OR / nesting around a null test stays undecomposable.
        parts = _split_top(text, "AND")
        if not parts or len(parts) < 2 or (_split_top(text, "OR") or [text]) != [text]:
            return None
        children = []
        for part in parts:
            m = _NULL_TEST.match(part)
            if m:
                col = m.group(1)
                op = "IS NOT NULL" if m.group(2) else "IS NULL"
                children.append(PredicateNode(kind="atom", columns=[qualify(col) or col], operator=op, values=[]))
                continue
            sub = decompose(part, DIALECT, qualify)
            if sub is None:
                return None
            children.append(sub)
        return PredicateNode(kind="and", children=children)

    @staticmethod
    def _condition(comp: ET.Element, suffix: str) -> ET.Element | None:
        for prop in comp.findall("SnpMapProp"):
            if (prop.get("Name") or "").upper().endswith(suffix):
                expr = prop.find("SnpMapExpr")
                if expr is not None and (expr.get("Txt") or "").strip():
                    return expr
        return None

    # -- branches -------------------------------------------------------------

    def filter_branches(self) -> list[Branch]:
        """Return one branch per FILTER component that states a condition."""
        out: list[Branch] = []
        for mapping in self.mappings:
            for comp in mapping.iter("SnpMapComp"):
                if (comp.get("TypeName") or "").upper() != "FILTER":
                    continue
                name = comp.get("Name") or "?"
                expr = self._condition(comp, "FILTER_CONDITION")
                if expr is None:
                    self._note(f"FILTER {name!r}: no condition expression stated; no branch")
                    continue
                text = expr.get("Txt").strip()
                refs = self._refs_of(expr)
                for tok in operand_columns(text, DIALECT):
                    if "." in tok and tok.upper() not in refs:
                        self._note(f"FILTER {name!r}: operand {tok!r} does not resolve to a source column; atom kept bare")
                node = self._decompose(text, refs)
                if node is None:
                    self._note(f"FILTER {name!r}: condition not decomposable; predicate_text only")
                cols = {f"{r.table.name}.{r.column}": r for r in refs.values()}
                out.append(
                    Branch(
                        branch_id=len(out),
                        construct_kind=CONSTRUCT_KIND,
                        predicate_text=text,
                        columns=list(cols.values()),
                        predicate=node,
                        line=getattr(self.doc, "_block_line", {}).get(id(expr), 0),
                        origin=f"{mapping.get('Name')}/{name}",
                    )
                )
        return out

    # -- joins / lookups ------------------------------------------------------

    def join_edges(self) -> list[JoinEdge]:
        """Return one edge per pair of tables a JOIN or LOOKUP equi-condition relates, skipping unresolved conjuncts."""
        edges: list[JoinEdge] = []
        for mapping in self.mappings:
            for comp in mapping.iter("SnpMapComp"):
                kind = (comp.get("TypeName") or "").upper()
                if kind not in ("JOIN", "LOOKUP"):
                    continue
                name = comp.get("Name") or "?"
                expr = self._condition(comp, f"{kind}_CONDITION") or self._condition(comp, "_CONDITION")
                if expr is None:
                    self._note(f"{kind} {name!r}: no condition expression stated; no edge")
                    continue
                join_type = "inner" if kind == "JOIN" else "left"
                self._note(
                    f"{kind} {name!r}: join type taken as ODI default ({join_type}); "
                    "outer/cross properties are not read"
                )
                refs = self._refs_of(expr)
                parts = _split_top(expr.get("Txt"), "AND") or []
                pairs = []
                for part in parts:
                    m = _EQUI.match(part)
                    if not m:
                        self._note(f"{kind} {name!r}: conjunct {part.strip()!r} is not an equi pair; skipped")
                        continue
                    left = refs.get(f"{m.group(1)}.{m.group(2)}".upper())
                    right = refs.get(f"{m.group(3)}.{m.group(4)}".upper())
                    if left is None or right is None:
                        self._note(f"{kind} {name!r}: {part.strip()!r} does not resolve to source columns; skipped")
                        continue
                    pairs.append((left, right))
                by_side: dict[tuple[str, str], tuple[TableIdentity, TableIdentity, list, list]] = {}
                for left, right in pairs:
                    key = (left.table.name, right.table.name)
                    e = by_side.setdefault(key, (left.table, right.table, [], []))
                    e[2].append(left.column)
                    e[3].append(right.column)
                for lt, rt, lc, rc in by_side.values():
                    edges.append(JoinEdge(lt, lc, rt, rc, join_type, origin=f"{mapping.get('Name')}/{name}"))
        return edges

    # -- derived ----------------------------------------------------------------

    def derived_columns(self) -> list[str]:
        """Return the target columns loaded by an expression other than a plain column reference, in order."""
        out: list[str] = []
        for mapping in self.mappings:
            for comp in mapping.iter("SnpMapComp"):
                if not (self._is_datastore(comp) and self._is_target(comp)):
                    continue
                for attr in comp.iter("SnpMapAttr"):
                    expr = attr.get("odi_expression")
                    col = attr.get("Name")
                    if col and expr and not _PLAIN_REF.match(expr) and col not in out:
                        out.append(col)
        return out

    # -- non-data nodes -------------------------------------------------------

    def note_structure(self) -> None:
        """Record a diagnostic for every component or knowledge module the miner does not mine."""
        if not self.mappings:
            self._note("no SnpMapping in the export; nothing mined")
        for mapping in self.mappings:
            for comp in mapping.iter("SnpMapComp"):
                kind = (comp.get("TypeName") or "").upper()
                if kind not in ("DATASTORE", "FILTER", "JOIN", "LOOKUP"):
                    self._note(f"component {comp.get('Name')!r} type {kind or '?'}: not mined")
            for ref in mapping.iter("SnpMapRef"):
                if ref.get("AdapterIntfType") == "IKnowledgeModule":
                    self._note(
                        f"knowledge module {ref.get('QualifiedName')!r}: no data model by design; not mined"
                    )
        for trt in self.doc.root.iter("SnpTrt"):
            self._note(f"knowledge module body {trt.get('TrtName')!r} ({trt.get('TrtType')}): not mined")

    def context(self) -> dict:
        """Return the mapping components with their roles and datastores, for the enrichment prompts."""
        comps = []
        for mapping in self.mappings:
            for comp in mapping.iter("SnpMapComp"):
                role = "source" if self._is_source(comp) else "target" if self._is_target(comp) else "intermediate"
                entry = {"mapping": mapping.get("Name"), "component": comp.get("Name"),
                         "type": comp.get("TypeName"), "role": role}
                if comp.get("odi_datastore"):
                    entry["datastore"] = comp.get("odi_datastore")
                    if self._is_datastore(comp):
                        entry["table"] = self.identity(comp).name
                comps.append(entry)
        return {
            "mappings": [m.get("Name") for m in self.mappings],
            "components": comps,
            "schema_map": {"file": str(self.schema_map_file) if self.schema_map_file else None,
                           "stated": dict(self.schemas)},
        }

    def mine(self) -> MiningResult:
        """Return the mining result for the export: tables, package structure, context and diagnostics."""
        tables = self.tables()  # first: fills col_types used by column resolution
        branches = self.filter_branches()
        package = MinedPackage(
            object_name=self.object_name,
            branches=branches,
            edges=self.join_edges(),
            derived_columns=self.derived_columns(),
        )
        self.note_structure()
        if self.ir is not None:
            self._note("ir: supplied but not consumed by the odi adapter (document is the only source of facts)")
        return MiningResult(
            platform=PLATFORM,
            document=str(self.path),
            package=package,
            tables=tables,
            diagnostics=self.diagnostics,
            inputs={"document": True, "ir": False, "platform_table": True,
                    "schema_map": bool(self.schemas)},
            context=self.context(),
        )


def mine(
    path: str | Path, object_name: str | None = None, ir_path: str | Path | None = None
) -> MiningResult:
    """Mine the ODI export at *path*, with the producer IR at *ir_path* when given."""
    ir = json.loads(Path(ir_path).read_text(encoding="utf-8")) if ir_path else None
    return OdiMiner(path, object_name, ir).mine()
