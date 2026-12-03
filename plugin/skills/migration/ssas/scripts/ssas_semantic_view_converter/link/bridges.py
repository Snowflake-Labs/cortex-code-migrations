"""Many-to-many dimensions, as bridge tables between a shared dimension and the many-to-many dimension.

SSAS resolves a many-to-many dimension through an intermediate measure group that shares a regular
dimension with the fact. The equivalent semantic-view shape, verified on Snowflake:

    FACT (shared key) -> SHARED_DIM <- BRIDGE (shared key, member key) -> M2M_DIM

The bridge is DISTINCT (shared key, member key), so that pair is a real primary key. Snowflake needs a
primary key on the fact for this path, so a fact without one gets a generated row id. Each fact sees
its member under every member the shared key links to, and the total counts each fact row once, as in SSAS."""

from __future__ import annotations

from ..model.cube import MeasureGroup, MeasureGroupDimension
from ..model.state import CompileState
from .bridge_keys import BridgeKeys
from .linker import StructureBuilder
from .physical import PhysicalLayer


class BridgeBuilder(BridgeKeys):
    def __init__(self, state: CompileState, linker: StructureBuilder, physical: PhysicalLayer):
        self.s = state
        self.linker = linker
        self.physical = physical
        self._bridges: dict[tuple, str] = {}

    def build(self) -> None:
        """Bridge every many-to-many dimension; this is the only many-to-many workflow."""
        base_reach = {alias: self.s.reachable(alias) for alias in self.s.fact_alias.values()}
        for measure_group in self.s.cube.measure_groups.values():
            if measure_group.id not in self.s.fact_alias:
                continue
            links = [
                self._link(measure_group, measure_group_dimension, base_reach[self.s.fact_alias[measure_group.id]])
                for measure_group_dimension in measure_group.dimensions
                if measure_group_dimension.kind == "ManyToMany"
            ]
            from .bridge_paths import connect_many_to_many

            connect_many_to_many(self, measure_group, [link for link in links if link is not None])

    def _link(self, measure_group: MeasureGroup, measure_group_dimension: MeasureGroupDimension, reach: set[str]):
        from .bridge_paths import link_many_to_many

        return link_many_to_many(self, measure_group, measure_group_dimension, reach)

    def _ensure_fact_key(self, fact: str) -> None:
        table = self.s.tables[fact]
        if table.primary_key:
            return
        row_id = self.physical.add_row_id(table.source_table_id)
        table.primary_key = [row_id]
        table.columns = self.s.view_columns[table.source_table_id]
        self.s.issue(
            "info",
            "many_to_many",
            fact,
            f"The fact has no primary key in the DSV; its view adds {row_id} (ROW_NUMBER) because "
            "Snowflake needs a fact key to resolve many-to-many paths.",
        )

    def _shared_regular_dimension(
        self, measure_group: MeasureGroup, inter: MeasureGroup
    ) -> tuple[str, list[str]] | None:
        """Return the finest regular dimension shared by fact and intermediate group.

        SSAS relates the two measure groups on every common key. A semantic-view
        bridge has one shared key, so choosing the first common key is unsafe:
        joining through a coarser shared key can attach members of other facts that share it.
        A candidate must carry every coarser key through a DSV relationship or
        two explicit regular group-to-key mappings. Mandatory data checks prove
        dependency and agreement with both groups. Unsupported metadata is a gap.
        """
        mine = {
            (d.cube_dimension_id, d.granularity_attribute_id) for d in measure_group.dimensions if d.kind == "Regular"
        }
        shared: list[str] = []
        for d in inter.dimensions:
            if d.kind == "Regular" and (d.cube_dimension_id, d.granularity_attribute_id) in mine:
                if d.granularity_attribute_id in (None, self.s.cube_dim(d.cube_dimension_id)[1].key_attribute.id):
                    if d.cube_dimension_id not in shared:
                        shared.append(d.cube_dimension_id)
        if len(shared) == 1:
            return shared[0], []
        if not shared:
            return None
        winners = [
            candidate
            for candidate in shared
            if all(
                candidate == other or self._key_determines(candidate, other, (measure_group, inter)) for other in shared
            )
        ]
        if len(winners) != 1:
            names = ", ".join(self.s.cube_dim(dimension_id)[0].name for dimension_id in shared)
            self.s.issue(
                "error",
                "many_to_many",
                f"{measure_group.name}/{inter.name}",
                f"Shared dimensions [{names}] are incomparable at key grain; a bridge key would be guessed.",
            )
            return None
        return winners[0], [dimension_id for dimension_id in shared if dimension_id != winners[0]]

    def _reaches(self, inter: MeasureGroup, cube_dim_id: str) -> bool:
        by_id = {d.cube_dimension_id: d for d in inter.dimensions}
        d = by_id.get(cube_dim_id)
        if d is None:
            return False
        if d.kind == "Reference":
            parent = by_id.get(d.intermediate_cube_dimension_id or "")
            return parent is not None and parent.kind == "Regular" and bool(d.intermediate_attribute_id)
        return d.kind == "Regular"

    def _grain(self, measure_group_dimension: MeasureGroupDimension) -> str | None:
        key = self.s.cube_dim(measure_group_dimension.cube_dimension_id)[1].key_attribute.id
        return (
            measure_group_dimension.granularity_attribute_id
            if measure_group_dimension.granularity_attribute_id not in (None, key)
            else None
        )

    def _build_bridge(self, inter: MeasureGroup, shared_id: str, shared_table: str, cube_dim_id: str) -> str | None:
        from .bridge_paths import build_bridge

        return build_bridge(self, inter, shared_id, shared_table, cube_dim_id)
