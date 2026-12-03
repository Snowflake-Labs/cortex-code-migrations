"""The member, contribution and date queries a period-domain family is built from."""

from __future__ import annotations

from ..model.graph import reach
from .period_names import CURRENT, FACT_KEY, MEMBER_KEY, MEMBER_PREFIX, POS, PRIOR, ROLE, UNKNOWN_KEY, VALUE, YEAR_POS
from .sql import (
    _column_expr,
    _fact_joins,
    _rewrite,
    _role_key_null,
    _unknown_enabled,
    growth_case,
    row_key,
)


def level_refs(plan: dict, index: int) -> list[str]:
    """Year key and caption, then this level's key and caption: the display coordinates of one member."""
    year, level = plan["levels"][0], plan["levels"][index]
    return list(
        dict.fromkeys([*year["key_dimensions"], year["dimension"], *level["key_dimensions"], level["dimension"]])
    )


def member_query(model, time, plan: dict, index: int, projected: dict[str, str]) -> str:
    year_key = _rewrite(_column_expr(model, *plan["levels"][0]["key_dimensions"][0].split(".", 1)), {time.name: "d"})
    year_col = projected[plan["levels"][0]["key_dimensions"][0]]
    key_col = projected[plan["levels"][index]["key_dimensions"][0]]
    select = [
        f"{_rewrite(_column_expr(model, *ref.split('.', 1)), {time.name: 'd'})} AS {column}"
        for ref, column in projected.items()
    ]
    position = "1" if index == 0 else f"DENSE_RANK() OVER (PARTITION BY m.{year_col} ORDER BY m.{key_col})"
    return (
        f"WITH m AS (SELECT DISTINCT {', '.join(select)} FROM {time.fqn} d\n"
        f"           WHERE {year_key} IS NOT NULL AND "
        f"{_rewrite(_column_expr(model, *plan['levels'][index]['key_dimensions'][0].split('.', 1)), {time.name: 'd'})} IS NOT NULL),\n"
        f"years AS (SELECT y, DENSE_RANK() OVER (ORDER BY y) AS {YEAR_POS} FROM "
        f"(SELECT DISTINCT {year_key} AS y FROM {time.fqn} d WHERE {year_key} IS NOT NULL) t)\n"
        f"SELECT m.*, years.{YEAR_POS}, {position} AS {POS}, "
        f"{row_key(MEMBER_PREFIX, [f'm.{year_col}', f'm.{key_col}'])} AS {MEMBER_KEY}\n"
        f"FROM m JOIN years ON years.y = m.{year_col}" + _unknown_member_row(plan, projected)
    )


def _unknown_member_row(plan: dict, projected: dict[str, str]) -> str:
    """Explicit Unknown member: no coordinates and NULL ordinals, so it never shifts real members' cousins."""
    if not _unknown_enabled(plan):
        return ""
    nulls = [f"NULL AS {column}" for column in [*projected.values(), YEAR_POS, POS]]
    return f"\nUNION ALL\nSELECT {', '.join(nulls)}, '{UNKNOWN_KEY}' AS {MEMBER_KEY}"


def _fact_member_key(model, plan, index, aliases, path) -> str:
    refs = [plan["levels"][0]["key_dimensions"][0], plan["levels"][index]["key_dimensions"][0]]
    sources = [_rewrite(_column_expr(model, *ref.split(".", 1)), aliases) for ref in refs]
    unknown = f" WHEN {_role_key_null(path)} THEN '{UNKNOWN_KEY}'" if _unknown_enabled(plan) else ""
    return f"CASE WHEN {' AND '.join(f'{s} IS NOT NULL' for s in sources)} THEN {row_key(MEMBER_PREFIX, sources)}{unknown} END"


def contribution_query(model, state, plan, index, fact, raw, path, member_view) -> str:
    aliases, joins = _fact_joins(model, fact, path)
    columns = [f"f.{column}" for column in state.tables[fact.name].columns]
    source = (
        f"SELECT {', '.join(columns)}, {_fact_member_key(model, plan, index, aliases, path)} AS {FACT_KEY}, "
        f"{_rewrite(raw, aliases)} AS {VALUE}\nFROM {fact.fqn} f\n" + "\n".join(joins)
    )
    keep = ", ".join(f"r.{column}" for column in state.tables[fact.name].columns)
    return (
        f"WITH r AS ({source})\n"
        f"SELECT {keep}, m.{MEMBER_KEY}, r.{VALUE} AS {CURRENT}, CAST(NULL AS DOUBLE) AS {PRIOR}, "
        f"'CURRENT' AS {ROLE}\nFROM r JOIN {member_view} m ON m.{MEMBER_KEY} = r.{FACT_KEY}\n"
        f"UNION ALL\n"
        f"SELECT {keep}, t.{MEMBER_KEY}, CAST(NULL AS DOUBLE) AS {CURRENT}, r.{VALUE} AS {PRIOR}, "
        f"'PRIOR' AS {ROLE}\nFROM r JOIN {member_view} s ON s.{MEMBER_KEY} = r.{FACT_KEY}\n"
        f"JOIN {member_view} t ON t.{YEAR_POS} = s.{YEAR_POS} + {plan['offset']} AND t.{POS} = s.{POS}"
        + _unknown_prior(plan, keep, member_view)
    )


def _unknown_prior(plan: dict, keep: str, member_view: str) -> str:
    """SSAS orders Unknown after each level's last member, as its year's only child (live-captured).

    ParallelPeriod(Unknown) is therefore the member at year ordinal MAX + 1 - offset and child ordinal 1:
    the last real year at the Year level, that year's first child at lower levels.
    """
    if not _unknown_enabled(plan):
        return ""
    return (
        f"\nUNION ALL\nSELECT {keep}, '{UNKNOWN_KEY}' AS {MEMBER_KEY}, CAST(NULL AS DOUBLE) AS {CURRENT}, "
        f"r.{VALUE} AS {PRIOR}, 'PRIOR' AS {ROLE}\nFROM r JOIN {member_view} s ON s.{MEMBER_KEY} = r.{FACT_KEY}\n"
        f"WHERE s.{POS} = 1 AND s.{YEAR_POS} = "
        f"(SELECT MAX({YEAR_POS}) FROM {member_view}) + 1 - {plan['offset']}"
    )


def metric_expr(plan: dict, alias: str) -> str:
    prior = f"SUM({alias}.{PRIOR})"
    if plan["kind"] == "prior_period":
        return prior
    current = f"SUM({alias}.{CURRENT})"
    return growth_case(current, prior)


def fact_edges(model, fact) -> list:
    """Every edge leaving the fact, the period role edge included: each one is rewired onto the contributions."""
    return [rel for rel in model.relationships if rel.left_table == fact.name]


def connected(relationships, start: str) -> set[str]:
    """Tables linked to the fact in either direction; bridges hang off a dimension (POLICY <- BRG_X -> DIM)."""

    def linked(node: str) -> list[str]:
        return [
            there
            for rel in relationships
            for here, there in ((rel.left_table, rel.right_table), (rel.right_table, rel.left_table))
            if here == node
        ]

    return reach([start], linked)


def plan_refs(plan: dict) -> set[str]:
    return {ref for level in plan["levels"] for ref in [*level["key_dimensions"], level["dimension"]]}


def contribution_key(fact) -> list[str]:
    """One CURRENT row per fact on its own member and one PRIOR row per fact on its cousin; many-to-many needs it."""
    return [*fact.primary_key, ROLE, MEMBER_KEY] if fact.primary_key else []


def exists_shape(model, time, path) -> bool:
    """The role's date table is a leaf reached directly and only from the fact: its rows can be keyed per member."""
    return len(path) == 1 and not any(
        time.name in (rel.left_table, rel.right_table) and rel is not path[0] for rel in model.relationships
    )


def dates_query(model, time, path, plan, levels) -> str:
    """Role date rows per (own date key, display member), each attribute kept only where it coexists.

    SSAS AutoExists inside one dimension: a prior row survives a filter on another attribute of its date
    dimension only when its own display member coexists with the filter member there. An attribute holds the
    contributing fact's own-date value where that value co-occurs with the display member in the date table,
    else NULL, so one filter restricts the contributing facts and the display coordinate together.
    """
    hidden = {ref.split(".", 1)[1] for ref in plan_refs(plan) if ref.split(".", 1)[0] == time.name}
    attributes = [dim for dim in time.dimensions if dim.name not in hidden]
    selects = []
    for entry in levels:
        level = plan["levels"][entry["index"]]
        coordinates = [
            (ref, entry["projected"][ref])
            for ref in dict.fromkeys([plan["levels"][0]["key_dimensions"][0], level["key_dimensions"][0]])
        ]
        member_cols = ", ".join(f"c.{left} AS PP_K{n}" for n, (left, _) in enumerate(path[0].columns))
        joins = [
            f"JOIN {time.fqn} d ON "
            + " AND ".join(f"d.{right} = p.PP_K{n}" for n, (_, right) in enumerate(path[0].columns)),
            f"LEFT JOIN {entry['member_view']} m ON m.{MEMBER_KEY} = p.{MEMBER_KEY}",
        ]
        columns = [f"p.PP_K{n}" for n in range(len(path[0].columns))] + [f"p.{MEMBER_KEY}"]
        for n, dim in enumerate(attributes):
            value = _rewrite(dim.expr, {time.name: "x"})
            pairs = [
                f"{_rewrite(_column_expr(model, *ref.split('.', 1)), {time.name: 'x'})} AS PP_C{i}"
                for i, (ref, _) in enumerate(coordinates)
            ]
            on = [f"e{n}.PP_C{i} = m.{column}" for i, (_, column) in enumerate(coordinates)]
            joins.append(
                f"LEFT JOIN (SELECT DISTINCT {', '.join(pairs)}, {value} AS PP_V FROM {time.fqn} x) e{n} "
                f"ON {' AND '.join(on)} AND e{n}.PP_V = {_rewrite(dim.expr, {time.name: 'd'})}"
            )
            columns.append(
                f"CASE WHEN e{n}.PP_V IS NOT NULL THEN {_rewrite(dim.expr, {time.name: 'd'})} END AS {dim.name}"
            )
        selects.append(
            f"SELECT {', '.join(columns)}\nFROM (SELECT DISTINCT {member_cols}, c.{MEMBER_KEY} "
            f"FROM {entry['contribution_view']} c) p\n" + "\n".join(joins)
        )
    return "\nUNION\n".join(selects)
