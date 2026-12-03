"""Semantic-model tables and relationships generated for a period-domain family."""

from __future__ import annotations

from copy import deepcopy

from ..model import semantic as sm
from .period_names import MEMBER_KEY, POS, PRIOR, YEAR_POS
from .period_queries import contribution_key, metric_expr
from .sql import (
    _rewrite,
)


def dates_table(time, path, view: str):
    """The role's date table re-backed by the per-member dates view; same logical name and attribute names."""
    table = deepcopy(time)
    table.database, table.schema, table.table = view.split(".", 2)
    table.primary_key = [*(f"PP_K{n}" for n in range(len(path[0].columns))), MEMBER_KEY]
    for dim in table.dimensions:
        dim.expr = f"{time.name}.{dim.name}"
    table.dimensions += [sm.Dimension(column, f"{time.name}.{column}") for column in table.primary_key]
    return table


def contribution_table(plan, fact, source, level) -> sm.Table:
    contribution = deepcopy(source)
    contribution.name = level["contribution_table"]
    contribution.database, contribution.schema, contribution.table = level["contribution_view"].split(".", 2)
    contribution.primary_key = contribution_key(source)
    for item in [*contribution.dimensions, *contribution.facts]:
        item.expr = _rewrite(item.expr, {fact.name: contribution.name})
    contribution.metrics = [sm.Metric(level["metric"], metric_expr(plan, contribution.name), level["description"])]
    if level["index"] == 0:
        contribution.metrics.append(
            sm.Metric(
                f"{plan['name']}_AT_ALL",
                f"SUM({contribution.name}.{PRIOR}) * CAST(NULL AS NUMBER)",
                "All level: ParallelPeriod of the All member is empty in SSAS"
                + (" (source growth returns the string 'NA'; target NULL)" if plan["kind"] == "growth" else "")
                + "; target NULL.",
            )
        )
    return contribution


def display_table(level) -> sm.Table:
    database, schema, name = level["member_view"].split(".", 2)
    display = sm.Table(level["display_table"], database, schema, name, primary_key=[MEMBER_KEY])
    display.dimensions = [
        sm.Dimension(ref.split(".", 1)[1], f"{display.name}.{column}") for ref, column in level["projected"].items()
    ]
    display.dimensions += [
        sm.Dimension(YEAR_POS, f"{display.name}.{YEAR_POS}", data_type="NUMBER"),
        sm.Dimension(POS, f"{display.name}.{POS}", data_type="NUMBER"),
        sm.Dimension(MEMBER_KEY, f"{display.name}.{MEMBER_KEY}", data_type="VARCHAR"),
    ]
    return display


def level_relationships(contribution: str, display: str, business, path, dates_view) -> list[sm.SemanticRelationship]:
    """The fact's edges moved onto one level's contributions, plus the edge to its display members."""
    relationships = [
        sm.SemanticRelationship(
            f"{contribution}_{rel.name}",
            contribution,
            rel.right_table,
            [*((left, f"PP_K{n}") for n, (left, _) in enumerate(rel.columns)), (MEMBER_KEY, MEMBER_KEY)]
            if dates_view and rel is path[0]
            else list(rel.columns),
        )
        for rel in business
    ]
    relationships.append(
        sm.SemanticRelationship(f"{contribution}_TO_DISPLAY", contribution, display, [(MEMBER_KEY, MEMBER_KEY)])
    )
    return relationships
