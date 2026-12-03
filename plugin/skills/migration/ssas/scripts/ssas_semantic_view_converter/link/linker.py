"""Logical tables and relationships: measure groups, dimension roles, reference links and snowflaked tables."""

from __future__ import annotations

from ..model import semantic as sm
from ..model.cube import Attribute, ColumnRef, CubeDimension, Dimension, MeasureGroup, MeasureGroupDimension
from ..model.naming import sql_name
from ..model.state import CompileState
from ..tsql import XS_TYPES
from .descriptions import attribute_description, table_description
from .member_checks import register_check
from .member_text import caption_expression, guesses_money, is_converted_caption, is_text_source
from .member_text import expression as member_expression
from .physical import PhysicalLayer


class StructureBuilder:
    def __init__(self, state: CompileState, physical: PhysicalLayer):
        self.s = state
        self.physical = physical

    def build(self) -> None:
        for measure_group in self.s.cube.measure_groups.values():
            self._add_fact_table(measure_group)
        groups = [
            measure_group
            for measure_group in self.s.cube.measure_groups.values()
            if measure_group.id in self.s.fact_alias
        ]
        self._link(groups, "Regular", self.link_regular)
        self._link(groups, "Reference", self.link_reference)
        self._link_remaining(groups)

    def _link(self, groups: list[MeasureGroup], kind: str, method) -> None:
        for measure_group in groups:
            for measure_group_dimension in measure_group.dimensions:
                if measure_group_dimension.kind == kind:
                    method(measure_group, measure_group_dimension)

    def _link_remaining(self, groups: list[MeasureGroup]) -> None:
        for measure_group in groups:
            for measure_group_dimension in measure_group.dimensions:
                if measure_group_dimension.kind == "Fact":
                    self.link_fact(measure_group, measure_group_dimension)
                elif measure_group_dimension.kind not in ("Regular", "Reference", "ManyToMany"):
                    self.s.issue(
                        "error",
                        "dimension_usage",
                        f"{measure_group.name}/{measure_group_dimension.cube_dimension_id}",
                        f"{measure_group_dimension.kind} dimension usage is not supported",
                    )

    def _add_fact_table(self, measure_group: MeasureGroup) -> None:
        if not measure_group.fact_table_id or measure_group.fact_table_id not in self.s.view_for_table:
            self.s.issue(
                "error",
                "measure_group",
                measure_group.name,
                "No DSV table binding found for this measure group; skipped",
            )
            return
        for p in measure_group.partitions:
            if p.binding == "QueryBinding":
                self.s.issue(
                    "warning",
                    "partition",
                    f"{measure_group.name}/{p.name}",
                    "Partition uses a query binding; the fact view reads the whole DSV table instead. "
                    "Check the partition query filters.",
                )
        fact_table = self.s.db.dsv_tables[measure_group.fact_table_id]
        pk = [self.s.col_of(ColumnRef(fact_table.id, c)) for c in fact_table.primary_key]
        alias = sql_name(measure_group.name)
        description = measure_group.description or table_description(alias, "fact")
        alias = self.s.add_table(
            alias,
            self.s.view_for_table[measure_group.fact_table_id],
            pk,
            description,
            measure_group.fact_table_id,
            "fact",
            self.s.view_columns[measure_group.fact_table_id],
        )
        self.s.fact_alias[measure_group.id] = alias

    def ensure_dimension_table(self, cube_dim_id: str, granularity: str | None) -> str | None:
        from .linker_tables import ensure_dimension_table

        return ensure_dimension_table(self, cube_dim_id, granularity)

    def ensure_outrigger(self, cd: CubeDimension, alias: str, key_table: str, table_id: str) -> str | None:
        key = (cd.id, table_id)
        if key in self.s.outriggers:
            return self.s.outriggers[key]
        rel = next(
            (r for r in self.s.db.dsv_relationships if r.child_table == key_table and r.parent_table == table_id), None
        )
        if rel is None:
            self.s.issue(
                "error",
                "dimension",
                cd.name,
                f"Attributes come from {table_id} but there is no DSV relationship from {key_table}; "
                "those attributes were skipped",
            )
            self.s.outriggers[key] = None
            return None
        parent = self.s.db.dsv_tables[table_id]
        pk = [self.s.col_of(ColumnRef(table_id, c)) for c in rel.parent_columns]
        out_alias = self.s.add_table(
            f"{alias}__{sql_name(parent.db_table or table_id)}",
            self.s.view_for_table[table_id],
            pk,
            f"Snowflaked table of the {cd.name} dimension.",
            table_id,
            "outrigger",
            self.s.view_columns[table_id],
        )
        child_cols = [self.s.col_of(ColumnRef(key_table, c)) for c in rel.child_columns]
        self.s.add_relationship(alias, child_cols, out_alias, pk)
        self.s.outriggers[key] = out_alias
        return out_alias

    def emit_attributes(
        self, cd: CubeDimension, dim: Dimension, alias: str, key_table: str, attribute_ids: list[str]
    ) -> None:
        from .linker_tables import emit_attributes

        emit_attributes(self, cd, dim, alias, key_table, attribute_ids)

    def key_dimensions(self, cube_dim_id: str, attribute_id: str) -> list[str] | None:
        """Dimensions on the attribute's key columns, for ordering window metrics numerically.

        The attribute's own dimension shows its name column when it has one, which sorts as text.
        """
        cache_key = (cube_dim_id, attribute_id)
        if cache_key in self.s.key_dimension_names:
            return self.s.key_dimension_names[cache_key]
        own = self.s.dimension_names.get(cache_key)
        target = self.s.attribute_tables.get(cache_key)
        if own is None or target is None:
            return None
        cd, dim = self.s.cube_dim(cube_dim_id)
        a = dim.attributes[attribute_id]
        if not a.has_separate_name and len(a.key_columns) == 1 and not self.converts_caption(a):
            self.s.key_dimension_names[cache_key] = [own]
            return [own]
        names = []
        for index, ref in enumerate(a.key_columns):
            if ref.table_id != a.display_column.table_id:
                return None
            column = self.s.col_of(ref)
            xs_type = self.s.db.column_xs_type(ref)
            name = self.s.safe_name(target, _key_name(a, self.s.db.column_name(ref)), column)
            self.s.tables[target].dimensions.append(
                sm.Dimension(
                    name=name,
                    expr=member_expression(
                        f"{target}.{column}",
                        a.key_items[index] if index < len(a.key_items) else None,
                        is_text_source(xs_type),
                    ),
                    description=f"Key of {a.name} in the {cd.name} dimension; use it to sort or compare periods.",
                    time=XS_TYPES.get(xs_type) == "date",
                )
            )
            names.append(f"{target}.{name}")
        self.s.key_dimension_names[cache_key] = names
        if not a.has_separate_name and len(names) == 1:
            self.s.caption_keys.update(names)
        return names

    def converts_caption(self, a: Attribute) -> bool:
        """SSAS renders this attribute's member name as text from a non-string value."""
        ref = a.display_column
        return is_converted_caption(a.display_item, self.s.db.column_xs_type(ref), self.s.source_type(ref))

    def caption(self, target: str, column: str, a: Attribute) -> str:
        ref = a.display_column
        xs_type, sql_type = self.s.db.column_xs_type(ref), self.s.source_type(ref)
        if guesses_money(a.display_item, xs_type, sql_type):
            self.s.unknown_decimal_captions.add(f"{ref.table_id}.{self.s.db.column_name(ref)}")
        return caption_expression(f"{target}.{column}", a.display_item, xs_type, sql_type)

    def link_regular(self, measure_group: MeasureGroup, measure_group_dimension: MeasureGroupDimension) -> None:
        cd, _ = self.s.cube_dim(measure_group_dimension.cube_dimension_id)
        alias = self.ensure_dimension_table(
            measure_group_dimension.cube_dimension_id, measure_group_dimension.granularity_attribute_id
        )
        if alias is None:
            return
        fact_cols = [self.s.col_of(r) for r in measure_group_dimension.fact_columns]
        pk = self.s.tables[alias].primary_key
        if len(fact_cols) != len(pk):
            self.s.issue(
                "error",
                "relationship",
                f"{measure_group.name}/{cd.name}",
                f"Fact key has {len(fact_cols)} columns but the dimension key has {len(pk)}; relationship skipped",
            )
            return
        if measure_group_dimension.null_processing == "UnknownMember":
            self.s.review_notes.append(
                f"{measure_group.name}: rows with a NULL {cd.name} key count under the Unknown member in SSAS; here they show "
                f"a NULL {cd.name}."
            )
        self.s.add_relationship(self.s.fact_alias[measure_group.id], fact_cols, alias, pk)

    def link_fact(self, measure_group: MeasureGroup, measure_group_dimension: MeasureGroupDimension) -> None:
        """Expose a degenerate dimension's attributes from its owning fact table."""
        fact = self.s.fact_alias.get(measure_group.id)
        if fact is None:
            return
        cd, dim = self.s.cube_dim(measure_group_dimension.cube_dimension_id)
        source = self.s.db.dsv_tables.get(measure_group.fact_table_id or "")
        if source is None:
            return
        emitted = 0
        for a in dim.attributes.values():
            if not a.visible and not self.s.o.include_hidden_attributes:
                continue
            ref = a.display_column
            if ref.table_id != source.id or ref.column_id not in source.columns:
                continue
            column = self.s.col_of(ref)
            name = self.s.safe_name(fact, sql_name(a.name), column)
            notes = [f"SSAS [{cd.name}].[{a.name}]", "degenerate dimension"]
            description = a.description or attribute_description(cd, dim, a)
            register_check(self, a, fact)
            self.s.tables[fact].dimensions.append(
                sm.Dimension(
                    name=name,
                    expr=self.caption(fact, column, a),
                    description=f"{description} ({'; '.join(notes)})",
                )
            )
            self.s.dimension_names.setdefault((cd.id, a.id), f"{fact}.{name}")
            self.s.attribute_tables.setdefault((cd.id, a.id), fact)
            emitted += 1
        if emitted == 0:
            self.s.issue(
                "error",
                "dimension_usage",
                f"{measure_group.name}/{cd.name}",
                "Fact dimension has no attributes bound to its fact table",
            )

    def link_reference(self, measure_group: MeasureGroup, measure_group_dimension: MeasureGroupDimension) -> None:
        cd, _ = self.s.cube_dim(measure_group_dimension.cube_dimension_id)
        intermediate_cd_id, intermediate_attr_id = _intermediate_ids(measure_group, measure_group_dimension, cd)
        icd, idim = self.s.cube_dim(intermediate_cd_id)
        inter = self.s.dim_tables.get((icd.id, idim.key_attribute.id)) or self.ensure_dimension_table(icd.id, None)
        target = self.ensure_dimension_table(cd.id, measure_group_dimension.granularity_attribute_id)
        if inter is None or target is None:
            return
        iattr = idim.attributes[intermediate_attr_id]
        itable = iattr.key_columns[0].table_id
        inter_table = self.s.tables[inter].source_table_id
        child, child_cols = inter, [self.s.col_of(k) for k in iattr.key_columns]
        if itable != inter_table:
            key_ids = [k.column_id for k in iattr.key_columns]
            rel = next(
                (
                    r
                    for r in self.s.db.dsv_relationships
                    if r.child_table == inter_table and r.parent_table == itable and r.parent_columns == key_ids
                ),
                None,
            )
            if rel is not None:
                child_cols = [self.s.col_of(ColumnRef(inter_table, c)) for c in rel.child_columns]
            else:
                outrigger = self.ensure_outrigger(icd, inter, inter_table, itable)
                if outrigger is None:
                    return
                child = outrigger
        self.s.add_relationship(child, child_cols, target, self.s.tables[target].primary_key)

    def attribute(self, cube_dim_id: str, attribute_id: str) -> Attribute:
        return self.s.cube_dim(cube_dim_id)[1].attributes[attribute_id]


def _key_name(a: Attribute, column_name: str) -> str:
    """<NAME>_KEY for the native key, <NAME>_VALUE when the caption already ends in _KEY."""
    base = sql_name(a.name)
    if len(a.key_columns) > 1:
        return f"{base}_KEY_{sql_name(column_name)}"
    return f"{base}_VALUE" if base.endswith("_KEY") else f"{base}_KEY"


def _intermediate_ids(
    measure_group: MeasureGroup, measure_group_dimension: MeasureGroupDimension, cd: CubeDimension
) -> tuple[str, str]:
    """The intermediate cube dimension and granularity attribute every Reference dimension names."""
    if (
        measure_group_dimension.intermediate_cube_dimension_id is None
        or measure_group_dimension.intermediate_attribute_id is None
    ):
        raise ValueError(
            f"Reference dimension {cd.name} in {measure_group.name} has no intermediate dimension; "
            "set its IntermediateCubeDimensionID in the cube definition"
        )
    return measure_group_dimension.intermediate_cube_dimension_id, measure_group_dimension.intermediate_attribute_id
