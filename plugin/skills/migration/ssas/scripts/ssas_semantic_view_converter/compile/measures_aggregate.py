"""SSAS measure aggregates recorded as semantic-view metrics."""

from __future__ import annotations

import re
from collections.abc import Callable

from ..link.descriptions import measure_description
from ..model import semantic as sm
from ..model.naming import sql_name
from ..model.vocabulary import GapKind
from ..read.mdx_kinds import IIF_SAFE_DIVIDE

RATE_HINT = re.compile(r"\b(rate|percent|pct|ratio)\b|%", re.I)
SEMI_ADDITIVE = {
    "LastNonEmpty": "ascending",
    "LastChild": "ascending",
    "FirstNonEmpty": "descending",
    "FirstChild": "descending",
}
SIMPLE_AGG = {"Sum": "SUM", "Min": "MIN", "Max": "MAX"}
_NAME_ON_COLLISION = {
    "Sum": "TOTAL_{}",
    "Count": "{}_COUNT",
    "DistinctCount": "{}_DISTINCT_COUNT",
    "Min": "MIN_{}",
    "Max": "MAX_{}",
}


def add_measure(builder, measure_group, alias: str, measure) -> None:
    label = f"[Measures].[{measure.name}]"
    if measure.measure_expression:
        builder.s.not_converted(
            GapKind.UNCONVERTED_MEASURE,
            measure.name,
            "MeasureExpression is not converted",
            measure.measure_expression,
            alias,
        )
        return
    built = measure_expression(builder, measure_group, alias, measure, label)
    if built is not None:
        _record(builder, measure_group, alias, measure, label, *built)


def add_calculated(builder, member) -> None:
    located = _owner(builder, member)
    if located is None:
        return
    owner, tables = located
    _non_empty(builder, member, tables)
    description, meta = _meta(member)
    handler = CALCULATED_FAMILIES.get(member.kind)
    if handler is None:
        reason = member.note or "MDX expression has no deterministic semantic-view equivalent"
        builder._gap(member, reason, owner)
        return
    handler(builder, member, owner, description, meta)


def measure_expression(builder, measure_group, alias: str, measure, label: str):
    col = f"{alias}.{builder.s.col_of(measure.source)}" if measure.source else None
    leaf = _null_processed_leaf(builder, measure, col)
    non_additive: list[sm.NonAdditive] = []
    if measure.aggregate == "Count":
        return (f"COUNT({col})" if col else "COUNT(*)"), non_additive, col
    if measure.aggregate == "DistinctCount" and col:
        return f"COUNT(DISTINCT {col})", non_additive, col
    if measure.aggregate in SIMPLE_AGG and col:
        return f"{SIMPLE_AGG[measure.aggregate]}({leaf})", non_additive, col
    if measure.aggregate in SEMI_ADDITIVE and col:
        return _semi_additive(builder, measure_group, measure, label, col, non_additive)
    builder.s.not_converted(
        GapKind.UNCONVERTED_MEASURE,
        measure.name,
        f"Aggregate function {measure.aggregate} is not converted",
        f"{label} aggregate {measure.aggregate} over {col or 'rows'}",
        alias,
    )
    return None


def _null_processed_leaf(builder, measure, col: str | None) -> str | None:
    numeric = measure.source_data_type in {
        "TinyInt",
        "UnsignedTinyInt",
        "SmallInt",
        "UnsignedSmallInt",
        "Integer",
        "UnsignedInt",
        "BigInt",
        "UnsignedBigInt",
        "Single",
        "Double",
        "Decimal",
        "Numeric",
        "Currency",
    }
    mode = measure.null_processing
    if col is None or mode == "Preserve":
        return col
    if numeric and mode in ("Automatic", "ZeroOrBlank") and measure.aggregate == "Sum":
        # Process each present source row; an absent fact group must remain empty.
        return f"COALESCE({col}, 0)"
    if mode != "Automatic" or numeric:
        builder.s.issue(
            "warning",
            "measure",
            measure.name,
            f"Source NullProcessing={mode} with DataType={measure.source_data_type or 'unknown'} "
            f"and aggregate {measure.aggregate} is retained as metadata but not applied; "
            "only numeric SUM Automatic/ZeroOrBlank leaf conversion is supported. Review NULL-cell parity.",
        )
    return col


def _semi_additive(builder, measure_group, measure, label: str, col: str, non_additive: list[sm.NonAdditive]):
    time_keys = builder._time_keys(measure_group)
    if not time_keys:
        builder.s.not_converted(
            GapKind.UNCONVERTED_MEASURE,
            measure.name,
            f"{measure.aggregate} needs a time dimension on [{measure_group.name}]; none found",
            f"{label} aggregate {measure.aggregate} over {col}",
            col.split(".", 1)[0],
        )
        return None
    direction = "latest" if SEMI_ADDITIVE[measure.aggregate] == "ascending" else "earliest"
    for ref in time_keys:
        table, dim = ref.split(".", 1)
        non_additive.append(sm.NonAdditive(table, dim, SEMI_ADDITIVE[measure.aggregate]))
    builder.s.issue(
        "warning",
        "measure",
        measure.name,
        f"{measure.aggregate} converted to SUM NON ADDITIVE BY {', '.join(time_keys)}: it takes the "
        f"{direction} period in each group, which can differ from SSAS when the measure is NULL in that period",
    )
    return f"SUM({col})", non_additive, col


def _record(builder, measure_group, alias: str, measure, label: str, expr: str, non_additive, col: str | None) -> None:
    base = sql_name(measure.name)
    column = col.split(".", 1)[1] if col else None
    alternative = _NAME_ON_COLLISION.get(measure.aggregate, "{}_METRIC").format(base)
    name = builder.s.safe_name(alias, base, alternative=alternative)
    notes = [f"SSAS {label} ({measure.aggregate})"]
    if measure.display_folder:
        notes.append(f"folder {measure.display_folder}")
    if measure.format_string:
        notes.append(f"format {measure.format_string}")
    key = f"{alias}.{name}"
    if measure.aggregate in ("LastNonEmpty", "FirstNonEmpty"):
        builder.s.nonempty_metrics[key] = {
            "column": column,
            "time": builder._time_keys(measure_group),
            "direction": "DESC" if measure.aggregate == "LastNonEmpty" else "ASC",
        }
    description = measure.description or measure_description(measure, measure_group)
    synonyms = [measure.name] if measure.name.upper() != name.upper() else []
    builder.s.tables[alias].metrics.append(
        sm.Metric(
            name=name,
            expr=expr,
            description=f"{description} ({'; '.join(notes)})",
            synonyms=synonyms,
            private=not measure.visible,
            non_additive=non_additive,
        )
    )
    _track(builder, measure, alias, name, key, expr, column, non_additive)


def _track(builder, measure, alias: str, name: str, key: str, expr: str, column: str | None, non_additive) -> None:
    builder.s.metric_ref[measure.name] = key
    builder.s.source_metric_metadata[key] = {
        "measure_id": measure.id,
        "source_data_type": measure.source_data_type,
        "null_processing": measure.null_processing,
        "aggregate": measure.aggregate,
    }
    builder.s.counts["converted_metrics"] += 1
    if non_additive:
        builder.non_additive.add(key)
    elif measure.visible:
        builder.s.metric_parity.append((alias, name, expr.replace(f"{alias}.", "")))
    if (
        measure.aggregate == "Sum"
        and column
        and (RATE_HINT.search(measure.name) or RATE_HINT.search(measure.display_folder or ""))
    ):
        builder.s.rate_like_measures.append(key)
        builder.s.issue(
            "warning",
            "measure",
            measure.name,
            "Looks like a rate or percentage but SSAS sums it. Kept as SUM for parity; it is only "
            "meaningful at its native grain.",
        )


def _owner(builder, member):
    missing = [name for name in member.measures if name not in builder.s.metric_ref]
    group_name = member.properties.get("ASSOCIATED_MEASURE_GROUP")
    group = next((item for item in builder.s.cube.measure_groups.values() if item.name == group_name), None)
    refs = [builder.s.metric_ref[name] for name in member.measures if name in builder.s.metric_ref]
    tables = {ref.split(".")[0] for ref in refs if "." in ref}
    owner = builder.s.fact_alias.get(group.id) if group else None
    owner = owner or (next(iter(tables)) if len(tables) == 1 else None)
    if missing:
        builder._gap(member, f"References measures that were not converted: {missing}", owner)
        return None
    return owner, tables


def _non_empty(builder, member, tables: set[str]) -> None:
    behavior = member.properties.get("NON_EMPTY_BEHAVIOR")
    if not behavior:
        return
    foreign = [
        name
        for name in re.findall(r"\[([^\]]+)\]", behavior)
        if name in builder.s.metric_ref and builder.s.metric_ref[name].split(".")[0] not in tables
    ]
    if foreign:
        builder.s.issue(
            "warning",
            "calculated_member",
            member.name,
            f"NON_EMPTY_BEHAVIOR uses {foreign} from another measure group; SSAS may blank cells "
            "this metric shows. Not carried over.",
        )


def _meta(member) -> tuple[str, str]:
    meta = f"SSAS calculated member [{member.name}]"
    if member.properties.get("FORMAT_STRING"):
        meta += f"; format {member.properties['FORMAT_STRING']}"
    if member.properties.get("DISPLAY_FOLDER"):
        meta += f"; folder {member.properties['DISPLAY_FOLDER']}"
    return member.properties.get("DESCRIPTION") or "", meta


def _derived(builder, member, owner: str | None, description: str, meta: str) -> None:
    expr = re.sub(
        r"\[Measures\]\s*\.\s*\[([^\]]+)\]",
        lambda match: builder.s.metric_ref[match.group(1)],
        member.expression,
        flags=re.I,
    )
    expr = _DERIVED_EXPRESSIONS[member.kind](builder, member, re.sub(r"\s+", " ", expr).strip())
    if "/" in expr:
        builder.s.issue(
            "warning",
            "calculated_member",
            member.name,
            "Division by zero returns an error in Snowflake where MDX returns infinity; consider DIV0NULL",
        )
    name = builder.s.reserve_view_metric(sql_name(member.name))
    builder._add_derived(member, name, expr, description, meta)
    if member.kind == "alias":
        builder.underlying[member.name] = builder.underlying.get(
            member.measures[0], builder.s.metric_ref[member.measures[0]]
        )


def _alias_expression(builder, member, expr: str) -> str:
    summed = re.fullmatch(r"SUM\s*\((.*)\)", expr, re.I | re.S)
    return summed.group(1).strip() if summed else expr


# The metric expression of each derived kind, from its rewritten and whitespace-normalized MDX.
_DERIVED_EXPRESSIONS: dict[str, Callable[..., str]] = {
    "alias": _alias_expression,
    "arithmetic": lambda builder, member, expr: expr,
    "safe_divide": lambda builder, member, expr: _safe_divide(builder, member),
}


def _window(name: str) -> Callable[..., None]:
    """A handler in measures_windows, imported on first use (that module imports the period families)."""

    def handler(builder, member, owner: str | None, description: str, meta: str) -> None:
        from ..compile import measures_windows

        getattr(measures_windows, name)(builder, member, owner, description, meta)

    return handler


# Calculated-member kind (read.mdx_kinds) -> the family that converts it; any other kind is a gap.
CALCULATED_FAMILIES: dict[str, Callable[..., None]] = {
    "alias": _derived,
    "arithmetic": _derived,
    "safe_divide": _derived,
    "ytd": _window("add_ytd"),
    "prior_period": _window("add_period_shift"),
    "growth": _window("add_period_shift"),
}


def _safe_divide(builder, member) -> str:
    match = IIF_SAFE_DIVIDE.fullmatch(member.expression)
    assert match is not None
    numerator = re.sub(
        r"\[Measures\]\s*\.\s*\[([^\]]+)\]",
        lambda found: builder.s.metric_ref[found.group(1)],
        match.group(2),
        flags=re.I,
    )
    # IIF(den = 0, NULL, num / den): an empty divisor is 0 in MDX, so both give NULL. DIV0NULL would give 0.
    return f"({numerator.strip()}) / NULLIF({builder.s.metric_ref[match.group(1)]}, 0)"
