"""Semi-additive metrics over a many-to-many dimension, as one flattened fact per bridged attribute.

Snowflake refuses a NON ADDITIVE BY metric through a many-to-many relationship. SSAS counts each fact
row once per distinct member *value* of the attribute being sliced, so a joint account whose owners
share a segment counts once under that segment. The equivalent, checked against the bank fixture cube:

    FLAT = FACT JOIN (SELECT DISTINCT shared_key, attribute FROM BRIDGE JOIN M2M_DIM) ON shared_key

FLAT has no many-to-many path, so the semi-additive metric keeps its NON ADDITIVE BY. The DISTINCT must be
at the attribute grain: deduplicating at the member key would count that joint account twice. That is why
there is one flattened fact per attribute, and why each one gets its own semantic view.
"""

from __future__ import annotations

import re
from dataclasses import replace

from ..model import semantic as sm
from ..model.naming import sql_name
from ..model.sql_shapes import create_view
from ..model.state import CompileState, LogicalTable


class FlattenBuilder:
    def __init__(self, state: CompileState, non_additive: set[str]):
        self.s = state
        self.non_additive = non_additive  # TABLE.METRIC refs carrying NON ADDITIVE BY

    def build(self) -> None:
        wanted = {_norm(w) for w in self.s.o.flatten_attributes} if self.s.o.flatten_attributes is not None else None
        for fact, bridges in sorted(self.s.fact_bridges.items()):
            metrics = [m for m in self.s.tables[fact].metrics if f"{fact}.{m.name}" in self.non_additive]
            if not metrics:
                continue
            for bridge in sorted(bridges):
                for shared, member_table, cube_dim_id in self.s.bridge_targets[bridge]:
                    cube_dim = self.s.cube.dimensions[cube_dim_id].name
                    for dim in self.s.tables[member_table].dimensions:
                        if f"{member_table}.{dim.name}" in self.s.caption_keys:
                            continue  # the caption's own flattened fact already has this member
                        if (
                            wanted is not None
                            and _norm(f"{cube_dim}.{dim.name}") not in wanted
                            and _norm(f"{member_table}.{dim.name}") not in wanted
                        ):
                            continue
                        self._flatten(fact, bridge, shared, member_table, cube_dim, dim, metrics)

    def _flatten(
        self,
        fact: str,
        bridge: str,
        shared: str,
        member_table: str,
        cube_dim: str,
        dim: sm.Dimension,
        metrics: list[sm.Metric],
    ) -> None:
        linked = self._linked(fact, bridge, shared, member_table, cube_dim, dim)
        if linked is None:
            return
        self._emit(fact, bridge, shared, member_table, cube_dim, dim, metrics, linked)

    def _linked(self, fact: str, bridge: str, shared: str, member_table: str, cube_dim: str, dim: sm.Dimension):
        f, b = self.s.tables[fact], self.s.tables[bridge]
        to_shared = next((r for r in self.s.relationships if r.child == fact and r.parent == shared), None)
        from_bridge = {r.parent: r for r in self.s.relationships if r.child == bridge}
        if to_shared is None or shared not in from_bridge or member_table not in from_bridge:
            self.s.issue(
                "error",
                "many_to_many",
                f"{fact}/{cube_dim}.{dim.name}",
                "Semi-additive metric can't be flattened: the fact, bridge and member table are not linked",
            )
            return None
        return f, b, to_shared, from_bridge

    def _emit(
        self,
        fact: str,
        bridge: str,
        shared: str,
        member_table: str,
        cube_dim: str,
        dim: sm.Dimension,
        metrics: list[sm.Metric],
        linked,
    ) -> None:
        f, b, to_shared, from_bridge = linked
        member = self.s.tables[member_table]
        attr_col = _attr_column(self.s, f, cube_dim, dim)
        bridge_member = from_bridge[member_table]
        bridge_shared = dict(zip(from_bridge[shared].parent_columns, from_bridge[shared].child_columns))
        keys = [bridge_shared[pc] for pc in to_shared.parent_columns]
        alias = self.s.unique_alias(f"{fact}_BY_{sql_name(cube_dim)}_{dim.name}")
        view = f"{self.s.o.view_prefix}{alias}"
        self.s.add_view(
            view, _flat_sql(self.s.fq(view), f, b, member, member_table, dim, attr_col, keys, to_shared, bridge_member)
        )
        self._register(fact, bridge, shared, cube_dim, dim, metrics, alias, view, f, attr_col)

    def _register(
        self,
        fact: str,
        bridge: str,
        shared: str,
        cube_dim: str,
        dim: sm.Dimension,
        metrics: list[sm.Metric],
        alias: str,
        view: str,
        fact_table: LogicalTable,
        attr_col: str,
    ) -> None:
        flat = self.s.add_table(
            alias,
            self.s.fq(view),
            fact_table.primary_key + [attr_col],
            f"{fact} rows once per distinct {cube_dim} {dim.name} their {shared} key links to, so semi-additive "
            f"metrics can be sliced by {cube_dim} {dim.name}.",
            fact_table.source_table_id,
            "flattened",
            fact_table.columns + [attr_col],
        )
        table = self.s.tables[flat]
        table.dimensions.append(replace(dim, expr=f"{flat}.{attr_col}"))
        table.names.add(dim.name.upper())
        for caption, identity in list(self.s.member_identities.items()):
            if caption.endswith(f".{dim.name}") and caption.split(".")[0] == sql_name(cube_dim):
                self.s.member_identities[f"{flat}.{dim.name}"] = identity
        for metric in metrics:
            original = f"{fact}.{metric.name}"
            if original in self.s.nonempty_metrics:
                self.s.nonempty_metrics[f"{flat}.{metric.name}"] = dict(self.s.nonempty_metrics[original])
            table.metrics.append(
                replace(
                    metric, expr=metric.expr.replace(f"{fact}.", f"{flat}."), non_additive=list(metric.non_additive)
                )
            )
            table.names.add(metric.name.upper())
        kept = [
            r for r in self.s.relationships if r.child == fact and r.parent not in self.s.fact_bridges.get(fact, ())
        ]
        for r in kept:
            self.s.add_relationship(flat, r.child_columns, r.parent, r.parent_columns)
        self.s.flattened.append(
            {
                "fact": fact,
                "table": flat,
                "bridge": bridge,
                "dimension": cube_dim,
                "attribute": dim.name,
                "metrics": [mt.name for mt in metrics],
            }
        )
        self.s.issue(
            "warning",
            "many_to_many",
            f"{fact}/{cube_dim}.{dim.name}",
            f"Semi-additive metrics {', '.join(mt.name for mt in metrics)} can't cross the [{cube_dim}] bridge "
            f"in Snowflake; flattened into {flat}, one row per {fact} row and distinct {dim.name}.",
        )


def _attr_column(state: CompileState, fact_table: LogicalTable, cube_dim: str, dim: sm.Dimension) -> str:
    attr_col = state.n.col(sql_name(dim.name))
    if attr_col.strip('"').upper() in {c.strip('"').upper() for c in fact_table.columns}:
        return state.n.col(sql_name(f"{cube_dim}_{dim.name}"))
    return attr_col


def _flat_sql(
    view: str,
    fact: LogicalTable,
    bridge: LogicalTable,
    member: LogicalTable,
    member_table: str,
    dim: sm.Dimension,
    attr_col: str,
    keys: list[str],
    to_shared,
    bridge_member,
) -> str:
    attr_expr = dim.expr.replace(f"{member_table}.", "d.")
    member_join = " AND ".join(
        f"g.{c} = d.{p}" for c, p in zip(bridge_member.child_columns, bridge_member.parent_columns)
    )
    fact_join = " AND ".join(f"f.{c} = x.{k}" for c, k in zip(to_shared.child_columns, keys))
    distinct = ", ".join(f"g.{k}" for k in keys)
    return create_view(
        view,
        f"SELECT f.*, x.{attr_col}\n"
        f"FROM {fact.view} f\n"
        f"JOIN (\n"
        f"    SELECT DISTINCT {distinct}, {attr_expr} AS {attr_col}\n"
        f"    FROM {bridge.view} g\n"
        f"    JOIN {member.view} d ON {member_join}\n"
        f") x ON {fact_join}",
    )


def _norm(text: str) -> str:
    """`Customer.Segment`, `CUSTOMER.SEGMENT` and `Customer .segment` compare equal."""
    return re.sub(r"[^A-Z0-9.]", "", text.upper())
