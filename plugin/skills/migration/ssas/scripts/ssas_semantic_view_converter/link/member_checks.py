"""Collision and trimming checks the generated validation script runs."""

from __future__ import annotations

from ..model.cube import MemberDataItem
from ..model.vocabulary import CheckColumn
from .member_text import expression, is_text_source


def case_collision_sql(view: str, column: str, item: MemberDataItem) -> str:
    """Spellings of one case-insensitive member left after folding; 0 once the view folds them."""
    member = expression(column, item)
    return (
        f"SELECT COUNT(*) AS {CheckColumn.CASE_COLLISIONS} FROM (SELECT UPPER(m) FROM (SELECT DISTINCT {member} AS m FROM {view})"
        " members GROUP BY UPPER(m) HAVING COUNT(*) > 1);"
    )


def collision_sql(
    view: str,
    columns: list[str],
    items: list[MemberDataItem],
    alias: str = CheckColumn.TRAILING_SPACE_MERGES,
    text_sources: list[bool] | None = None,
) -> str | None:
    """Raw spellings SSAS trims into one member; only string source columns are ever trimmed."""
    text = text_sources or [True] * len(columns)
    normalized = [
        expression(column, items[index] if index < len(items) else None, text[index])
        for index, column in enumerate(columns)
    ]
    if normalized == columns:
        return None
    # DISTINCT raw tuples prevent repeated dimension rows from being false collisions.
    return (
        f"SELECT COUNT(*) AS {alias} FROM (SELECT "
        + ", ".join(normalized)
        + " FROM (SELECT DISTINCT "
        + ", ".join(columns)
        + f" FROM {view}) raw_members"
        + " GROUP BY "
        + ", ".join(normalized)
        + " HAVING COUNT(*) > 1);"
    )


def register_check(builder, attribute, target: str) -> None:
    columns = [builder.s.col_of(ref) for ref in attribute.key_columns]
    if any(ref.table_id != attribute.display_column.table_id for ref in attribute.key_columns):
        if any(item.text_trimming != "None" for item in attribute.key_items):
            raise ValueError(
                f"Attribute {attribute.name}: a trimmed member key cannot span multiple source tables; "
                "use one source table for its key columns or set their trimming to None"
            )
        return
    text_sources = [is_text_source(builder.s.db.column_xs_type(ref)) for ref in attribute.key_columns]
    sql = collision_sql(builder.s.tables[target].view, columns, attribute.key_items, text_sources=text_sources)
    if sql:
        sql = f"-- INFO, not a failing check: {target} raw spellings SSAS trims into one member\n" + sql
        if sql not in builder.s.validation:
            builder.s.validation.append(sql)
