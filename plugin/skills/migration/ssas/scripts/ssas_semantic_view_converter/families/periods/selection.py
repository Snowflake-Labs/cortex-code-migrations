"""Which hierarchy levels a prior-period plan is allowed to use."""

from __future__ import annotations

import re

from ...model.cube import Attribute, CubeDimension, Dimension
from ...model.state import CompileState
from ...read.mdx import CalcMember
from ...tsql import XS_TYPES

_GRAINS = {"Years": "Year", "Quarters": "Quarter", "Months": "Month"}
_ACCEPTED = (["Year"], ["Year", "Quarter"], ["Year", "Month"], ["Year", "Quarter", "Month"])


def _day_level(
    state: CompileState,
    cd: CubeDimension,
    dim: Dimension,
    base: str,
    selected: list[Attribute],
    levels: list[Attribute],
) -> list[Attribute]:
    """The leaf level right below the period level, when it is mapped the same way: ParallelPeriod
    takes the day at the same position in the prior-year month (no such day: empty)."""
    if len(levels) != len(selected) + 1:
        return []
    day = levels[len(selected)]
    candidate = selected + [day]
    if (
        len(day.key_columns) != 1
        or day.order_by != "Key"
        or XS_TYPES.get(state.db.column_xs_type(day.key_columns[0])) not in ("number", "date")
        or not _columns_are_ordered(state, cd, dim, base, candidate)
    ):
        return []
    return [day]


def calendar_levels(
    state: CompileState, cm: CalcMember, base: str, cd: CubeDimension, dim: Dimension, levels: list[Attribute]
) -> list[Attribute] | None:
    """Return the Year/Quarter/Month levels a plan may use, or None when unprovable."""
    if not _is_current_member(cm, cd) or not _hierarchy_matches(cm, dim, levels):
        return None
    selected = _descendant_grains(levels)
    if selected is None or not _names_are_calendar(cm, cd, dim, selected):
        return None
    if not _columns_are_ordered(state, cd, dim, base, selected):
        return None
    if selected and _GRAINS.get(selected[-1].attr_type or "") == "Month":
        return selected + _day_level(state, cd, dim, base, selected, levels)
    return selected


def _is_current_member(cm: CalcMember, cd: CubeDimension) -> bool:
    if cm.kind != "prior_period" or cm.offset < 0:
        return False
    path = re.escape(f"[{cd.name}].[{cm.hierarchy}]")
    return re.search(path + r"\s*\.\s*CurrentMember\s*\)", cm.expression, re.I) is not None


def _hierarchy_matches(cm: CalcMember, dim: Dimension, levels: list[Attribute]) -> bool:
    hierarchy = dim.hierarchy_named(cm.hierarchy)
    if hierarchy is None or not levels or len(hierarchy.level_attribute_ids) != len(levels):
        return False
    if any(flag != "Never" for flag in hierarchy.hide_member_if):
        return False
    ancestor = hierarchy.level_names[0] if hierarchy.level_names else levels[0].name
    return ancestor == cm.level and levels[0].attr_type == "Years"


def _descendant_grains(levels: list[Attribute]) -> list[Attribute] | None:
    selected: list[Attribute] = []
    grains: list[str] = []
    for index, attr in enumerate(levels):
        grain = _GRAINS.get(attr.attr_type or "")
        if grain is not None:
            selected.append(attr)
            grains.append(grain)
            continue
        if index == len(levels) - 1 and attr.attr_type == "Days":
            break
        return None
    return selected if grains in _ACCEPTED else None


def _names_are_calendar(cm: CalcMember, cd: CubeDimension, dim: Dimension, selected: list[Attribute]) -> bool:
    names = " ".join([cd.name, dim.name, cm.hierarchy or ""] + [a.name for a in selected]).lower()
    return "fiscal" not in names and "445" not in names and "4-4-5" not in names


def _columns_are_ordered(
    state: CompileState, cd: CubeDimension, dim: Dimension, base: str, selected: list[Attribute]
) -> bool:
    if any(f.kind == "parent_child" and f.owner == dim.name for f in state.db.features):
        return False
    if any(len(attr.key_columns) != 1 or attr.order_by not in ("Key", "Name") for attr in selected):
        return False
    if any(getattr(attr, "hide_member_if", "Never") != "Never" for attr in selected):
        return False
    refs = [ref for attr in selected for ref in (attr.key_columns[0], attr.display_column)]
    if len({ref.table_id for ref in refs}) != 1 or any(state.db.column(ref) is None for ref in refs):
        return False
    if state.view_for_table.get(refs[0].table_id) is None:
        return False
    if any(parent.id not in child.related_attribute_ids for parent, child in zip(selected, selected[1:])):
        return False
    fact = base.split(".")[0]
    reachable = state.reachable(fact) | {fact}
    for attr in selected:
        own = state.dimension_names.get((cd.id, attr.id))
        target = state.attribute_tables.get((cd.id, attr.id))
        order_ref = attr.key_columns[0] if attr.order_by == "Key" else attr.display_column
        order_type = XS_TYPES.get(state.db.column_xs_type(order_ref))
        if own is None or target not in reachable or order_type not in ("number", "date", "string"):
            return False
    return True
