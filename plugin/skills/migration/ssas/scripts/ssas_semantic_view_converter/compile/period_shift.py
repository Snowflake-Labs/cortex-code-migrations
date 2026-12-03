"""ParallelPeriod prior and growth metric emission and the plan the period-domain families read."""

from __future__ import annotations

from ..families.sql import growth_case
from ..model import semantic as sm
from ..model.naming import sql_comment, sql_name
from ..model.vocabulary import CheckColumn, GapKind
from ..tsql import XS_TYPES
from .period_keys import month_below, period_key_step, reviewed_period_key_step


def period_base(builder, member, owner: str | None):
    if member.note:
        builder._gap(member, member.note, owner)
        return None
    base = builder._table_metric_base(member)
    if base is None:
        builder._gap(member, "Prior period over a derived or semi-additive metric can't be a window metric", owner)
        return None
    cd, dim, levels = builder._levels(member)
    if cd is None:
        builder._gap(member, builder._unknown_dimension(member), owner)
        return None
    hierarchy = dim.hierarchy_named(member.hierarchy)
    if hierarchy and any(flag != "Never" for flag in hierarchy.hide_member_if):
        builder._gap(member, "Prior-period mapping for a ragged hierarchy is unsupported", owner)
        return None
    return base, cd, dim, levels


def encoded_shift(builder, member, cd, levels, base: str, owner: str | None, description: str, meta: str) -> None:
    located = _shift_level(builder, member, cd, levels, owner)
    if located is None:
        return
    year_attr, month_attr, step = located
    _emit_shift(builder, member, cd, year_attr, month_attr, step, base, owner, description, meta)


def _shift_level(builder, member, cd, levels, owner: str | None):
    index = next((i for i, attr in enumerate(levels) if attr.name == member.level), None)
    if index is None or index + 1 >= len(levels):
        builder._gap(member, f"Level [{member.level}] has no level below it in [{member.hierarchy}]", owner)
        return None
    year_attr, month_attr = levels[index], month_below(levels, index)
    step = period_key_step(builder, year_attr, month_attr) or reviewed_period_key_step(
        builder, cd, year_attr, month_attr
    )
    if step is None:
        builder._gap(
            member,
            f"The key of [{month_attr.name}] is not computed as <{year_attr.name}> * N + month. "
            f"Provide --period-key-step {cd.name}/{month_attr.name}=N after verifying N on data, "
            "or leave the prior-year metric unconverted",
            owner,
        )
        return None
    return year_attr, month_attr, step


def _emit_shift(
    builder, member, cd, year_attr, month_attr, step: int, base: str, owner: str | None, description: str, meta: str
) -> None:
    """One metric per source level: a Snowflake window metric requires its excluded dimensions, so it can't adapt."""
    year_keys = builder.linker.key_dimensions(cd.id, year_attr.id)
    period_keys = builder.linker.key_dimensions(cd.id, month_attr.id)
    if not year_keys or not period_keys or len(period_keys) != 1:
        builder._gap(member, f"No single-column key dimension for [{month_attr.name}]", owner)
        return
    alias = base.split(".")[0]
    period_dimensions = list(dict.fromkeys(period_keys + [builder.s.dimension_names[(cd.id, month_attr.id)]]))
    month_grain = list(dict.fromkeys(year_keys + period_dimensions))
    month_expr = _shift_expr(member, base, month_grain, period_keys[0], step * member.offset)
    builder._add_window(
        member,
        alias,
        month_expr,
        description,
        f"{meta}; level: {month_attr.name} (same {month_attr.name} {member.offset} "
        f"{year_attr.name} earlier){_growth_rule(member)}; group by {', '.join(month_grain)} only",
    )
    builder.s.window_grains[builder.s.metric_ref[member.name]] = month_grain
    _year_level_metric(builder, member, cd, year_attr, base, alias, description, meta)
    _intermediate_level_metrics(builder, member, cd, year_attr, month_attr, base, alias, description, meta)
    _all_level_metric(builder, member, base, alias, description, meta)
    _record_prior_plan(builder, member, cd, year_attr, month_attr, base)
    builder.s.issue(
        "warning",
        "calculated_member",
        member.name,
        f"ParallelPeriod split by source level: {month_attr.name} metric "
        f"({step * member.offset} keys = {member.offset} {year_attr.name}, step from hierarchy key "
        f"metadata), {year_attr.name}-level and All-level metrics. Missing prior is NULL; "
        + f"{EMPTY_AS_ZERO}. "
        + "These base-view windows shift by key distance over fact periods; the generated "
        "period-domain family is positional over dimension members and has prior-only rows.",
    )


def _record_prior_plan(builder, member, cd, year_attr, month_attr, base: str) -> None:
    """Source levels for the generated period-domain family; families/period_domain.py fails closed on gaps."""
    levels = builder._levels(member)[2]
    selected = levels[levels.index(year_attr) : levels.index(month_attr) + 1]
    entries = []
    for index, attr in enumerate(selected):
        suffix = "" if attr is month_attr else ("AT_YEAR" if index == 0 else f"AT_{sql_name(attr.name)}")
        entries.append(
            {
                "level": attr.name,
                "suffix": suffix,
                "order_by": attr.order_by,
                "key_dimensions": builder.linker.key_dimensions(cd.id, attr.id) or [],
                "dimension": builder.s.dimension_names.get((cd.id, attr.id)),
            }
        )
    builder.s.prior_plan.append(
        {
            "name": builder.s.metric_ref[member.name].split(".")[-1],
            "ssas_name": member.name,
            "kind": member.kind,
            "offset": member.offset,
            "source_metric": base,
            "cube_dimension": cd.name,
            "hierarchy": member.hierarchy,
            "shift_level_is_top": levels.index(year_attr) == 0,
            "levels": entries,
            **_null_processing(builder, cd, base),
        }
    )


def _null_processing(builder, cd, base: str) -> dict:
    """Role NullProcessing and Unknown member visibility; only one measure-group usage is unambiguous."""
    usages = [
        usage
        for group in builder.s.cube.measure_groups.values()
        if any(builder.s.metric_ref.get(measure.name) == base for measure in group.measures)
        for usage in group.dimensions
        if usage.cube_dimension_id == cd.id
    ]
    return {
        "key_null_processing": usages[0].null_processing if len(usages) == 1 else None,
        "unknown_member": builder.s.db.dimensions[cd.dimension_id].unknown_member,
    }


EMPTY_AS_ZERO = (
    "growth uses MDX empty-as-zero arithmetic: prior empty gives current, current empty gives "
    "-prior, both empty gives NULL; the prior-year metric stays NULL when absent"
)


def _growth_rule(member) -> str:
    return f"; {EMPTY_AS_ZERO}" if member.kind == "growth" else ""


def _shift_expr(member, base: str, grain: list[str], order: str, distance: int) -> str:
    """Growth follows MDX arithmetic: an empty operand counts as 0; both empty stays empty."""
    window = f"PARTITION BY EXCLUDING {', '.join(grain)} ORDER BY {order}"
    prior = f"SUM({base}) OVER ({window} RANGE BETWEEN {distance} PRECEDING AND {distance} PRECEDING)"
    if member.kind == "prior_period":
        return prior
    current = f"SUM({base}) OVER ({window} RANGE BETWEEN CURRENT ROW AND CURRENT ROW)"
    return growth_case(current, prior)


def _year_level_metric(builder, member, cd, year_attr, base: str, alias: str, description: str, meta: str) -> None:
    year_keys = builder.linker.key_dimensions(cd.id, year_attr.id)
    column = builder.s.db.column(year_attr.key_columns[0]) if len(year_attr.key_columns) == 1 else None
    if len(year_keys) != 1 or column is None or XS_TYPES.get(column.xs_type) != "number" or year_attr.order_by != "Key":
        _level_gap(
            builder,
            member,
            year_attr.name,
            f"[{year_attr.name}] needs one numeric key dimension ordered by Key for a RANGE window "
            f"(keys={year_keys}, xs_type={getattr(column, 'xs_type', None)}, order_by={year_attr.order_by})",
            owner=alias,
        )
        return
    grain = list(dict.fromkeys(year_keys + [builder.s.dimension_names[(cd.id, year_attr.id)]]))
    name = _add_level_metric(
        builder,
        member,
        alias,
        "AT_YEAR",
        _shift_expr(member, base, grain, year_keys[0], member.offset),
        description,
        f"{meta}; level: {year_attr.name}{_growth_rule(member)}; group by {', '.join(grain)} only",
    )
    builder.s.window_grains[name] = grain
    year, view = (
        builder.s.col_of(year_attr.key_columns[0]),
        builder.s.view_for_table.get(year_attr.key_columns[0].table_id),
    )
    if view:
        builder.s.validation.append(
            f"-- {sql_comment(member.name)} at [{sql_comment(year_attr.name)}]: RANGE {member.offset} on the year key assumes contiguous "
            f"integer keys; gaps must be 0.\nSELECT COUNT(*) AS {CheckColumn.GAPS} FROM (SELECT DISTINCT {year} AS y FROM {view}) a\n"
            f"WHERE a.y > (SELECT MIN({year}) FROM {view}) AND NOT EXISTS "
            f"(SELECT 1 FROM {view} b WHERE b.{year} = a.y - 1);"
        )


def _intermediate_level_metrics(
    builder, member, cd, year_attr, month_attr, base: str, alias: str, description: str, meta: str
) -> None:
    """One metric per level between Year and the shifted leaf (e.g. Quarter); fails closed without a key step."""
    levels = builder._levels(member)[2]
    start, end = levels.index(year_attr), levels.index(month_attr)
    for attr in levels[start + 1 : end]:
        year_keys = builder.linker.key_dimensions(cd.id, year_attr.id)
        keys = builder.linker.key_dimensions(cd.id, attr.id)
        step = period_key_step(builder, year_attr, attr) or reviewed_period_key_step(builder, cd, year_attr, attr)
        if not year_keys or not keys or len(keys) != 1 or step is None or attr.order_by != "Key":
            _level_gap(
                builder,
                member,
                attr.name,
                f"[{attr.name}] needs one Key-ordered key computed as <{year_attr.name}> * N + n "
                f"(or --period-key-step {cd.name}/{attr.name}=N) for a same-{attr.name} prior-year window",
                owner=alias,
            )
            continue
        grain = list(dict.fromkeys(year_keys + keys + [builder.s.dimension_names[(cd.id, attr.id)]]))
        name = _add_level_metric(
            builder,
            member,
            alias,
            f"AT_{sql_name(attr.name)}",
            _shift_expr(member, base, grain, keys[0], step * member.offset),
            description,
            f"{meta}; level: {attr.name}{_growth_rule(member)}; group by {', '.join(grain)} only",
        )
        builder.s.window_grains[name] = grain


def _all_level_metric(builder, member, base: str, alias: str, description: str, meta: str) -> None:
    deviation = (
        "all_level: source returns 'NA' string; target NULL"
        if member.kind == "growth"
        else "all_level: ParallelPeriod of the All member is empty in SSAS; target NULL"
    )
    _add_level_metric(
        builder,
        member,
        alias,
        "AT_ALL",
        f"{base} * CAST(NULL AS NUMBER)",
        description,
        f"{meta}; level: (All) only; {deviation}",
    )
    builder.s.issue("warning", "calculated_member", member.name, f"Documented deviation: {deviation}.")


def _add_level_metric(builder, member, alias: str, suffix: str, expr: str, description: str, meta: str) -> str:
    name = builder.s.safe_name(alias, f"{sql_name(member.name)}_{suffix}")
    text = f"{description} ({meta})" if description else meta
    builder.s.tables[alias].metrics.append(
        sm.Metric(name=name, expr=expr, description=text, synonyms=[], private=not member.visible)
    )
    builder.s.counts["window_metrics"] += 1
    return f"{alias}.{name}"


def _level_gap(builder, member, level: str, reason: str, owner: str | None) -> None:
    unconverted(builder, member, f"{member.name}: [{level}] level", f"Fail closed: {reason}", reason, owner)


def unconverted(builder, member, object_name: str, issue: str, message: str, owner: str | None) -> None:
    builder.s.issue("warning", "calculated_member", object_name, issue)
    builder.s.unconverted.append(
        {
            "kind": GapKind.UNCONVERTED_CALCULATED_MEMBER,
            "object": object_name,
            "message": message,
            "evidence": member.expression,
            "table": owner,
        }
    )
