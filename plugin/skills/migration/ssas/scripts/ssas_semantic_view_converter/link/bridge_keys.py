"""Bridge key evidence: which key a many-to-many bridge may carry, and the proof queries that back it."""

from __future__ import annotations

from dataclasses import dataclass

from ..model.cube import ColumnRef, MeasureGroup
from ..model.naming import sql_comment
from ..model.state import CompileState
from ..model.vocabulary import CheckColumn
from .linker import StructureBuilder
from .physical import PhysicalLayer


@dataclass(frozen=True)
class _KeyPair:
    """Key columns of a finer and a coarser shared dimension, each on its own single table."""

    finer_id: str
    coarser_id: str
    finer: list[ColumnRef]
    coarser: list[ColumnRef]

    @property
    def finer_table(self) -> str:
        return self.finer[0].table_id

    @property
    def coarser_table(self) -> str:
        return self.coarser[0].table_id


@dataclass(frozen=True)
class _DependencyProof:
    """Columns of the finer view whose keys must determine the carried coarse key."""

    label: str
    view: str
    keys: list[str]
    other: list[str]

    @property
    def projection(self) -> list[str]:
        # DISTINCT tuples preserve NULL and component boundaries without string encoding.
        return list(dict.fromkeys(self.keys + self.other))

    def dependency(self) -> str:
        return (
            f"-- {self.label}: functional dependency; violations must be 0.\n"
            f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM (\n"
            f"  SELECT {', '.join(self.keys)} FROM (SELECT DISTINCT {', '.join(self.projection)} FROM {self.view}) pairs\n"
            f"  GROUP BY {', '.join(self.keys)} HAVING COUNT(*) > 1);"
        )


def _single_table(refs: list[ColumnRef]) -> str | None:
    """The one table every reference is on; None for no references or several tables."""
    return refs[0].table_id if refs and all(ref.table_id == refs[0].table_id for ref in refs) else None


def _column_ids(refs: list[ColumnRef]) -> set[str]:
    return {ref.column_id for ref in refs}


class BridgeKeys:
    """Key determination and proof SQL; mixed into BridgeBuilder, which owns the state these read."""

    s: CompileState
    linker: StructureBuilder
    physical: PhysicalLayer

    def _carried_key(
        self, finer_id: str, coarser_id: str, groups: tuple[MeasureGroup, ...] = ()
    ) -> list[ColumnRef] | None:
        """Resolve a direct DSV FK or a candidate supported by both group bindings.

        Group mappings nominate a physical carried tuple, not a guessed edge or
        a proven dependency. Mandatory checks must validate that tuple's values.
        Same-table roles and transitive paths remain unsupported.
        """
        pair = self._key_pair(finer_id, coarser_id)
        if pair is None:
            return None
        candidates = self._carried_candidates(pair, groups)
        if len(candidates) != 1:
            return None
        carried = [ColumnRef(pair.finer_table, col) for col in next(iter(candidates))]
        if _column_ids(pair.finer) & _column_ids(carried):
            return None
        return (
            carried if self._physical_columns(pair.finer + carried) and self._physical_columns(pair.coarser) else None
        )

    def _key_refs(self, cube_dim_id: str) -> list[ColumnRef]:
        return self.s.cube_dim(cube_dim_id)[1].key_attribute.key_columns

    def _key_pair(self, finer_id: str, coarser_id: str) -> _KeyPair | None:
        """Key columns of two dimensions, each on one table, the tables distinct, the coarse columns unique."""
        finer, coarser = self._key_refs(finer_id), self._key_refs(coarser_id)
        finer_table, coarser_table = _single_table(finer), _single_table(coarser)
        if finer_table is None or coarser_table is None or finer_table == coarser_table:
            return None
        coarse_columns = [ref.column_id for ref in coarser]
        if len(set(coarse_columns)) != len(coarse_columns):
            return None
        return _KeyPair(finer_id, coarser_id, finer, coarser)

    def _carried_candidates(self, pair: _KeyPair, groups: tuple[MeasureGroup, ...]) -> set[tuple[str, ...]]:
        """Direct DSV FKs; only without any finer-to-coarser DSV edge, the tuple both groups nominate."""
        candidates = self._direct_carried_candidates(
            pair.finer_table, pair.coarser_table, [ref.column_id for ref in pair.coarser]
        )
        if candidates or self._has_dsv_edge(pair.finer_table, pair.coarser_table):
            return candidates
        bound = self._group_carried_key(pair.finer_id, pair.coarser_id, groups)
        if bound is not None:
            candidates.add(tuple(ref.column_id for ref in bound))
        return candidates

    def _has_dsv_edge(self, child_table: str, parent_table: str) -> bool:
        return any(
            rel.child_table == child_table and rel.parent_table == parent_table for rel in self.s.db.dsv_relationships
        )

    def _direct_carried_candidates(
        self, finer_table: str, coarser_table: str, coarse_columns: list[str]
    ) -> set[tuple[str, ...]]:
        candidates = set()
        for rel in self.s.db.dsv_relationships:
            if (
                rel.child_table != finer_table
                or rel.parent_table != coarser_table
                or len(rel.child_columns) != len(coarse_columns)
                or len(rel.parent_columns) != len(coarse_columns)
                or set(rel.parent_columns) != set(coarse_columns)
            ):
                continue
            mapping = dict(zip(rel.parent_columns, rel.child_columns))
            carried = tuple(mapping[col] for col in coarse_columns)
            if len(set(carried)) == len(carried):
                candidates.add(carried)
        return candidates

    def _group_carried_key(
        self, finer_id: str, coarser_id: str, groups: tuple[MeasureGroup, ...]
    ) -> list[ColumnRef] | None:
        """Nominate a tuple only from two distinct groups with explicit key mappings.

        Every regular binding must be backed by the exact ordered DSV mapping.
        Both groups must nominate the same physical coarse-column tuple on the
        finer table. Column identity locates the candidate; SQL proves its meaning.
        """
        if len(groups) != 2 or groups[0].id == groups[1].id:
            return None
        table = self.s.db.dsv_tables.get(self._key_refs(finer_id)[0].table_id)
        if table is None:
            return None
        nominated = [self._group_nomination(group, finer_id, coarser_id, table.id) for group in groups]
        if nominated[0] is None or nominated[1] is None:
            return None
        return nominated[0] if nominated[0] == nominated[1] else None

    def _group_nomination(
        self, group: MeasureGroup, finer_id: str, coarser_id: str, table_id: str
    ) -> list[ColumnRef] | None:
        """The coarse tuple one group carries on the finer table; both its bindings must be DSV-backed."""
        if self._mapped_binding(group, finer_id) is None:
            return None
        refs = self._mapped_binding(group, coarser_id)
        return None if refs is None else self._bound_carried_columns(table_id, refs)

    def _mapped_binding(self, group: MeasureGroup, dimension_id: str) -> list[ColumnRef] | None:
        """The group's fact columns for its one regular key-grain binding, backed by the exact DSV mapping."""
        bindings = [
            item for item in group.dimensions if item.cube_dimension_id == dimension_id and item.kind == "Regular"
        ]
        if len(bindings) != 1:
            return None
        binding, keys = bindings[0], self._key_refs(dimension_id)
        refs, fact_table_id = binding.fact_columns, group.fact_table_id
        if (
            fact_table_id is None
            or binding.granularity_attribute_id not in (None, self.s.cube_dim(dimension_id)[1].key_attribute.id)
            or len(refs) != len(keys)
            or any(ref.table_id != fact_table_id for ref in refs)
            or not self._physical_columns(refs)
        ):
            return None
        return refs if self._dsv_maps(fact_table_id, refs, keys) else None

    def _dsv_maps(self, fact_table_id: str, refs: list[ColumnRef], keys: list[ColumnRef]) -> bool:
        return any(
            rel.child_table == fact_table_id
            and rel.parent_table == keys[0].table_id
            and rel.child_columns == [ref.column_id for ref in refs]
            and rel.parent_columns == [ref.column_id for ref in keys]
            for rel in self.s.db.dsv_relationships
        )

    def _bound_carried_columns(self, table_id: str, refs: list[ColumnRef]) -> list[ColumnRef] | None:
        carried = []
        table = self.s.db.dsv_tables[table_id]
        for ref in refs:
            source = self.s.db.column(ref)
            if source is None:
                return None
            # Use bound physical names, never display or attribute labels.
            matches = [ColumnRef(table.id, col.id) for col in table.columns.values() if col.db_name == source.db_name]
            if len(matches) != 1:
                return None
            carried.extend(matches)
        return carried

    def _physical_columns(self, refs: list[ColumnRef]) -> bool:
        """Require an actual binding and its emitted physical projection."""
        return bool(refs) and all(
            self.s.db.column(ref) is not None
            and ref.table_id in self.s.view_for_table
            and self.s.col_of(ref) in self.s.view_columns.get(ref.table_id, [])
            for ref in refs
        )

    def _key_determines(self, finer_id: str, coarser_id: str, groups: tuple[MeasureGroup, ...] = ()) -> bool:
        """Metadata eligibility only; emitted checks must pass before querying."""
        return self._carried_key(finer_id, coarser_id, groups) is not None

    def _validate_shared_key_determines(
        self, finer_id: str, coarser_id: str, groups: tuple[MeasureGroup, ...] = ()
    ) -> bool:
        """Emit mandatory zero-violation checks, or refuse an unavailable proof."""
        carried = self._carried_key(finer_id, coarser_id, groups)
        if carried is None:
            return False
        finer = self._key_refs(finer_id)
        bindings = self._agreeing_bindings(groups, finer_id, coarser_id, (len(finer), len(carried)))
        if bindings is None:
            return False
        proof = _DependencyProof(
            label=sql_comment(
                f"Bridge key {self.s.cube_dim(finer_id)[0].name} -> {self.s.cube_dim(coarser_id)[0].name}"
            ),
            view=self.s.view_for_table[finer[0].table_id],
            keys=[self.s.col_of(ref) for ref in finer],
            other=[self.s.col_of(ref) for ref in carried],
        )
        checks = [proof.dependency(), self._parent_check(proof, coarser_id)]
        checks += [self._binding_check(proof, *binding) for binding in bindings]
        for check in checks:
            if check not in self.s.validation:
                self.s.validation.append(check)
        return True

    def _agreeing_bindings(
        self, groups: tuple[MeasureGroup, ...], finer_id: str, coarser_id: str, sizes: tuple[int, int]
    ) -> list[tuple[MeasureGroup, list[ColumnRef], list[ColumnRef]]] | None:
        """Each group's (finer, coarser) regular fact columns, sized like the keys and physically projected."""
        bindings = []
        for group in groups:
            by_id = {item.cube_dimension_id: item for item in group.dimensions if item.kind == "Regular"}
            fine_binding, coarse_binding = by_id.get(finer_id), by_id.get(coarser_id)
            if fine_binding is None or coarse_binding is None:
                return None
            fine_refs, coarse_refs = fine_binding.fact_columns, coarse_binding.fact_columns
            if (
                (len(fine_refs), len(coarse_refs)) != sizes
                or any(ref.table_id != group.fact_table_id for ref in fine_refs + coarse_refs)
                or not self._physical_columns(fine_refs + coarse_refs)
            ):
                return None
            bindings.append((group, fine_refs, coarse_refs))
        return bindings

    def _parent_check(self, proof: _DependencyProof, coarser_id: str) -> str:
        coarser = self._key_refs(coarser_id)
        parent = self.s.view_for_table[coarser[0].table_id]
        parent_join = " AND ".join(
            f"d.{col} = p.{key}" for col, key in zip(proof.other, [self.s.col_of(ref) for ref in coarser])
        )
        nulls = " OR ".join(f"d.{col} IS NULL" for col in proof.projection)
        return (
            f"-- {proof.label}: carried key must be complete and have a parent; violations must be 0.\n"
            f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM {proof.view} d WHERE {nulls}\n"
            f"  OR NOT EXISTS (SELECT 1 FROM {parent} p WHERE {parent_join});"
        )

    def _binding_check(
        self, proof: _DependencyProof, group: MeasureGroup, fine_refs: list[ColumnRef], coarse_refs: list[ColumnRef]
    ) -> str:
        if group.fact_table_id is None:
            raise ValueError(
                f"Measure group {group.name} has no fact table; bind its measures to a table in the data source view"
            )
        fact = self.s.view_for_table[group.fact_table_id]
        joins = " AND ".join(f"f.{self.s.col_of(ref)} = d.{key}" for ref, key in zip(fine_refs, proof.keys))
        nulls = " OR ".join(f"f.{self.s.col_of(ref)} IS NULL" for ref in fine_refs + coarse_refs)
        # One aggregated row per finer key: a fact row disagrees when any carried value there is NULL, varies,
        # or differs from the fact's, which is NOT EXISTS / EXISTS (... IS DISTINCT FROM ...) as an equi-join.
        carried = [
            f"COUNT(d.{col}) AS n{index}, COUNT(DISTINCT d.{col}) AS v{index}, ANY_VALUE(d.{col}) AS a{index}"
            for index, col in enumerate(proof.other)
        ]
        mismatch = " OR ".join(
            f"d.n{index} < d.rows_per_key OR d.v{index} > 1 OR d.a{index} <> f.{self.s.col_of(ref)}"
            for index, ref in enumerate(coarse_refs)
        )
        keys = ", ".join(f"d.{key}" for key in proof.keys)
        return (
            f"-- {proof.label}: {sql_comment(group.name)} bindings must agree; violations must be 0.\n"
            f"SELECT COUNT_IF({nulls}\n  OR d.rows_per_key IS NULL OR {mismatch}) AS {CheckColumn.VIOLATIONS}\n"
            f"FROM {fact} f LEFT JOIN (SELECT {keys}, COUNT(*) AS rows_per_key, {', '.join(carried)}\n"
            f"  FROM {proof.view} d GROUP BY {keys}) d ON {joins};"
        )
