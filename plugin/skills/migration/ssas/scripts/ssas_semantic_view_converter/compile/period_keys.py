"""Reviewed distance of one year in a stored period key, and the proof that backs it."""

from __future__ import annotations

import re

from ..model.levels import is_level
from ..model.naming import sql_comment
from ..model.vocabulary import CheckColumn


def proven_step(builder, member, cd, levels) -> int | None:
    index = next((i for i, attr in enumerate(levels) if attr.name == member.level), None)
    if index is None or index + 1 >= len(levels):
        return None
    year_attr, month_attr = levels[index], month_below(levels, index)
    return period_key_step(builder, year_attr, month_attr) or reviewed_period_key_step(
        builder, cd, year_attr, month_attr
    )


def month_below(levels, index: int):
    # ParallelPeriod at Year compares the same month last year, not the preceding quarter.
    return next(
        (attr for attr in levels[index + 1 :] if is_level(attr, "Months", "month", word=False)), levels[index + 1]
    )


def period_key_step(builder, year_attr, month_attr) -> int | None:
    """Key distance of one year when the month key is computed as <year key> * N + <month>."""
    if len(year_attr.key_columns) != 1 or len(month_attr.key_columns) != 1:
        return None
    month_col = builder.s.db.column(month_attr.key_columns[0])
    year_col = builder.s.db.column(year_attr.key_columns[0])
    if month_col is None or month_col.expression is None or year_col is None:
        return None
    year_name = re.escape(year_col.db_name or year_col.id)
    match = re.fullmatch(rf"\s*\[?{year_name}\]?\s*\*\s*(\d+)\s*\+\s*.+", month_col.expression, re.S)
    return int(match.group(1)) if match else None


def reviewed_period_key_step(builder, cd, year_attr, month_attr) -> int | None:
    """Use a reviewed key-step decision and emit SQL that proves it on the target data."""
    key = f"{cd.name}/{month_attr.name}"
    step = builder.s.o.period_key_steps.get(key)
    if step is None or len(year_attr.key_columns) != 1 or len(month_attr.key_columns) != 1:
        return None
    year_ref, month_ref = year_attr.key_columns[0], month_attr.key_columns[0]
    if year_ref.table_id != month_ref.table_id:
        return None
    view = builder.s.view_for_table.get(year_ref.table_id)
    if view is None:
        return None
    year, month = builder.s.col_of(year_ref), builder.s.col_of(month_ref)
    builder.s.validation.append(
        f"-- Reviewed prior-year key step for {sql_comment(key)}: {step}; violations must be 0.\n"
        f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM (SELECT DISTINCT {month}, {year} FROM {view}) a\n"
        f"JOIN (SELECT DISTINCT {month}, {year} FROM {view}) b ON b.{month} = a.{month} - {step}\n"
        f"WHERE b.{year} <> a.{year} - 1;"
    )
    return step
