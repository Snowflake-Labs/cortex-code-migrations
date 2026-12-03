"""Mutable state the compiler stages share while they turn one cube into semantic views."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..model import semantic as sm
from .contracts import Issue, Options
from .cube import ColumnRef, Cube, CubeDimension, Dimension, MdDatabase, MemberDataItem
from .graph import JoinEdge, reach
from .naming import BRIDGE_PREFIX, Namer, QuotedIdent, is_bridge_table
from .vocabulary import CheckColumn, GapKind


@dataclass
class LogicalTable:
    alias: str
    view: str  # fully qualified view name
    primary_key: list[str]
    description: str
    source_table_id: str
    kind: str  # fact | dimension | outrigger | grain | bridge
    columns: list[str] = field(default_factory=list)
    names: set[str] = field(default_factory=set)  # semantic names already used on this table
    dimensions: list[sm.Dimension] = field(default_factory=list)
    facts: list[sm.Fact] = field(default_factory=list)
    metrics: list[sm.Metric] = field(default_factory=list)


# A quoted literal matches first so a format string such as 'HH24:MI:SS.FF3' is never read as a reference.
_REF = re.compile(r"'(?:[^']|'')*'|\b([A-Za-z_][A-Za-z0-9_$]*)\.([A-Za-z_][A-Za-z0-9_$]*)\b")


def table_refs(expr: str) -> set[str]:
    """Logical tables an expression refers to through `<table>.<name>`."""
    return {m.group(1) for m in _REF.finditer(expr) if m.group(1)}


class CompileState:
    def __init__(self, db: MdDatabase, options: Options, cube: Cube):
        self.db = db
        self.o = options
        self.cube = cube
        self.n = Namer(options.quoted_identifiers)
        self._indexes()
        self._plans()

    def _indexes(self) -> None:
        self.issues: list[Issue] = []
        self.views: dict[str, str] = {}  # view name -> DDL
        self.view_for_table: dict[str, QuotedIdent] = {}  # DSV table id -> fully qualified view
        self.view_columns: dict[str, list[str]] = {}  # DSV table id -> output columns
        self.fact_row_ids: set[str] = set()  # DSV table ids whose view adds a row id
        self.tables: dict[str, LogicalTable] = {}
        self.relationships: list[JoinEdge] = []
        self.dimension_names: dict[tuple[str, str], str] = {}  # (cube dim id, attribute id) -> TABLE.NAME
        self.key_dimension_names: dict[tuple[str, str], list[str]] = {}
        # TABLE.NAME of native keys whose caption only renders that key as text: one member, two types.
        self.caption_keys: set[str] = set()
        self.unknown_decimal_captions: set[str] = set()  # TABLE.COLUMN read as numeric for want of a source type
        self.metric_ref: dict[str, str] = {}  # SSAS measure name -> TABLE.NAME or NAME
        self.source_metric_metadata: dict[str, dict[str, str | None]] = {}
        self.view_metrics: list[sm.Metric] = []  # derived metrics with no table prefix
        self.validation: list[str] = []
        self.case_merges: dict[str, list[tuple[str, MemberDataItem]]] = {}  # DSV table id -> folded columns
        self.null_folds: dict[str, list[str]] = {}  # DSV table id -> text columns SSAS stores NULL as ''
        self.fact_alias: dict[str, str] = {}  # measure group id -> alias
        self.dim_tables: dict[tuple[str, str], str | None] = {}
        self.outriggers: dict[tuple[str, str], str | None] = {}
        self.attribute_tables: dict[tuple[str, str], str] = {}  # (cube dim id, attribute id) -> alias

    def _plans(self) -> None:
        self.fact_bridges: dict[str, set[str]] = {}  # fact alias -> bridge aliases it slices through
        # bridge -> [(shared table, member table, cube dim)]; a joint bridge lists every member it carries
        self.bridge_targets: dict[str, list[tuple[str, str, str]]] = {}
        self.flattened: list[dict] = []  # semi-additive metrics flattened over a bridged attribute
        self.flattened_parent_child: set[tuple[str, str]] = set()  # (dimension, parent attribute) turned into levels
        self.nonempty_metrics: dict[str, dict] = {}
        self.member_identities: dict[str, list[str]] = {}
        self.window_grains: dict[str, list[str]] = {}
        self.ytd_plan: list[dict] = []
        self.ytd_hierarchy_rules: dict[str, str] = {}  # member -> R2/R3 rule that resolved its hierarchy
        self.period_plan: list[dict] = []  # prior-period member mappings, not semantic metrics
        self.prior_plan: list[dict] = []  # ParallelPeriod levels for the period-domain family
        self.bridge_plan: list[dict] = []
        self.rate_like_measures: list[str] = []
        self.review_notes: list[str] = []  # facts the AI step turns into instructions
        self.metric_parity: list[tuple[str, str, str]] = []  # (alias, metric, aggregate over the physical view)
        self.unconverted: list[dict] = []  # measures and calculated members left for a person
        self.counts = {"converted_metrics": 0, "derived_metrics": 0, "window_metrics": 0, "calculated_members": 0}

    def issue(self, severity: str, category: str, obj: str, message: str) -> None:
        self.issues.append(Issue(severity, category, obj, message))

    def not_converted(self, kind: str, obj: str, message: str, evidence: str, table: str | None = None) -> None:
        """An item the converter could not express; it becomes an error and a gap for the AI step."""
        self.issue("error", "measure" if kind == GapKind.UNCONVERTED_MEASURE else "calculated_member", obj, message)
        self.unconverted.append({"kind": kind, "object": obj, "message": message, "evidence": evidence, "table": table})

    def fq(self, name: str) -> QuotedIdent:
        return QuotedIdent(f"{self.o.target_database}.{self.o.target_schema}.{name}")

    def cube_dim(self, cube_dim_id: str) -> tuple[CubeDimension, Dimension]:
        cd = self.cube.dimensions[cube_dim_id]
        return cd, self.db.dimensions[cd.dimension_id]

    def source_type(self, ref: ColumnRef) -> str | None:
        """The mapping's relational type for a column binding; None when it is not given."""
        mapping = self.o.target_mapping
        table = self.db.dsv_tables.get(ref.table_id)
        if mapping is None or table is None or not mapping.source_types:
            return None
        return mapping.source_types.get(f"{table.db_table or table.id}.{self.db.column_name(ref)}".upper())

    def col_of(self, ref: ColumnRef) -> str:
        return self.n.col(self.db.column_name(ref))

    def add_view(self, name: str, ddl: str) -> None:
        if self.views.get(name, ddl) != ddl:
            raise ValueError(f"Two different definitions were generated for view {name}")
        self.views[name] = ddl

    def unique_alias(self, alias: str) -> str:
        base, i = alias, 2
        while alias in self.tables:
            alias = f"{base}_{i}"
            i += 1
        return alias

    def add_table(
        self,
        alias: str,
        view: str,
        pk: list[str],
        description: str,
        source_table_id: str,
        kind: str,
        columns: list[str],
    ) -> str:
        alias = self.unique_alias(alias)
        if kind != "bridge" and is_bridge_table(alias):
            self.issue(
                "warning",
                "naming",
                alias,
                f"The alias starts with {BRIDGE_PREFIX} and is treated as a many-to-many bridge by the generated "
                "YTD and prior-period families; rename the source table if it is not one",
            )
        self.tables[alias] = LogicalTable(alias, view, pk, description, source_table_id, kind, columns)
        if pk:
            self.validation.append(
                f"-- {alias}: primary key must be unique\n"
                f"SELECT '{alias}' AS logical_table, COUNT(*) AS {CheckColumn.DUPLICATE_KEYS} FROM (\n"
                f"  SELECT {', '.join(pk)} FROM {view} GROUP BY {', '.join(pk)} HAVING COUNT(*) > 1);"
            )
        return alias

    def add_relationship(self, child: str, child_cols: list[str], parent: str, parent_cols: list[str]) -> None:
        if any(r.child == child and r.child_columns == child_cols and r.parent == parent for r in self.relationships):
            return
        name = f"{child}_TO_{parent}"
        existing = {r.name for r in self.relationships}
        base, i = name, 2
        while name in existing:
            name = f"{base}_{i}"
            i += 1
        self.relationships.append(JoinEdge(name, child, child_cols, parent, parent_cols))
        joins = " AND ".join(f"c.{cc} = p.{pc}" for cc, pc in zip(child_cols, parent_cols))
        null_check = " AND ".join(f"p.{pc} IS NULL" for pc in parent_cols)
        self.validation.append(
            f"-- {name}: foreign-key orphan check\n"
            f"SELECT '{name}' AS relationship, COUNT(*) AS {CheckColumn.ORPHAN_ROWS} FROM (\n"
            f"  SELECT 1 FROM {self.tables[child].view} c LEFT JOIN {self.tables[parent].view} p ON {joins}\n"
            f"  WHERE {null_check});"
        )

    def safe_name(self, alias: str, name: str, own_column: str | None = None, alternative: str | None = None) -> str:
        """A semantic name unique on the table that does not shadow one of its columns.

        A dimension or metric named like a column hides that column from every other expression
        on the table, which would silently change them.
        """
        t = self.tables[alias]
        cols = {c.strip('"').upper() for c in t.columns}
        own = own_column.strip('"').upper() if own_column else None
        candidate = name
        if candidate.upper() in cols and candidate.upper() != own:
            candidate = alternative or f"{name}_ATTR"
        base, i = candidate, 2
        while candidate.upper() in t.names or (candidate.upper() in cols and candidate.upper() != own):
            candidate = f"{base}_{i}"
            i += 1
        t.names.add(candidate.upper())
        return candidate

    def reserve_view_metric(self, name: str) -> str:
        """A derived-metric name; it may not repeat any metric name, derived or on a table."""
        used = {m.name.upper() for m in self.view_metrics}
        used |= {m.name.upper() for t in self.tables.values() for m in t.metrics}
        base, i = name, 2
        while name.upper() in used:
            name = f"{base}_{i}"
            i += 1
        return name

    def reachable(self, start: str) -> set[str]:
        """Logical tables reachable from a table by following relationships (child -> parent)."""

        def parents(node: str) -> list[str]:
            return [r.parent for r in self.relationships if r.child == node]

        return reach(parents(start), parents)
