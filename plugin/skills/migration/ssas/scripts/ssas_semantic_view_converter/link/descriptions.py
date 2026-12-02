"""Human-readable descriptions for generated attributes, measures and tables."""

from __future__ import annotations

from ..model.cube import Attribute, CubeDimension, Dimension, Measure, MeasureGroup

_AGGREGATE_VERBS = {
    "Sum": "Sum of",
    "Count": "Count of",
    "DistinctCount": "Distinct count of",
    "Min": "Minimum of",
    "Max": "Maximum of",
    "LastNonEmpty": "Last non-empty value of",
    "FirstNonEmpty": "First non-empty value of",
    "LastChild": "Last value of",
    "FirstChild": "First value of",
}


def attribute_description(cd: CubeDimension, dim: Dimension, a: Attribute) -> str:
    text = f"{a.name} of the {cd.name} dimension"
    for h in dim.hierarchies:
        if a.id in h.level_attribute_ids:
            pos = h.level_attribute_ids.index(a.id)
            parent = (
                dim.attributes[h.level_attribute_ids[pos - 1]].name
                if pos and h.level_attribute_ids[pos - 1] in dim.attributes
                else None
            )
            text += f"; level {pos + 1} of the {h.name} hierarchy" + (f", within {parent}" if parent else "")
            break
    return text + "."


def measure_description(m: Measure, measure_group: MeasureGroup) -> str:
    verb = _AGGREGATE_VERBS.get(m.aggregate, f"{m.aggregate} of")
    target = m.source.column_id if m.source else "rows"
    return f"{verb} {target} in the {measure_group.name} measure group."


def table_description(alias: str, kind: str) -> str:
    readable = alias.replace("_", " ").title()
    if kind == "fact":
        return f"{readable} fact table at the source measure-group grain."
    if kind == "bridge":
        return f"{readable} many-to-many bridge."
    return f"{readable} dimension used for analysis and filtering."
