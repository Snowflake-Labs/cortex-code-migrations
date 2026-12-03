"""Prior-period member mappings over an ordered calendar hierarchy, when the hierarchy can be proven."""

from __future__ import annotations

from ...link.linker import StructureBuilder
from ...model.cube import Attribute, CubeDimension, Dimension
from ...model.naming import sql_name
from ...model.state import CompileState
from ...read.mdx import CalcMember
from .mapping import mapping_view
from .selection import calendar_levels


class PeriodPlanner:
    def __init__(self, state: CompileState, linker: StructureBuilder):
        self.s = state
        self.linker = linker

    def build(self, cm: CalcMember, base: str, cd: CubeDimension, dim: Dimension, levels: list[Attribute]) -> bool:
        """Return false without emitting a plan when structure or order is unprovable."""
        selected = calendar_levels(self.s, cm, base, cd, dim, levels)
        if selected is None:
            return False
        keys = [self.linker.key_dimensions(cd.id, attr.id) for attr in selected]
        exposed = [item for item in keys if item and len(item) == 1]
        if len(exposed) != len(keys):
            return False
        self._record(cm, base, cd, dim, selected, exposed)
        return True

    def _record(
        self,
        cm: CalcMember,
        base: str,
        cd: CubeDimension,
        dim: Dimension,
        selected: list[Attribute],
        keys: list[list[str]],
    ) -> None:
        hierarchy = dim.hierarchy_named(cm.hierarchy)
        source = self.s.view_for_table[selected[0].key_columns[0].table_id]
        entries, checks = self._levels(
            cm, cd, hierarchy, source, selected, keys, unknown=dim.unknown_member == "Visible"
        )
        self.s.period_plan.append(
            {
                "name": self._unique_name(sql_name(cm.name)),
                "ssas_name": cm.name,
                "source_metric": base,
                "source": "prior_period",
                "offset": cm.offset,
                "cube_dimension": cd.name,
                "hierarchy": cm.hierarchy,
                "levels": entries,
                "checks": checks,
            }
        )
        self.s.issue(
            "warning",
            "calculated_member",
            cm.name,
            "Mapped by prior-period member views (period_plan.json), not a semantic-view metric. Run the period "
            "validation checks before use; group at a planned Year/Quarter/Month grain only. "
            "The All/grand total (NA in SSAS) and day grain are unsupported; missing prior members "
            "and missing prior measures remain NULL, never zero.",
        )

    def _levels(
        self,
        cm: CalcMember,
        cd: CubeDimension,
        hierarchy,
        source: str,
        selected: list[Attribute],
        keys: list[list[str]],
        unknown: bool = False,
    ) -> tuple[list[dict], list[dict]]:
        all_dimensions = list(
            dict.fromkeys(
                ref for attr, key in zip(selected, keys) for ref in [self.s.dimension_names[(cd.id, attr.id)], key[0]]
            )
        )
        entries: list[dict] = []
        checks: list[dict] = []
        parent_view = None
        for index, (attr, key) in enumerate(zip(selected, keys)):
            view_name = (
                f"{self.s.o.view_prefix}PERIOD_{sql_name(cd.name)}_{sql_name(cm.hierarchy or '')}_"
                f"{sql_name(attr.name)}_PRIOR_{cm.offset}"
            )
            view = self.s.fq(view_name)
            ddl, proof = mapping_view(self.s, source, selected, index, parent_view, view, cm.offset, unknown)
            checks.extend(
                {"sql": sql, "expected": 0, "message": "Prior-period mapping validation failed; review the hierarchy"}
                for sql in proof
            )
            if view_name not in self.s.views:
                self.s.add_view(view_name, ddl)
            self.s.validation.extend(sql for sql in proof if sql not in self.s.validation)
            level_name = hierarchy.level_names[index] if hierarchy and hierarchy.level_names else attr.name
            entries.append(
                {
                    "level": level_name,
                    "mapping_view": view,
                    "dimension": self.s.dimension_names[(cd.id, attr.id)],
                    "key_dimension": key[0],
                    "key_column": "CURRENT_KEY",
                    "prior_column": "PRIOR_KEY",
                    "all_level_dimensions": all_dimensions[:],
                }
            )
            parent_view = view
        return entries, checks

    def _unique_name(self, name: str) -> str:
        used = {entry["name"] for entry in self.s.period_plan}
        candidate, suffix = self.s.reserve_view_metric(name), 2
        while candidate in used:
            candidate = self.s.reserve_view_metric(f"{name}_{suffix}")
            suffix += 1
        return candidate
