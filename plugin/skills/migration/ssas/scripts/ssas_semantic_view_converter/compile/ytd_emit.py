"""YTD window metric emission, its role grain and the plan the YTD families read."""

from __future__ import annotations

from .period_shift import unconverted


def emit_ytd(
    builder, member, cd, levels, period_attr, base: str, owner: str | None, description: str, meta: str
) -> None:
    year_keys = builder.linker.key_dimensions(cd.id, levels[0].id)
    period_keys = builder.linker.key_dimensions(cd.id, period_attr.id) if period_attr else None
    if not period_keys or not year_keys:
        builder._gap(member, f"No dimensions for the levels of [{member.cube_dimension}].[{member.hierarchy}]", owner)
        return
    alias = base.split(".")[0]
    period_dimensions = list(dict.fromkeys(period_keys + [builder.s.dimension_names[(cd.id, period_attr.id)]]))
    # Year keys in ORDER BY make Snowflake require them and keep them in the partition, so the
    # window resets per year; without them a month-only query returns a running total across years.
    order = list(dict.fromkeys([k for k in year_keys if k not in period_dimensions] + period_keys))
    expr = (
        f"SUM({base}) OVER (PARTITION BY EXCLUDING {', '.join(period_dimensions)} "
        f"ORDER BY {', '.join(order)} ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)"
    )
    builder._add_window(
        member,
        alias,
        expr,
        description,
        f"{meta}; year to date: group by {', '.join(year_keys)} and {', '.join(period_dimensions)} only",
    )
    builder.s.window_grains[builder.s.metric_ref[member.name]] = list(dict.fromkeys(year_keys + period_dimensions))
    _record_ytd_plan(builder, member, cd, levels, base, year_keys)
    builder.s.review_notes.append(
        f"{member.name} is a year-to-date window: Snowflake requires the query to group by "
        f"{', '.join(year_keys)} and {', '.join(period_dimensions)}, and it resets per year."
    )


def _ytd_role_grain(builder, cd, levels, base: str):
    usage = _ytd_role_usage(builder, cd, base)
    if usage is None:
        return None
    dim = builder.s.db.dimensions[cd.dimension_id]
    grain_id = usage.granularity_attribute_id or dim.key_attribute.id
    if usage.kind not in {"Regular", "Reference"}:
        builder.s.issue(
            "warning",
            "dimension_usage",
            cd.name,
            f"Ordinary YTD effective grain for {usage.kind} usage remains unverified",
        )
        return None
    if grain_id == dim.key_attribute.id:
        return usage, levels
    index = next((index for index, attr in enumerate(levels) if attr.id == grain_id), None)
    if index is None or index == 0:
        builder.s.issue(
            "warning",
            "dimension_usage",
            cd.name,
            f"Ordinary YTD relationship grain [{grain_id}] is not an accumulating hierarchy level",
        )
        return None
    return usage, levels[: index + 1]


def _ytd_role_usage(builder, cd, base: str):
    """The one measure-group usage of the role dimension behind the YTD base metric, or None with a warning."""
    groups = [
        group
        for group in builder.s.cube.measure_groups.values()
        if any(builder.s.metric_ref.get(measure.name) == base for measure in group.measures)
    ]
    usages = [usage for group in groups for usage in group.dimensions if usage.cube_dimension_id == cd.id]
    if len(groups) != 1 or len(usages) != 1:
        builder.s.issue(
            "warning",
            "dimension_usage",
            cd.name,
            f"Ordinary YTD requires one source measure-group role usage for {base}; effective grain unresolved",
        )
        return None
    return usages[0]


def _record_ytd_plan(builder, member, cd, levels, base: str, year_keys: list[str]) -> None:
    """Record exposed accumulation levels separately from full source hierarchy obligations."""
    grain = _ytd_role_grain(builder, cd, levels, base)
    if grain is None:
        return
    usage, effective_levels = grain
    if len(effective_levels) < len(levels):
        # The family exposes only the levels down to the relationship grain; the levels below stay in the plan.
        builder.s.issue(
            "warning",
            "calculated_member",
            f"{member.name}: ordinary YTD",
            f"Effective accumulation grain is [{effective_levels[-1].name}] from source relationship "
            "granularity; levels below it are not exposed: "
            + ", ".join(attr.name for attr in levels[len(effective_levels) :]),
        )
    entries: list[dict] = []
    for attr in effective_levels:
        keys = builder.linker.key_dimensions(cd.id, attr.id)
        name = builder.s.dimension_names.get((cd.id, attr.id))
        if not keys or name is None:
            message = (
                f"Ordinary YTD family requires exposed keys and a dimension for source level "
                f"[{cd.name}].[{member.hierarchy}].[{attr.name}]; the existing window is retained."
            )
            object_name = f"{member.name}: ordinary YTD"
            unconverted(builder, member, object_name, message, message, None)
            return
        entries.append(
            {
                "level": attr.name,
                "dimension": name,
                "key_dimensions": keys,
                "level_index": len(entries),
                "order_by": attr.order_by,
                "attribute_id": attr.id,
                "attribute_type": attr.attr_type,
            }
        )
    rule = builder.s.ytd_hierarchy_rules.get(member.name)
    builder.s.ytd_plan.append(
        {
            "name": builder.s.metric_ref[member.name].split(".")[-1],
            "ssas_name": member.name,
            "source_metric": base,
            "year_keys": year_keys,
            "levels": entries,
            "source_metric_metadata": dict(builder.s.source_metric_metadata.get(base, {})),
            "result_data_type": (
                member.properties.get("DATA_TYPE")
                or builder.s.source_metric_metadata.get(base, {}).get("source_data_type")
            ),
            "source_levels": [
                {"attribute_id": attr.id, "level": attr.name, "level_index": index} for index, attr in enumerate(levels)
            ],
            "effective_granularity_attribute_id": effective_levels[-1].id,
            "relationship_granularity_attribute_id": usage.granularity_attribute_id,
            "relationship_kind": usage.kind,
            "key_null_processing": usage.null_processing,
            "below_grain_levels": [
                {"attribute_id": attr.id, "level": attr.name, "status": "source_parity_required"}
                for attr in levels[len(effective_levels) :]
            ],
            "cube_dimension": cd.name,
            "cube_dimension_id": cd.id,
            "hierarchy": member.hierarchy,
            "unknown_member": builder.s.db.dimensions[cd.dimension_id].unknown_member,
            "explicit_year_boundary": member.periods_to_date_level,
            "all_behavior": "base_total" if rule else "unverified",
            "non_empty_behavior": member.properties.get("NON_EMPTY_BEHAVIOR"),
            "semantics": "resolved" if rule else "source",
            "source_script_sha256": None,
            **({"hierarchy_rule": rule} if rule else {}),
        }
    )
