"""Contribution queries: each fact row placed on the members it contributes to."""

from __future__ import annotations

import re
from copy import deepcopy

from ..model import semantic as sm
from ..model.graph import reach
from ..model.naming import is_bridge_table, sql_name
from .sql import (
    Unsupported,
    _column_expr,
    _fact_joins,
    _rewrite,
    _role_key_null,
    _unknown_enabled,
    row_key,
)
from .ytd_members import member_key_expr, period_ends, slicer_columns, source_columns
from .ytd_names import (
    ANCHOR,
    CARRIER_KEY,
    CELL_SUPPORT,
    DOMAIN_ROW,
    FACT_ROW,
    FACT_ROWS,
    MEMBER_KEY,
    NON_NULL_SUPPORT,
    RAW_VALUE,
    ROW_KEY,
    SLICER_ROW,
    SOURCE_SUPPORT,
    SUPPORT,
    UNKNOWN_KEY,
    VALUE,
)
from .ytd_types import Contribution


def contribution_query(c: Contribution):
    """One row per fact and each display member whose period-to-date contains it, plus slicer and domain rows.

    The fact joins only the members of its own year at or after its own period (an equi-join on the year keys
    with a range filter), and a NULL-role fact only the Unknown member, so every FACT row is eligible.
    A slicer column holds the display member's attribute only where the fact's own source date has the same
    value, so one filter on it intersects the display coordinate and restricts contributing facts (AutoExists).
    A value-free SLICER row per mismatching eligible pair keeps the filtered tuple present (EMPTY, not absent);
    with no filter both rows are counted and the SLICER row adds NULL, so unfiltered answers are unchanged.
    One DOMAIN row per display member without an eligible fact keeps it present with a NULL YTD.
    """
    aliases, joins = _fact_joins(c.model, c.fact, c.path)
    slicers = slicer_columns(c.extra)
    sources = {name: _rewrite(expr, aliases) for name, expr in c.attributes.items()}
    matches = {name: f"a.{c.extra[name]} = {sources[name]}" for name in c.extra}
    raw = _rewrite(c.raw, aliases)
    select = [f"f.{column}" for column in c.state.tables[c.fact.name].columns]
    select += [f"a.{column}" for column in c.projected.values()] + [f"a.{ANCHOR}", f"a.{MEMBER_KEY}"]
    select += [f"a.{flag}" for flag, _ in period_ends(c.plan).values()]
    # A SLICER row shadows one real fact x member pair, so it keeps that fact's columns and identity: grouping
    # by a fact-row attribute never yields a group without a fact. Its 'SLICER|' row key keeps it distinct.
    head = list(select)
    select += [f"CASE WHEN {matches[name]} THEN a.{c.extra[name]} END AS {column}" for name, column in slicers.items()]
    # Group a period-end YTD by another attribute of the same date: each fact under its own source value.
    owned = [f"{sources[name]} AS {column}" for name, column in source_columns(c.extra).items()]
    select += owned + _value_columns(c, aliases, raw)
    facts = f"\nFROM {c.fact.fqn} f\n" + "\n".join(joins)
    from_clauses = [facts + f"\nJOIN {c.member_view} a ON {_eligible(c, aliases)}"]
    if _unknown_enabled(c.plan):
        # SSAS: Unknown is its own year ancestor, so PeriodsToDate(Year, Unknown) = {Unknown} and its YTD equals
        # its base value: the facts whose role key is NULL.
        from_clauses.append(
            facts + f"\nJOIN {c.member_view} a ON a.{MEMBER_KEY} = '{UNKNOWN_KEY}' AND ({_role_key_null(c.path)})"
        )
    fact_rows = "\nUNION ALL\n".join(f"SELECT {', '.join(select)}" + from_clause for from_clause in from_clauses)
    query = f"WITH {FACT_ROWS} AS (\n{fact_rows}\n)\nSELECT * FROM {FACT_ROWS}"
    if slicers:
        mismatch = " OR ".join(f"NOT COALESCE({match}, FALSE)" for match in matches.values())
        support = [
            *head,
            *(f"a.{c.extra[name]} AS {column}" for name, column in slicers.items()),
            *owned,
            f"NULL AS {RAW_VALUE}",
            f"NULL AS {VALUE}",
            f"0 AS {SUPPORT}",
            f"0 AS {NON_NULL_SUPPORT}",
            f"0 AS {SOURCE_SUPPORT}",
            f"0 AS {CELL_SUPPORT}",
            f"'{SLICER_ROW}' AS {CARRIER_KEY}",
            f"{row_key(SLICER_ROW, [f'f.{key}' for key in c.fact.primary_key])} AS {ROW_KEY}",
        ]
        query += "".join(
            f"\nUNION ALL\nSELECT {', '.join(support)}" + from_clause + f"\nWHERE {mismatch}"
            for from_clause in from_clauses
        )
    query += f"\nUNION ALL\n{_domain_query(c, slicers)}"
    leaf = c.plan["levels"][-1]["key_dimensions"]
    identity = list(dict.fromkeys(c.fact.primary_key + [MEMBER_KEY]))
    coordinates = list(dict.fromkeys(c.fact.primary_key + [c.projected[ref] for ref in c.plan["year_keys"] + leaf]))
    return query, identity, coordinates


def _eligible(c: Contribution, aliases: dict[str, str]) -> str:
    """The fact is in the display member's year and at or before it: the PeriodsToDate set, as a join condition."""
    years = [
        f"a.{c.projected[ref]} = {_rewrite(_column_expr(c.model, *ref.split('.', 1)), aliases)}"
        for ref in c.plan["year_keys"]
    ]
    source_order = [
        _rewrite(_column_expr(c.model, *ref.split(".", 1)), aliases)
        for level in c.plan["levels"][1:]
        for ref in level["key_dimensions"]
    ]
    anchor_order = [f"a.{c.projected[ref]}" for level in c.plan["levels"][1:] for ref in level["key_dimensions"]]
    comparisons = []
    for index, (source, anchor) in enumerate(zip(source_order, anchor_order)):
        prefix = [f"{source_order[previous]} = {anchor_order[previous]}" for previous in range(index)]
        comparisons.append(
            "(" + " AND ".join([*prefix, f"{source} {'<=' if index == len(source_order) - 1 else '<'} {anchor}"]) + ")"
        )
    return " AND ".join([*years, "(" + " OR ".join(comparisons) + ")"])


def _value_columns(c: Contribution, aliases: dict[str, str], raw: str) -> list[str]:
    """Value columns of a FACT row; the join admits only eligible pairs, so each row contributes."""
    leaf = c.plan["levels"][-1]["key_dimensions"]
    source_member = " AND ".join(
        f"{_rewrite(_column_expr(c.model, *ref.split('.', 1)), aliases)} IS NOT NULL"
        for ref in dict.fromkeys(c.plan["year_keys"] + leaf)
    )
    return [
        f"{raw} AS {RAW_VALUE}",
        f"{raw} AS {VALUE}",
        f"1 AS {SUPPORT}",
        f"CASE WHEN ({raw}) IS NOT NULL THEN 1 ELSE 0 END AS {NON_NULL_SUPPORT}",
        f"CASE WHEN {source_member} THEN 1 ELSE 0 END AS {SOURCE_SUPPORT}",
        f"CASE WHEN a.{ANCHOR} IS NOT NULL THEN 1 ELSE 0 END AS {CELL_SUPPORT}",
        f"'{FACT_ROW}' AS {CARRIER_KEY}",
        f"{row_key(FACT_ROW, [f'f.{key}' for key in c.fact.primary_key])} AS {ROW_KEY}",
    ]


def business_edges(model, fact, path) -> list:
    """Regular many-to-one filter edges of the raw fact, excluding the accumulation-role path."""
    edges = [
        rel
        for rel in model.relationships
        if rel.left_table == fact.name
        and rel.right_table != path[0].right_table
        and not is_bridge_table(rel.right_table)
    ]
    used: dict[str, str] = {}
    for rel in edges:
        for left, _ in rel.columns:
            owner = used.setdefault(left.strip('"').upper(), rel.name)
            if owner != rel.name:
                raise Unsupported(f"business edges share fact column {left}: {owner}, {rel.name}")
    return edges


def _domain_query(c: Contribution, slicers: dict[str, str]) -> str:
    """One value-free row per display member with no eligible fact, so it is present with a NULL YTD.

    Fact columns and business keys stay NULL: no fact identity or business member is invented, and
    YTD_ROW_KEY with the member key is the row's declared identity. Under a slicer filter the row stays on
    its display coordinate.
    """
    select = [f"NULL AS {column}" for column in c.state.tables[c.fact.name].columns]
    select += [f"a.{column}" for column in c.projected.values()] + [f"a.{ANCHOR}", f"a.{MEMBER_KEY}"]
    select += [f"a.{flag}" for flag, _ in period_ends(c.plan).values()]
    select += [f"a.{c.extra[name]} AS {column}" for name, column in slicers.items()]
    select += [f"NULL AS {column}" for column in source_columns(c.extra).values()]
    select += [
        f"NULL AS {RAW_VALUE}",
        f"NULL AS {VALUE}",
        f"0 AS {SUPPORT}",
        f"0 AS {NON_NULL_SUPPORT}",
        f"0 AS {SOURCE_SUPPORT}",
        f"0 AS {CELL_SUPPORT}",
        f"'{DOMAIN_ROW}' AS {CARRIER_KEY}",
        f"{row_key(DOMAIN_ROW, [])} AS {ROW_KEY}",
    ]
    return (
        f"SELECT {', '.join(select)}\nFROM {c.member_view} a\n"
        f"WHERE NOT EXISTS (SELECT 1 FROM {FACT_ROWS} e WHERE e.{MEMBER_KEY} = a.{MEMBER_KEY})"
    )


def result_cast(plan: dict) -> str | None:
    return {"Double": "DOUBLE", "Single": "FLOAT"}.get(plan.get("result_data_type") or "")


def generated_aliases(model, fact, time) -> tuple[str, str]:
    contribution, display = f"YTD_CONTRIBUTIONS_{fact.name}", f"YTD_DISPLAY_{time.name}"
    if model.table(contribution) is not None or model.table(display) is not None:
        raise Unsupported("generated YTD logical aliases collide with source tables")
    return contribution, display


def declared_key(identity: list[str], fact) -> list[str]:
    """Non-NULL declared key: the row key plus the display coordinates that complete uniqueness."""
    return [ROW_KEY, *(column for column in identity if column not in fact.primary_key)]


def contribution_table(fact, metric, plan, contribution_view, identity, alias, extra):
    contribution = deepcopy(fact)
    contribution.name = alias
    contribution.database, contribution.schema, contribution.table = contribution_view.split(".", 2)
    contribution.primary_key = declared_key(identity, fact)
    for item in [*contribution.dimensions, *contribution.facts]:
        item.expr = _rewrite(item.expr, {fact.name: alias})
    contribution.dimensions.append(sm.Dimension(ANCHOR, f"{alias}.{ANCHOR}", data_type="NUMBER"))
    contribution.dimensions += [
        sm.Dimension(
            name,
            f"{alias}.{column}",
            description=(
                "Same-dimension slicer: filters the display coordinate and the contributing facts' source date together."
            ),
        )
        for name, column in slicer_columns(extra).items()
    ]
    contribution.dimensions += [
        sm.Dimension(
            f"SOURCE_{name}",
            f"{alias}.{column}",
            description=(
                f"The contributing fact's own {name}. Group or filter a period-end YTD (<YTD>_AT_<LEVEL>) by it to split a "
                "role's YTD by another attribute of the same date dimension; not a display coordinate."
            ),
        )
        for name, column in source_columns(extra).items()
    ]
    expression = f"SUM({alias}.{VALUE})"
    if cast := result_cast(plan):
        expression = f"CAST({expression} AS {cast})"
    contribution.metrics = [
        sm.Metric(
            plan["name"],
            expression,
            metric.description,
            non_additive=[sm.NonAdditive(alias, ANCHOR, null_order="first")],
        )
    ]
    contribution.metrics += _period_end_metrics(plan, alias)
    return contribution


def _period_end_metrics(plan, alias) -> list[sm.Metric]:
    """Additive YTD of each period's last member: one row per fact and period, so it may cross bridges."""
    metrics = []
    for level, (flag, _) in period_ends(plan).items():
        expression = f"SUM(CASE WHEN {alias}.{flag} = 1 THEN {alias}.{VALUE} END)"
        if cast := result_cast(plan):
            expression = f"CAST({expression} AS {cast})"
        metrics.append(
            sm.Metric(
                sql_name(f"{plan['name']}_AT_{level}"),
                expression,
                f"YTD at the last member of each {level} period, additive: group by {level} (or a coarser level of the "
                f"same hierarchy that it ends) and filter any many-to-many dimension. Below {level} use the main YTD metric.",
            )
        )
    return metrics


def display_keys(time, plan, projected, columns) -> dict[str, str]:
    """Raw-fact column per display key, named per time role so several families can share one fact view."""
    keys = dict.fromkeys(plan["year_keys"] + plan["levels"][-1]["key_dimensions"])
    names = {ref: sql_name(f"YTD_{time.name}_{ref.split('.', 1)[1]}") for ref in keys}
    if set(names.values()) & {column.strip('"').upper() for column in columns}:
        raise Unsupported("YTD display key columns collide with raw fact columns")
    return names


def raw_member_key_column(time, columns) -> str:
    name = sql_name(f"YTD_{time.name}_MEMBER_KEY")
    if name in {column.strip('"').upper() for column in columns}:
        raise Unsupported("YTD display member key column collides with raw fact columns")
    return name


def raw_display_query(model, plan, fact, path, keys: dict[str, str], member_key: str) -> str:
    """Raw fact rows plus their display keys over the same many-to-one time path; grain is unchanged.

    NULL role keys map to the explicit Unknown member when the source routes them there; any other
    unmatched key keeps a NULL member key and is caught by the fail-closed orphan proof.
    """
    aliases, joins = _fact_joins(model, fact, path)
    select = [
        f"{_rewrite(_column_expr(model, *ref.split('.', 1)), aliases)} AS {column}" for ref, column in keys.items()
    ]
    select.append(f"{member_key_expr(model, plan, path, aliases)} AS {member_key}")
    return f"SELECT f.*, {', '.join(select)}\nFROM {fact.fqn} f\n" + "\n".join(joins)


def _references(expr: str, table: str, name: str) -> bool:
    return re.search(rf"\b{re.escape(table)}\.{re.escape(name)}\b", expr, re.I) is not None


def omit_source_dimensions(family, time, attributes: dict[str, str]) -> tuple[list[str], list[str]]:
    """Drop the source date table's attributes the display table now owns; keep those a metric still needs."""
    if not attributes:
        return [], []
    source = family.table(time.name)
    exprs = [item.expr for table in family.tables for item in [*table.metrics, *table.facts]]
    exprs += [item.expr for item in getattr(family, "metrics", [])]
    kept = [dim for dim in source.dimensions if any(_references(expr, time.name, dim.name) for expr in exprs)]
    omitted = [dim.name for dim in source.dimensions if dim not in kept]
    source.dimensions = kept
    return omitted, [dim.name for dim in kept]


def bridge_only_tables(model, fact) -> list[str]:
    """Business tables the fact reaches only through a generated bridge (many-to-many)."""
    direct = {fact.name} | {rel.right_table for rel in model.relationships if not is_bridge_table(rel.left_table)}
    bridged = {rel.right_table for rel in model.relationships if is_bridge_table(rel.left_table)}
    return sorted(bridged - direct)


def many_to_one_reach(relationships, start: str) -> set[str]:
    return reach([start], lambda node: [rel.right_table for rel in relationships if rel.left_table == node])


def degenerate_dimensions(contribution, business) -> list[str]:
    """Contribution dimensions read from fact columns that no business edge carries (NULL on carrier rows)."""
    carried = {left.strip('"').upper() for rel in business for left, _ in rel.columns}
    names = []
    for dim in contribution.dimensions:
        columns = {
            column.strip('"').upper()
            for column in re.findall(rf"{re.escape(contribution.name)}\.(\"?\w+\"?)", dim.expr)
        }
        if (
            columns
            and not columns & carried
            and not columns & {ANCHOR}
            and not any(column.startswith(("YTD_S", "YTD_O")) for column in columns)
        ):
            names.append(dim.name)
    return names


def second_hop_edges(model, fact, business) -> list:
    first = {rel.right_table for rel in business}
    return [
        rel
        for rel in model.relationships
        if rel.left_table in first and rel.left_table != fact.name and not is_bridge_table(rel.right_table)
    ]
