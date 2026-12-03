"""Many-to-many YTD families built over generated bridges."""

from __future__ import annotations

from copy import deepcopy

from ..model import semantic as sm
from ..model.naming import is_bridge_table, sql_name
from ..model.vocabulary import CheckColumn
from .sql import (
    Unsupported,
    _helper_view,
    _rewrite,
    _table,
    _view,
)
from .ytd_contribution import bridge_only_tables, generated_aliases, many_to_one_reach, result_cast
from .ytd_names import ANCHOR, CARRIER_KEY, FACT_ROW, M2M_KEY, SLICER_ROW, VALUE
from .ytd_types import FamilyInputs


def _m2m_bridges(model, fact) -> list[tuple]:
    """(bridge, fact->shared edge, bridge->shared edge, bridge->member edge) per bridge-only dimension.

    A joint bridge carries several members; each gets its own entry and projects only its own member keys.
    """
    direct = {
        rel.right_table: rel
        for rel in model.relationships
        if rel.left_table == fact.name and not is_bridge_table(rel.right_table)
    }
    bridge_only, found = set(bridge_only_tables(model, fact)), []
    for bridge in sorted({rel.left_table for rel in model.relationships if is_bridge_table(rel.left_table)}):
        edges = [rel for rel in model.relationships if rel.left_table == bridge]
        shared = [rel for rel in edges if rel.right_table in direct]
        members = [rel for rel in edges if rel.right_table in bridge_only]
        if len(shared) == 1:
            found += [(bridge, direct[shared[0].right_table], shared[0], member) for member in members]
    return found


def _m2m_query(model, contribution_view, fact_edge, shared_edge, member_edge) -> str:
    """Fact x bridge member x display member: the bridge is DISTINCT, so each fact counts once per member."""
    bridge = _table(model, shared_edge.left_table)
    by_shared = {right: left for left, right in shared_edge.columns}
    on = [f"c.{left} = b.{by_shared[right]}" for left, right in fact_edge.columns if right in by_shared]
    if len(on) != len(shared_edge.columns):
        raise Unsupported(f"bridge {bridge.name} shared key does not match the fact edge {fact_edge.name}")
    keys = [f"b.{left} AS {M2M_KEY}{index}" for index, (left, _) in enumerate(member_edge.columns)]
    # Only rows with fact identity reach a bridge member; no-fact carriers have no shared key to map.
    return (
        f"SELECT c.*, {', '.join(keys)}\nFROM {contribution_view} c\n"
        f"JOIN (SELECT DISTINCT {', '.join(dict.fromkeys([*by_shared.values(), *(left for left, _ in member_edge.columns)]))} "
        f"FROM {bridge.fqn}) b ON {' AND '.join(on)}\n"
        f"WHERE c.{CARRIER_KEY} IN ('{FACT_ROW}', '{SLICER_ROW}')"
    )


def build_m2m_families(x: FamilyInputs, family, suffix: str):
    """Bridge-level YTD per many-to-many dimension: metric <YTD>_BY_<DIM>, valid only grouped by that dimension."""
    model, state, plan, fact = x.model, x.state, x.plan, x.fact
    contribution_alias = generated_aliases(model, fact, x.time)[0]
    contribution, sections, objects, checks = family.table(contribution_alias), [], [], []
    columns = {column.strip('"').upper() for column in state.tables[fact.name].columns}
    for bridge, fact_edge, shared_edge, member_edge in _m2m_bridges(model, fact):
        dim = member_edge.right_table
        alias, view = f"YTD_M2M_{fact.name}_{dim}", _helper_view(model, state, f"YTD_M2M_{suffix}_{sql_name(dim)}")
        keys = [f"{M2M_KEY}{index}" for index in range(len(member_edge.columns))]
        if model.table(alias) is not None or set(keys) & columns:
            raise Unsupported(f"generated YTD many-to-many names collide for {dim}")
        table = deepcopy(contribution)
        table.name = alias
        table.database, table.schema, table.table = view.split(".", 2)
        table.primary_key = [*contribution.primary_key, *keys]
        for item in [*table.dimensions, *table.facts]:
            item.expr = _rewrite(item.expr, {contribution_alias: alias})
        name = sql_name(f"{plan['name']}_BY_{dim}")
        expression = f"SUM({alias}.{VALUE})"
        if cast := result_cast(plan):
            expression = f"CAST({expression} AS {cast})"
        table.metrics = [
            sm.Metric(
                name,
                expression,
                f"YTD per [{dim}] member through {bridge}; each fact counts once "
                "per member. Group by the dimension; for All use the main YTD metric.",
                non_additive=[sm.NonAdditive(alias, ANCHOR, null_order="first")],
            )
        ]
        family.tables.append(table)
        relationships = [
            sm.SemanticRelationship(
                f"{alias}{rel.name[len(contribution_alias) :]}", alias, rel.right_table, list(rel.columns)
            )
            for rel in family.relationships
            if rel.left_table == contribution_alias
        ]
        relationships.append(
            sm.SemanticRelationship(
                f"{alias}_TO_{dim}", alias, dim, [(key, right) for key, (_, right) in zip(keys, member_edge.columns)]
            )
        )
        family.relationships.extend(relationships)
        if leaked := many_to_one_reach(family.relationships, alias) & (set(bridge_only_tables(model, fact)) - {dim}):
            raise Unsupported(f"YTD table {alias} reaches other bridge-only dimensions many-to-one: {sorted(leaked)}")
        identity = ", ".join(table.primary_key)
        check = {
            "code": "YTD_M2M_MEMBER_IDENTITY",
            "sql": f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM (SELECT {identity} FROM {view} GROUP BY {identity} HAVING COUNT(*) > 1)",
            "expected": 0,
            "message": "A fact counts more than once for one many-to-many member",
        }
        sections.append(_view(view, _m2m_query(model, x.contribution_view, fact_edge, shared_edge, member_edge)))
        checks.append(check)
        objects.append(
            {
                "dimension": dim,
                "bridge": bridge,
                "table": alias,
                "view": view,
                "metric": f"{alias}.{name}",
                "member_key_columns": keys,
                "primary_key": table.primary_key,
                "relationship": f"{alias}_TO_{dim}",
                "display_relationship": f"{alias}_TO_DISPLAY",
                "all_behavior": "do not use at All: sums members; the main YTD metric counts each fact once",
                "check": check,
            }
        )
    return sections, objects, checks
