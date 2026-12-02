"""Facts, metrics and MDX calculated members.

Semantic-view rules that shape this module:
  * window metrics cannot be referenced by other metrics, facts, or dimensions;
  * a metric with NON ADDITIVE BY can only be used inside derived metrics;
so scalar combinations of measures are derived metrics, and windows are built on table metrics only.
"""

from __future__ import annotations

import re

from ..link.linker import StructureBuilder
from ..model import semantic as sm
from ..model.cube import CubeDimension, Dimension, Measure, MeasureGroup, MeasureGroupDimension
from ..model.levels import has_calendar_levels
from ..model.naming import sql_name
from ..model.state import CompileState
from ..model.vocabulary import GapKind
from ..read.mdx import CalcMember, parse_script
from ..tsql import XS_TYPES
from .measures_aggregate import add_calculated, add_measure


class MeasureBuilder:
    def __init__(self, state: CompileState, linker: StructureBuilder):
        self.s = state
        self.linker = linker
        self.non_additive: set[str] = set()  # metric refs with NON ADDITIVE BY
        self.underlying: dict[str, str] = {}  # calculated alias -> the table metric it repeats
        self.members: list[CalcMember] = []

    def build(self) -> None:
        for measure_group in self.s.cube.measure_groups.values():
            alias = self.s.fact_alias.get(measure_group.id)
            if alias is not None:
                for m in measure_group.measures:
                    self._measure(measure_group, alias, m)
        self._facts()
        self._calculated_members()

    # ------------------------------------------------------------------ facts
    def _facts(self) -> None:
        """Numeric non-key fact columns, as row-level facts; key columns stay out of the model."""
        for alias, table in self.s.tables.items():
            if table.kind != "fact":
                continue
            source = self.s.db.dsv_tables.get(table.source_table_id)
            if source is None:
                continue
            keys = {c.upper() for c in table.primary_key}
            keys |= {c.upper() for r in self.s.relationships if r.child == alias for c in r.child_columns}
            for column in source.columns.values():
                if not column.db_name or XS_TYPES.get(column.xs_type) != "number":
                    continue
                col = self.s.n.col(column.db_name)
                if col.upper() in keys or col.strip('"').upper() in keys:
                    continue
                name = self.s.safe_name(alias, sql_name(column.db_name), col)
                if column.description:
                    description = column.description
                else:
                    description = f"Row-level {column.db_name} from {alias}."
                table.facts.append(sm.Fact(name=name, expr=f"{alias}.{col}", description=description))

    # --------------------------------------------------------------- measures

    def _measure(self, measure_group: MeasureGroup, alias: str, m: Measure) -> None:
        add_measure(self, measure_group, alias, m)

    def _calculated_member(self, cm: CalcMember) -> None:
        add_calculated(self, cm)

    def _time_keys(self, measure_group: MeasureGroup) -> list[str] | None:
        """Key dimensions of the measure group's time dimension, at the grain the measure group uses."""
        candidates: list[tuple[CubeDimension, Dimension, MeasureGroupDimension]] = []
        for d in measure_group.dimensions:
            if d.kind != "Regular":
                continue
            cd, dim = self.s.cube_dim(d.cube_dimension_id)
            if dim.dimension_type == "Time":
                candidates.insert(0, (cd, dim, d))
            elif has_calendar_levels(dim):
                candidates.append((cd, dim, d))
            elif any(w in (dim.name + " " + cd.name).lower() for w in ("date", "time", "calendar", "period")):
                candidates.append((cd, dim, d))
        for cd, dim, d in candidates:
            keys = self.linker.key_dimensions(cd.id, d.granularity_attribute_id or dim.key_attribute.id)
            if keys:
                return keys
        return None

    def _calculated_members(self) -> None:
        self.members = parse_script(self.s.cube.mdx_script)
        self.s.counts["calculated_members"] = len(self.members)
        seen: set[str] = set()
        for cm in self.members:
            self._report_script_oddities(cm, seen)
            self._calculated_member(cm)

    def _report_script_oddities(self, cm: CalcMember, seen: set[str]) -> None:
        for chunk in cm.ignored_properties:
            self.s.issue("warning", "calculated_member", cm.name, f"Unrecognised property '{chunk}' was ignored")
        if cm.name.lower() in seen:
            self.s.issue(
                "warning",
                "calculated_member",
                cm.name,
                "The name is defined more than once in the MDX script; review which definition SSAS applies",
            )
        seen.add(cm.name.lower())

    def _gap(self, cm: CalcMember, reason: str, table: str | None = None) -> None:
        expression = re.sub(r"\s+", " ", cm.expression)
        self.s.not_converted(
            GapKind.UNCONVERTED_CALCULATED_MEMBER,
            cm.name,
            reason,
            f"CREATE MEMBER [Measures].[{cm.name}] AS {expression}",
            table,
        )

    def _add_derived(self, cm: CalcMember, name: str, expr: str, description: str, meta: str) -> None:
        text = f"{description} ({meta})" if description else meta
        self.s.view_metrics.append(
            sm.Metric(
                name=name,
                expr=expr,
                description=text,
                synonyms=[cm.name] if cm.name.upper() != name.upper() else [],
                private=not cm.visible,
            )
        )
        self.s.metric_ref[cm.name] = name
        self.s.counts["derived_metrics"] += 1

    def _table_metric_base(self, cm: CalcMember) -> str | None:
        """The table metric a window can aggregate; windows can't use derived or semi-additive metrics."""
        if len(set(cm.measures)) != 1:
            return None
        base = self.underlying.get(cm.measures[0], self.s.metric_ref[cm.measures[0]])
        if "." not in base or base in self.non_additive:
            return None
        return base

    def _add_window(self, cm: CalcMember, alias: str, expr: str, description: str, meta: str) -> None:
        name = self.s.safe_name(alias, sql_name(cm.name))
        # SSAS returns NA/NULL for these at a total or non-time slice; say so where analysts read it.
        meta = f"{meta}; no value at a total or without the period grain (NA in SSAS)"
        self.s.tables[alias].metrics.append(
            sm.Metric(
                name=name,
                expr=expr,
                description=f"{description} ({meta})" if description else meta,
                synonyms=[cm.name] if cm.name.upper() != name.upper() else [],
                private=not cm.visible,
            )
        )
        self.s.metric_ref[cm.name] = f"{alias}.{name}"
        self.s.counts["window_metrics"] += 1

    def _levels(self, cm: CalcMember):
        cd = self.s.cube.dimension_named(cm.cube_dimension)
        if cd is None:
            return None, None, []
        dim = self.s.db.dimensions[cd.dimension_id]
        hier = dim.hierarchy_named(cm.hierarchy)
        levels = [dim.attributes[i] for i in hier.level_attribute_ids if i in dim.attributes] if hier else []
        return cd, dim, levels

    def _unknown_dimension(self, cm: CalcMember) -> str:
        roles = [
            cd.name
            for cd in self.s.cube.dimensions.values()
            if self.s.db.dimensions[cd.dimension_id].name == cm.cube_dimension
        ]
        if roles:
            return (
                f"[{cm.cube_dimension}] is a database dimension with several roles in this cube "
                f"({', '.join(roles)}); pick the role the member means"
            )
        return f"Cube dimension [{cm.cube_dimension}] not found"

    def _hierarchy_hint(self, cm: CalcMember) -> str:
        cd = self.s.cube.dimension_named(cm.cube_dimension)
        if cd is None:
            return ""
        hierarchies = [h.name for h in self.s.db.dimensions[cd.dimension_id].hierarchies]
        folder = cm.properties.get("DISPLAY_FOLDER")
        siblings = sorted(
            {
                o.hierarchy
                for o in self.members
                if o is not cm
                and o.hierarchy
                and folder
                and o.cube_dimension == cm.cube_dimension
                and o.properties.get("DISPLAY_FOLDER") == folder
            }
        )
        hint = f". Hierarchies of [{cm.cube_dimension}]: {', '.join(hierarchies) or 'none'}"
        if siblings:
            hint += f"; members in the same display folder use {', '.join(siblings)}"
        return hint
