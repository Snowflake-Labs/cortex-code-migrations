"""Physical views that map each hierarchy member to the member one period earlier."""

from __future__ import annotations

from ...model.cube import Attribute
from ...model.sql_shapes import create_view
from ...model.state import CompileState
from ...model.vocabulary import CheckColumn
from ...tsql import XS_TYPES


def mapping_view(
    state: CompileState,
    source: str,
    attrs: list[Attribute],
    index: int,
    parent_view: str | None,
    view: str,
    offset: int,
    unknown: bool = False,
) -> tuple[str, list[str]]:
    """One level's current-to-prior view, plus the checks that must return zero.

    With a visible UnknownMember, a NULL current key stands for Unknown. SSAS orders Unknown after the
    last member, so its ParallelPeriod cousin is the member `offset` years before that position, and
    below the year level the first child (Unknown is its parent's only child) under that ancestor."""
    attr = attrs[index]
    pieces = _columns(state, attrs, attr, index)
    pieces["members"] = pieces["members"].replace("{source}", source)
    ctes = _ctes(pieces["members"], pieces["partition"], pieces["order_column"])
    joins, year_key, year_display = _prior_join(parent_view, offset)
    ddl = create_view(
        view,
        f"{ctes}"
        "SELECT c.MEMBER_KEY AS CURRENT_KEY, p.MEMBER_KEY AS PRIOR_KEY,\n"
        "       c.MEMBER_LABEL AS CURRENT_LABEL, p.MEMBER_LABEL AS PRIOR_LABEL,\n"
        f"       {year_key} AS YEAR_KEY, {year_display} AS YEAR_LABEL\nFROM ordered c\n{joins}"
        f"{_unknown_row(parent_view, offset) if unknown else ''}",
    )
    checks = _structure_checks(view, attr.order_by, pieces, unknown)
    checks.extend(sql.replace("{source}", source) for sql in _sort_checks(pieces, view, ctes, index == 0))
    checks.append(_coverage(view, ctes, parent_view, offset, index, attr.order_by))
    return ddl, checks


def _columns(state: CompileState, attrs: list[Attribute], attr: Attribute, index: int) -> dict[str, str]:
    key = state.col_of(attr.key_columns[0])
    label = state.col_of(attr.display_column)
    parent = state.col_of(attrs[index - 1].key_columns[0]) if index else ""
    order_ref = attr.key_columns[0] if attr.order_by == "Key" else attr.display_column
    columns = f"{key} AS MEMBER_KEY, {label} AS MEMBER_LABEL" + (f", {parent} AS PARENT_KEY" if parent else "")
    year_label = state.col_of(attrs[0].display_column)
    members = f"SELECT DISTINCT {columns} FROM {{source}} WHERE CAST({year_label} AS VARCHAR) NOT IN ('-1', '9999')"
    return {
        "members": members,
        "parent": parent,
        "label": label,
        "order": state.col_of(order_ref),
        "order_column": "MEMBER_KEY" if attr.order_by == "Key" else "MEMBER_LABEL",
        "partition": "PARTITION BY PARENT_KEY " if parent else "",
        "order_by": attr.order_by,
        "order_type": XS_TYPES.get(state.db.column_xs_type(order_ref), ""),
    }


def _unknown_row(parent_view: str | None, offset: int) -> str:
    columns = "NULL AS CURRENT_KEY, p.MEMBER_KEY AS PRIOR_KEY, NULL AS CURRENT_LABEL, p.MEMBER_LABEL AS PRIOR_LABEL, "
    if parent_view is None:
        return (
            f"\nUNION ALL\nSELECT {columns}NULL AS YEAR_KEY, NULL AS YEAR_LABEL FROM ordered p "
            f"WHERE p.MEMBER_POSITION = (SELECT MAX(MEMBER_POSITION) FROM ordered) + 1 - {offset}"
        )
    return (
        f"\nUNION ALL\nSELECT {columns}NULL AS YEAR_KEY, NULL AS YEAR_LABEL FROM {parent_view} a "
        "JOIN ordered p ON p.PARENT_KEY = a.PRIOR_KEY AND p.MEMBER_POSITION = 1 WHERE a.CURRENT_KEY IS NULL"
    )


def _ctes(members: str, partition: str, order_column: str) -> str:
    return (
        f"WITH members AS ({members}),\n"
        f"ordered AS (SELECT *, ROW_NUMBER() OVER ({partition}ORDER BY {order_column}) "
        "AS MEMBER_POSITION FROM members)\n"
    )


def _prior_join(parent_view: str | None, offset: int) -> tuple[str, str, str]:
    if parent_view is None:
        return (
            f"LEFT JOIN ordered p ON p.MEMBER_POSITION = c.MEMBER_POSITION - {offset}",
            "c.MEMBER_KEY",
            "c.MEMBER_LABEL",
        )
    joins = (
        f"LEFT JOIN {parent_view} ancestor ON ancestor.CURRENT_KEY = c.PARENT_KEY\n"
        "LEFT JOIN ordered p ON p.PARENT_KEY = ancestor.PRIOR_KEY "
        "AND p.MEMBER_POSITION = c.MEMBER_POSITION"
    )
    return joins, "ancestor.YEAR_KEY", "ancestor.YEAR_LABEL"


def _structure_checks(view: str, order_by: str, pieces: dict[str, str], unknown: bool = False) -> list[str]:
    title = f"Period mapping {view} ({order_by} ordering):"
    parent = pieces["parent"]
    order_column = pieces["order_column"]
    grouped = f"{'PARENT_KEY, ' if parent else ''}{order_column}"
    return [
        f"-- {title} period-key uniqueness and one label/parent per member; violations must be 0.\n"
        f"WITH members AS ({pieces['members']}) SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM "
        "(SELECT MEMBER_KEY FROM members GROUP BY MEMBER_KEY "
        "HAVING COUNT(*) > 1 OR MEMBER_KEY IS NULL OR COUNT(MEMBER_LABEL) = 0);",
        f"-- {title} non-ragged, deterministic member ordering; violations must be 0.\n"
        f"WITH members AS ({pieces['members']}) SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM "
        f"(SELECT {grouped} FROM members GROUP BY {grouped} "
        f"HAVING COUNT(*) > 1 OR {order_column} IS NULL"
        f"{(' OR PARENT_KEY IS NULL' if parent else '')});",
        (
            f"-- {title} mapping output keys must be unique, with exactly one Unknown (NULL) row; violations must be 0.\n"
            f"SELECT (SELECT COUNT(*) FROM (SELECT CURRENT_KEY FROM {view} WHERE CURRENT_KEY IS NOT NULL "
            f"GROUP BY CURRENT_KEY HAVING COUNT(*) > 1)) + ABS((SELECT COUNT(*) FROM {view} WHERE CURRENT_KEY IS NULL) - 1) "
            f"AS {CheckColumn.VIOLATIONS};"
        )
        if unknown
        else (
            f"-- {title} mapping output keys must be unique; violations must be 0.\n"
            f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM (SELECT CURRENT_KEY FROM {view} "
            "GROUP BY CURRENT_KEY HAVING COUNT(*) > 1 OR CURRENT_KEY IS NULL);"
        ),
    ]


def _sort_checks(pieces: dict[str, str], view: str, ctes: str, is_year: bool) -> list[str]:
    checks: list[str] = []
    title = f"Period mapping {view} ({pieces['order_by']} ordering):"
    if pieces["order_type"] == "string":
        order = pieces["order"]
        checks.append(
            f"-- {title} string sort/collation proof requires fixed-width ASCII digits; violations must be 0.\n"
            f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM {{source}} WHERE {order} IS NULL "
            f"OR NOT REGEXP_LIKE({order}, '^[0-9]+$') OR LENGTH({order}) <> "
            f"(SELECT MAX(LENGTH({order})) FROM {{source}});"
        )
    if is_year:
        label = pieces["label"]
        checks.append(
            f"-- {title} typed calendar-year label evidence; violations must be 0.\n"
            f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM {{source}} WHERE "
            f"{label} IS NULL OR (CAST({label} AS VARCHAR) NOT IN ('-1', '9999') "
            f"AND NOT REGEXP_LIKE(TO_VARCHAR({label}), '^[0-9]{{4}}$'));"
        )
        checks.append(
            f"-- {title} calendar labels must follow SSAS year member order; violations must be 0.\n"
            f"{ctes}SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM "
            "(SELECT MEMBER_LABEL, LAG(MEMBER_LABEL) OVER (ORDER BY MEMBER_POSITION) AS PREVIOUS_LABEL "
            "FROM ordered) WHERE CAST(MEMBER_LABEL AS BIGINT) <> CAST(PREVIOUS_LABEL AS BIGINT) + 1;"
        )
    return checks


def _coverage(view: str, ctes: str, parent_view: str | None, offset: int, index: int, order_by: str) -> str:
    title = f"Period mapping {view} ({order_by} ordering):"
    if index == 0:
        coverage, coverage_from = f"c.MEMBER_POSITION > {offset}", "ordered c"
        return (
            f"-- {title} prior coverage; absent prior ancestors in the first {offset} year(s) are OK.\n"
            f"{ctes}SELECT COUNT(*) AS {CheckColumn.MISSING_PRIOR_MEMBERS} FROM {coverage_from}\n"
            f"LEFT JOIN {view} m ON m.CURRENT_KEY = c.MEMBER_KEY WHERE {coverage} AND m.PRIOR_KEY IS NULL;"
        )
    # ParallelPeriod takes the cousin: the same position under the prior ancestor. A position the prior
    # ancestor does not have (a placeholder year, Feb 29, a 31st) is empty in SSAS too, so NULL is
    # correct there. A NULL where the prior ancestor has that position is a mapping error.
    return (
        f"-- {title} prior coverage; NULL only where the prior ancestor has no member at that position.\n"
        f"{ctes}SELECT COUNT(*) AS {CheckColumn.MISSING_PRIOR_MEMBERS} FROM ordered c "
        f"JOIN {parent_view} a ON a.CURRENT_KEY = c.PARENT_KEY\n"
        f"LEFT JOIN {view} m ON m.CURRENT_KEY = c.MEMBER_KEY WHERE a.PRIOR_KEY IS NOT NULL AND m.PRIOR_KEY IS NULL "
        "AND EXISTS (SELECT 1 FROM ordered p WHERE p.PARENT_KEY = a.PRIOR_KEY "
        "AND p.MEMBER_POSITION = c.MEMBER_POSITION);"
    )
