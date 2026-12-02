"""Which hierarchy and levels a YTD member runs over, from cube evidence or a reviewed binding."""

from __future__ import annotations

from dataclasses import replace

from ..model.levels import is_level
from ..read.mdx import parse_script
from ..read.mdx_kinds import YEAR_BOUNDARY_ONLY
from ..tsql import XS_TYPES


def resolved_ytd_member(builder, member):
    """Bind a YTD that names no hierarchy when its display folder agrees on one (R3); else leave the gap.

    An explicit hierarchy (R1) already resolves on the existing path: its first level is the year.
    A dimension with a single hierarchy is not evidence on its own.
    """
    if member.kind != "ytd" or member.hierarchy or len(member.measures) != 1 or "]" in member.measures[0]:
        return member
    cd = builder.s.cube.dimension_named(member.cube_dimension)
    if cd is None:
        return member
    dim = builder.s.db.dimensions[cd.dimension_id]
    siblings = _folder_hierarchies(builder, member)
    hierarchy = dim.hierarchy_named(siblings.pop()) if len(siblings) == 1 else None
    year = _year_level(dim, hierarchy) if hierarchy is not None else None
    if year is None:
        return member
    path = f"[{member.cube_dimension}].[{hierarchy.name}]"
    builder.s.ytd_hierarchy_rules[member.name] = "R3"
    builder.s.issue(
        "warning",
        "calculated_member",
        member.name,
        f"YTD names no hierarchy; R3 resolved {path} with year level [{year}] from cube evidence "
        "(the one hierarchy every other member of its display folder uses on this dimension). "
        f"NON_EMPTY_BEHAVIOR dependency retained as metadata: "
        f"{member.properties.get('NON_EMPTY_BEHAVIOR')}; not a business filter.",
    )
    return replace(
        member,
        expression=f"SUM(PeriodsToDate({path}.[{year}], {path}.CurrentMember), [Measures].[{member.measures[0]}])",
        hierarchy=hierarchy.name,
        periods_to_date_level=year,
        level=None,
        note=None,
        properties=dict(member.properties),
    )


def _year_level(dim, hierarchy) -> str | None:
    """The hierarchy's first level when it is the year (ASSL Years type, or the name on untyped projects)."""
    first = hierarchy.level_attribute_ids[0] if hierarchy.level_attribute_ids else None
    attr = dim.attributes.get(first)
    if attr is None or not hierarchy.level_names:
        return None
    return hierarchy.level_names[0] if is_level(attr, "Years", "year") else None


def _folder_hierarchies(builder, member) -> set[str]:
    folder = member.properties.get("DISPLAY_FOLDER")
    others = [
        other
        for other in builder.members
        if other.name != member.name
        and folder
        and other.cube_dimension == member.cube_dimension
        and other.properties.get("DISPLAY_FOLDER") == folder
    ]
    return {other.hierarchy for other in others} if others and all(o.hierarchy for o in others) else set()


def reviewed_ytd_member(builder, member):
    """Apply only exact reviewed bindings; folders and sibling members are not evidence."""
    bindings = builder.s.o.calculated_hierarchies
    if not bindings:
        return member
    members = parse_script(builder.s.cube.mdx_script)
    for name, binding in bindings.items():
        _check_reviewed_binding(builder, members, name, binding)
    binding = bindings.get(member.name)
    if binding is None or member.hierarchy:
        return member
    return _bind_reviewed_hierarchy(builder, member, binding)


def _check_reviewed_binding(builder, members, name: str, binding: dict) -> None:
    """A --calculated-hierarchy binding must name one YTD member and a natural Year/Month hierarchy it can use."""
    matches = [item for item in members if item.name == name]
    if len(matches) != 1 or matches[0].kind != "ytd":
        raise ValueError(f"--calculated-hierarchy member {name!r} must name exactly one YTD calculated member")
    source = matches[0]
    if binding["cubeDimension"] != source.cube_dimension:
        raise ValueError(
            f"--calculated-hierarchy for {name!r} must use expression cube dimension "
            f"{source.cube_dimension!r}, not {binding['cubeDimension']!r}"
        )
    if source.hierarchy and source.hierarchy != binding["hierarchy"]:
        raise ValueError(
            f"--calculated-hierarchy for {name!r} conflicts with expression hierarchy {source.hierarchy!r}"
        )
    candidate = replace(source, hierarchy=binding["hierarchy"], note=None)
    cd, dim, levels = builder._levels(candidate)
    hierarchy = dim.hierarchy_named(candidate.hierarchy) if dim else None
    if cd is None or hierarchy is None:
        raise ValueError(
            f"--calculated-hierarchy for {name!r}: cube hierarchy "
            f"{candidate.cube_dimension}/{candidate.hierarchy} not found"
        )
    if not _natural_ytd_grain(builder, dim, hierarchy, levels):
        raise ValueError(
            f"--calculated-hierarchy for {name!r} requires a natural, key-ordered "
            "Year/Month hierarchy with supported numeric keys"
        )


def _bind_reviewed_hierarchy(builder, member, binding: dict):
    """Give a hierarchy-less YTD member its reviewed hierarchy and record the decision as a warning."""
    bound = replace(member, hierarchy=binding["hierarchy"], note=None)
    builder.s.issue(
        "warning",
        "calculated_member",
        member.name,
        f"Reviewed --calculated-hierarchy binding: {binding['cubeDimension']}/{binding['hierarchy']}. "
        f"Source ambiguity: {member.note or 'YTD names no hierarchy'}. "
        "This explicit decision is not inferred from DISPLAY_FOLDER or sibling members.",
    )
    behavior = member.properties.get("NON_EMPTY_BEHAVIOR")
    if behavior:
        builder.s.issue(
            "warning",
            "calculated_member",
            member.name,
            f"NON_EMPTY_BEHAVIOR={behavior} is unverified and not carried over. "
            "It is not treated as a filter; review SSAS empty-cell parity separately from the hierarchy binding.",
        )
    return bound


def _natural_ytd_grain(builder, dim, hierarchy, levels) -> bool:
    if not _natural_hierarchy(builder, dim, hierarchy, levels):
        return False
    selected = _year_to_month_levels(levels)
    return selected is not None and _numeric_key_levels(builder, selected)


def _natural_hierarchy(builder, dim, hierarchy, levels) -> bool:
    """Every level of a non-ragged, non-parent-child hierarchy, each related to the one above it."""
    if len(levels) < 2 or len(levels) != len(hierarchy.level_attribute_ids):
        return False
    if any(flag != "Never" for flag in hierarchy.hide_member_if):
        return False
    if any(feature.kind == "parent_child" and feature.owner == dim.name for feature in builder.s.db.features):
        return False
    return all(parent.id in child.related_attribute_ids for parent, child in zip(levels, levels[1:]))


def _year_to_month_levels(levels):
    """Year, optional Quarter levels, then Month; None for any other shape."""
    # Older ASSL projects omit Attribute.Type; explicit level names still identify
    # the grain, but cannot replace the natural relationships or numeric ordering.
    month_index = next((index for index, attr in enumerate(levels[1:], 1) if is_level(attr, "Months", "month")), None)
    if month_index is None or not is_level(levels[0], "Years", "year"):
        return None
    selected = levels[: month_index + 1]
    return selected if all(is_level(attr, "Quarters", "quarter") for attr in selected[1:-1]) else None


def _numeric_key_levels(builder, selected) -> bool:
    """One numeric, key-ordered key column per level, all in one table."""
    if any(len(attr.key_columns) != 1 or attr.order_by != "Key" for attr in selected):
        return False
    refs = [attr.key_columns[0] for attr in selected]
    if len({ref.table_id for ref in refs}) != 1:
        return False
    return all(
        (column := builder.s.db.column(ref)) is not None and XS_TYPES.get(column.xs_type) == "number" for ref in refs
    )


def ytd_base(builder, member, owner: str | None):
    base = builder._table_metric_base(member)
    if base is None:
        builder._gap(member, "YTD over a derived or semi-additive metric can't be a window metric", owner)
        return None
    if not member.hierarchy:
        builder._gap(member, (member.note or "YTD names no hierarchy") + builder._hierarchy_hint(member), owner)
        return None
    cd, dim, levels = builder._levels(member)
    if cd is None:
        builder._gap(member, builder._unknown_dimension(member), owner)
        return None
    if len(levels) < 2:
        builder._gap(
            member, f"Hierarchy [{member.cube_dimension}].[{member.hierarchy}] not found or has a single level", owner
        )
        return None
    if member.periods_to_date_level and not _explicit_ytd_ready(builder, member, dim, levels, base, owner):
        return None
    return base, cd, levels


def _explicit_ytd_ready(builder, member, dim, levels, base: str, owner: str | None) -> bool:
    hierarchy = dim.hierarchy_named(member.hierarchy)
    boundary = member.periods_to_date_level
    if (
        hierarchy is None
        or len(hierarchy.level_names) != len(hierarchy.level_attribute_ids)
        or not hierarchy.level_names
        or hierarchy.level_names[0] != boundary
        or hierarchy.level_names.count(boundary) != 1
        or len(set(hierarchy.level_attribute_ids)) != len(hierarchy.level_attribute_ids)
    ):
        builder._gap(
            member,
            f"PeriodsToDate boundary [{boundary}] must name the unique first level of "
            f"[{member.cube_dimension}].[{member.hierarchy}]",
            owner,
        )
        return False
    if member.boundary_needs_years_type and levels[0].attr_type != "Years":
        builder._gap(member, YEAR_BOUNDARY_ONLY, owner)
        return False
    if not _natural_ytd_grain(builder, dim, hierarchy, levels):
        builder._gap(
            member,
            "Explicit PeriodsToDate requires a complete natural, key-ordered "
            "Year/Month hierarchy with supported numeric keys",
            owner,
        )
        return False
    measures = [
        measure
        for group in builder.s.cube.measure_groups.values()
        for measure in group.measures
        if builder.s.metric_ref.get(measure.name) == base
    ]
    if len(measures) != 1 or measures[0].aggregate != "Sum":
        builder._gap(
            member,
            "Explicit PeriodsToDate requires one source Sum base measure; "
            "SUM/AGGREGATE equivalence is not established for other aggregates",
            owner,
        )
        return False
    builder.s.issue(
        "warning",
        "calculated_member",
        member.name,
        f"Explicit PeriodsToDate boundary [{boundary}] verified against the hierarchy first level; "
        "no ASSL time type is inferred. Source empty-cell parity remains unverified.",
    )
    return True


def ytd_level(builder, member, levels):
    if member.expression.lstrip().upper().startswith("AGGREGATE(PERIODSTODATE"):
        return next(
            (attr for attr in reversed(levels[1:]) if is_level(attr, "Months", "month", word=False)), levels[-1]
        )
    if member.level:
        return next((attr for attr in levels if attr.name == member.level), None)
    period_attr = next(
        (attr for attr in reversed(levels[1:]) if is_level(attr, "Months", "month", word=False)), levels[1]
    )
    builder.s.issue(
        "warning",
        "calculated_member",
        member.name,
        f"YTD over [{member.hierarchy}].CurrentMember accumulates at whatever level is queried in SSAS; "
        f"converted at the [{period_attr.name}] level.",
    )
    return period_attr
