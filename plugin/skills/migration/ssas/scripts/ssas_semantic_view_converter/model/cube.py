"""In-memory model of an SSAS Multidimensional database, as read from ASSL/XMLA."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ColumnRef:
    table_id: str
    column_id: str


@dataclass(frozen=True)
class MemberDataItem:
    data_type: str | None = None
    trimming: str = "Right"
    format: str | None = None
    collation: str | None = None  # resolved: DataItem, else dimension, else database; None is the SSAS default
    null_processing: str = "Automatic"  # Automatic behaves as ZeroOrBlank for dimension attributes

    @property
    def text_trimming(self) -> str:
        return self.trimming if self.data_type in {"Char", "WChar"} else "None"

    @property
    def is_text(self) -> bool:
        return self.data_type in {"Char", "WChar"}

    @property
    def case_insensitive(self) -> bool:
        """SSAS compares members case-insensitively unless the collation says _CS or _BIN."""
        name = (self.collation or "").upper()
        return "_CS" not in name and "_BIN" not in name


@dataclass
class Attribute:
    id: str
    name: str
    key_columns: list[ColumnRef]
    name_column: ColumnRef | None
    is_key: bool
    visible: bool
    display_folder: str | None
    related_attribute_ids: list[str] = field(default_factory=list)
    description: str | None = None
    attr_type: str | None = None
    order_by: str = "Key"
    usage: str = "Regular"
    unary_operator_column: ColumnRef | None = None
    custom_rollup_column: ColumnRef | None = None
    custom_rollup_properties_column: ColumnRef | None = None
    # Preserve non-column bindings too: absence of a ColumnRef does not mean no rollup.
    rollup_bindings: dict[str, str] = field(default_factory=dict)
    key_items: list[MemberDataItem] = field(default_factory=list)
    name_item: MemberDataItem | None = None

    @property
    def display_item(self) -> MemberDataItem | None:
        return self.name_item if self.name_column is not None else (self.key_items[0] if self.key_items else None)

    @property
    def display_column(self) -> ColumnRef:
        return self.name_column or self.key_columns[0]

    @property
    def has_separate_name(self) -> bool:
        if self.name_column is None:
            return False
        key_mode = self.key_items[0].text_trimming if self.key_items else "None"
        name_mode = self.name_item.text_trimming if self.name_item else "None"
        return self.name_column != self.key_columns[0] or key_mode != name_mode


@dataclass
class Hierarchy:
    name: str
    level_attribute_ids: list[str]
    level_names: list[str] = field(default_factory=list)
    hide_member_if: list[str] = field(default_factory=list)


@dataclass
class Dimension:
    id: str
    name: str
    attributes: dict[str, Attribute] = field(default_factory=dict)
    hierarchies: list[Hierarchy] = field(default_factory=list)
    has_security: bool = False
    description: str | None = None
    unknown_member: str = "None"
    dimension_type: str | None = None

    @property
    def key_attribute(self) -> Attribute:
        for a in self.attributes.values():
            if a.is_key:
                return a
        raise ValueError(f"Dimension {self.name} has no key attribute")

    def closure(self, attribute_id: str) -> list[str]:
        """The attribute plus every attribute reachable through attribute relationships."""
        seen, stack = [], [attribute_id]
        while stack:
            aid = stack.pop()
            if aid in seen or aid not in self.attributes:
                continue
            seen.append(aid)
            stack.extend(self.attributes[aid].related_attribute_ids)
        return seen

    def hierarchy_named(self, name: str | None) -> Hierarchy | None:
        return next((h for h in self.hierarchies if h.name == name), None)


@dataclass
class CubeDimension:
    id: str
    name: str
    dimension_id: str


@dataclass
class Measure:
    id: str
    name: str
    aggregate: str
    source: ColumnRef | None
    display_folder: str | None
    format_string: str | None
    visible: bool
    measure_expression: str | None = None
    description: str | None = None
    source_data_type: str | None = None
    null_processing: str = "Automatic"


@dataclass
class MeasureGroupDimension:
    cube_dimension_id: str
    kind: str  # Regular, Reference, ManyToMany, Fact, DataMining
    granularity_attribute_id: str | None = None
    fact_columns: list[ColumnRef] = field(default_factory=list)
    intermediate_cube_dimension_id: str | None = None
    intermediate_attribute_id: str | None = None
    intermediate_measure_group_id: str | None = None
    null_processing: str | None = None


@dataclass
class Partition:
    name: str
    binding: str
    table_id: str | None = None
    query: str | None = None


@dataclass
class MeasureGroup:
    id: str
    name: str
    fact_table_id: str | None
    measures: list[Measure] = field(default_factory=list)
    dimensions: list[MeasureGroupDimension] = field(default_factory=list)
    partitions: list[Partition] = field(default_factory=list)
    description: str | None = None


@dataclass
class Cube:
    id: str
    name: str
    dimensions: dict[str, CubeDimension] = field(default_factory=dict)
    measure_groups: dict[str, MeasureGroup] = field(default_factory=dict)
    mdx_script: str = ""
    has_cell_security: bool = False
    description: str | None = None

    def dimension_named(self, name: str | None) -> CubeDimension | None:
        return next((c for c in self.dimensions.values() if c.name == name), None)


@dataclass
class Role:
    id: str
    name: str
    members: list[str] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)


@dataclass(frozen=True, order=True)
class Feature:
    """An SSAS feature with no direct semantic-view equivalent, recorded so the report can list it."""

    kind: str
    owner: str
    name: str = ""
    detail: str = ""


@dataclass
class MdDatabase:
    name: str
    dsv_tables: dict[str, DsvTable] = field(default_factory=dict)
    dsv_relationships: list[DsvRelationship] = field(default_factory=list)
    dimensions: dict[str, Dimension] = field(default_factory=dict)
    cubes: dict[str, Cube] = field(default_factory=dict)
    roles: dict[str, Role] = field(default_factory=dict)
    features: list[Feature] = field(default_factory=list)

    def column(self, ref: ColumnRef) -> DsvColumn | None:
        table = self.dsv_tables.get(ref.table_id)
        return table.columns.get(ref.column_id) if table else None

    def column_xs_type(self, ref: ColumnRef) -> str:
        """XML-schema type of the column behind a binding; empty when the binding names no DSV column."""
        col = self.column(ref)
        return col.xs_type if col else ""

    def column_name(self, ref: ColumnRef) -> str:
        """Physical or computed column name (DbColumnName) behind a column binding."""
        col = self.column(ref)
        return col.db_name if col and col.db_name else ref.column_id


@dataclass
class DsvColumn:
    id: str
    db_name: str
    xs_type: str
    expression: str | None = None
    description: str | None = None

    @property
    def is_computed(self) -> bool:
        return self.expression is not None


@dataclass
class DsvTable:
    id: str
    db_schema: str | None
    db_table: str | None
    query: str | None = None
    columns: dict[str, DsvColumn] = field(default_factory=dict)
    primary_key: list[str] = field(default_factory=list)

    @property
    def is_named_query(self) -> bool:
        return self.query is not None


@dataclass
class DsvRelationship:
    name: str
    child_table: str
    child_columns: list[str]
    parent_table: str
    parent_columns: list[str]
