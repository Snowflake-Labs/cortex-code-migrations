"""The member domain a YTD family accumulates over and the SQL that lists its members."""

from __future__ import annotations

import re

from ..model.naming import is_bridge_table, sql_name
from .sql import (
    Unsupported,
    _column_expr,
    _join_path,
    _metric,
    _rewrite,
    _role_key_null,
    _table,
    _unknown_enabled,
    row_key,
    sum_base,
)
from .ytd_names import (
    ANCHOR,
    CARRIER_KEY,
    CELL_SUPPORT,
    MEMBER_CAPTION,
    MEMBER_KEY,
    MEMBER_PREFIX,
    NON_NULL_SUPPORT,
    PERIOD_END,
    RAW_VALUE,
    ROW_KEY,
    SOURCE_SUPPORT,
    SUPPORT,
    UNKNOWN_CAPTION,
    UNKNOWN_KEY,
    VALUE,
)


def source_shape(model, state, plan: dict):
    fact, metric = _metric(model, plan["source_metric"])
    base = sum_base(metric.expr)
    if base is None or metric.non_additive:
        raise Unsupported("ordinary YTD contributions require one additive SUM base expression")
    if not fact.primary_key:
        raise Unsupported("raw fact identity is unavailable; equal-valued facts cannot be deduplicated safely")
    refs, time, path = _member_domain(model, fact, plan["levels"])
    _reject_helper_collisions(state.tables[fact.name].columns, plan, refs)
    dimensions = {ref: _column_expr(model, *ref.split(".", 1)) for ref in refs}
    return fact, metric, base, time, path, dimensions


def _member_domain(model, fact, levels: list[dict]):
    """The hierarchy's member references, the one independent table that owns them, and the fact's join path to it."""
    if len(levels) < 2 or any(level.get("order_by") != "Key" for level in levels):
        raise Unsupported("complete key-ordered source hierarchy metadata is required")
    refs = list(dict.fromkeys(ref for level in levels for ref in [*level["key_dimensions"], level["dimension"]]))
    owners = {ref.split(".", 1)[0] for ref in refs}
    if len(owners) != 1:
        raise Unsupported("hierarchy member identity spans multiple tables")
    time = _table(model, owners.pop())
    if time.name == fact.name:
        raise Unsupported("fact-bound member domain is not a full independent dimension domain")
    path = _join_path(model, fact.name, time.name)
    if any(is_bridge_table(rel.right_table) for rel in path):
        raise Unsupported("YTD date role through a fanout bridge has no proven contribution identity")
    return refs, time, path


def _reject_helper_collisions(columns, plan: dict, refs: list[str]) -> None:
    helper_columns = (
        {
            ANCHOR,
            VALUE,
            SUPPORT,
            NON_NULL_SUPPORT,
            CELL_SUPPORT,
            RAW_VALUE,
            SOURCE_SUPPORT,
            CARRIER_KEY,
            ROW_KEY,
            MEMBER_KEY,
            MEMBER_CAPTION,
        }
        | {f"YTD_D{index}" for index in range(len(refs))}
        | {flag for flag, _ in period_ends(plan).values()}
    )
    if helper_columns & {column.strip('"').upper() for column in columns}:
        raise Unsupported("YTD helper columns collide with source columns")


def period_ends(plan: dict) -> dict[str, tuple[str, list[str]]]:
    """Non-leaf level label -> (flag column, the level keys that delimit its periods)."""
    out: dict[str, tuple[str, list[str]]] = {}
    keys: list[str] = []
    for index, level in enumerate(plan["levels"][:-1]):
        keys = list(dict.fromkeys([*keys, *level["key_dimensions"]]))
        out[sql_name(level["dimension"].split(".", 1)[1])] = (f"{PERIOD_END}{index}", keys)
    return out


def _member_key_refs(plan: dict) -> list[str]:
    return list(dict.fromkeys(plan["year_keys"] + plan["levels"][-1]["key_dimensions"]))


def same_dimension_attributes(model, state, time, plan: dict, dimensions: dict[str, str]) -> dict[str, str]:
    """Other attributes of the accumulation dimension, only when the display leaf is that dimension's own key.

    At key grain every attribute is functionally determined, so a display-attribute filter intersects the
    display coordinate (AutoExists) without changing member identity; at a coarser leaf they would fan out.
    """
    leaf = {dimensions[ref].strip('"').upper() for ref in plan["levels"][-1]["key_dimensions"]}
    if not time.primary_key or {f"{time.name}.{key}".strip('"').upper() for key in time.primary_key} - leaf:
        return {}
    taken = {ref.split(".", 1)[1] for ref in dimensions}
    source = state.tables.get(time.name)
    physical = {column.strip('"').upper() for column in source.columns} if source else set()

    def bound(expr: str) -> bool:
        match = re.fullmatch(rf"{re.escape(time.name)}\.(\"?\w+\"?)", expr.strip())
        return match is not None and match.group(1).strip('"').upper() in physical

    return {dim.name: dim.expr for dim in time.dimensions if dim.name not in taken and bound(dim.expr)}


def member_query(
    model, time, plan: dict, dimensions: dict[str, str], attributes: dict[str, str]
) -> tuple[str, dict[str, str], dict[str, str]]:
    projected = {ref: f"YTD_D{index}" for index, ref in enumerate(dimensions)}
    extra = {name: f"YTD_A{index}" for index, name in enumerate(attributes)}
    select = [f"{_rewrite(expr, {time.name: 'd'})} AS {projected[ref]}" for ref, expr in dimensions.items()]
    select += [f"{_rewrite(expr, {time.name: 'd'})} AS {extra[name]}" for name, expr in attributes.items()]
    years = [projected[ref] for ref in plan["year_keys"]]
    leaf = [projected[ref] for ref in plan["levels"][-1]["key_dimensions"]]
    order = list(dict.fromkeys(projected[ref] for level in plan["levels"][1:] for ref in level["key_dimensions"]))
    partition, ordering = ", ".join(years), ", ".join(order)
    valid = " AND ".join(f"{column} IS NOT NULL" for column in dict.fromkeys(years + leaf))
    member_key = row_key(MEMBER_PREFIX, [projected[ref] for ref in _member_key_refs(plan)])
    caption = projected[plan["levels"][-1]["dimension"]]
    # 1 on the last member of its period at each non-leaf level: that member's YTD is the period's YTD.
    ends = [
        f"CASE WHEN DENSE_RANK() OVER (PARTITION BY {', '.join(projected[ref] for ref in keys)} "
        f"ORDER BY {', '.join(f'{column} DESC' for column in order)}) = 1 THEN 1 ELSE 0 END AS {flag}"
        for flag, keys in period_ends(plan).values()
    ]
    query = (
        f"WITH members AS (SELECT DISTINCT {', '.join(select)} FROM {time.fqn} d)\n"
        f"SELECT members.*, DENSE_RANK() OVER (PARTITION BY {partition} ORDER BY {ordering}) "
        f"- COUNT(*) OVER (PARTITION BY {partition}) AS {ANCHOR}, {member_key} AS {MEMBER_KEY}, "
        f"CAST({caption} AS VARCHAR) AS {MEMBER_CAPTION}{''.join(f', {end}' for end in ends)}\n"
        f"FROM members WHERE {valid}"
    )
    if _unknown_enabled(plan):
        # Explicit Unknown display member: no source coordinates and a NULL anchor; its YTD is its own base value.
        # It is its own period at every level.
        nulls = [f"NULL AS {column}" for column in [*projected.values(), *extra.values(), ANCHOR]]
        flags = "".join(f", 1 AS {flag}" for flag, _ in period_ends(plan).values())
        query += (
            f"\nUNION ALL\nSELECT {', '.join(nulls)}, '{UNKNOWN_KEY}' AS {MEMBER_KEY}, "
            f"'{UNKNOWN_CAPTION}' AS {MEMBER_CAPTION}{flags}"
        )
    return query, projected, extra


def member_key_expr(model, plan, path, aliases) -> str:
    """Raw fact -> display member key; NULL (fail-closed orphan) when no member matches."""
    sources = [_rewrite(_column_expr(model, *ref.split(".", 1)), aliases) for ref in _member_key_refs(plan)]
    matched = " AND ".join(f"{source} IS NOT NULL" for source in sources)
    unknown = f" WHEN {_role_key_null(path)} THEN '{UNKNOWN_KEY}'" if _unknown_enabled(plan) else ""
    return f"CASE WHEN {matched} THEN {row_key(MEMBER_PREFIX, sources)}{unknown} END"


def slicer_columns(extra: dict[str, str]) -> dict[str, str]:
    return {name: f"YTD_S{index}" for index, name in enumerate(extra)}


def source_columns(extra: dict[str, str]) -> dict[str, str]:
    """The fact's own source-date attribute per same-dimension attribute (not the display member's)."""
    return {name: f"YTD_O{index}" for index, name in enumerate(extra)}
