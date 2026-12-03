"""Cube and dimension objects inside an SSAS database document."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ..model.cube import (
    Attribute,
    Cube,
    CubeDimension,
    Dimension,
    Hierarchy,
    Measure,
    MeasureGroup,
    MeasureGroupDimension,
    MemberDataItem,
    Partition,
)
from .xml import MG_DIMENSION_KINDS, XSI_TYPE, E, _column_ref, _text, required_text


def read_dimension(dim: ET.Element, database_collation: str | None = None) -> Dimension:
    parsed = Dimension(
        id=required_text(dim, "ID", "Dimension"),
        name=required_text(dim, "Name", "Dimension"),
        description=_text(dim, "Description"),
        unknown_member=_text(dim, "UnknownMember", "None"),
        dimension_type=_text(dim, "Type"),
    )
    collation = _text(dim, "Collation") or database_collation
    for node in dim.findall(f"{E}Attributes/{E}Attribute"):
        attr = read_attribute(node, collation)
        parsed.attributes[attr.id] = attr
    for node in dim.findall(f"{E}Hierarchies/{E}Hierarchy"):
        parsed.hierarchies.append(_hierarchy(node))
    return parsed


def read_cube(cube: ET.Element) -> Cube:
    parsed = Cube(
        id=required_text(cube, "ID", "Cube"),
        name=required_text(cube, "Name", "Cube"),
        description=_text(cube, "Description"),
    )
    for node in cube.findall(f"{E}Dimensions/{E}Dimension"):
        cube_dim = CubeDimension(
            required_text(node, "ID", "Cube dimension"),
            required_text(node, "Name", "Cube dimension"),
            required_text(node, "DimensionID", "Cube dimension"),
        )
        parsed.dimensions[cube_dim.id] = cube_dim
    for node in cube.findall(f"{E}MeasureGroups/{E}MeasureGroup"):
        group = _measure_group(node)
        parsed.measure_groups[group.id] = group
    commands = [_text(cmd, "Text", "") for cmd in cube.findall(f"{E}MdxScripts/{E}MdxScript/{E}Commands/{E}Command")]
    parsed.mdx_script = "\n".join(commands)
    parsed.has_cell_security = cube.find(f".//{E}CellPermission") is not None
    return parsed


def read_attribute(node: ET.Element, collation: str | None = None) -> Attribute:
    key_nodes = node.findall(f"{E}KeyColumns/{E}KeyColumn")
    keys = [_column_ref(key.find(E + "Source")) for key in key_nodes]
    name_col = node.find(E + "NameColumn")
    rollups = {
        tag: node.find(E + tag) for tag in ("UnaryOperatorColumn", "CustomRollupColumn", "CustomRollupPropertiesColumn")
    }
    return Attribute(
        id=required_text(node, "ID", "Attribute"),
        name=required_text(node, "Name", "Attribute"),
        key_columns=[key for key in keys if key is not None],
        key_items=[_member_item(item, collation) for item, ref in zip(key_nodes, keys) if ref is not None],
        name_item=_member_item(name_col, collation) if name_col is not None else None,
        name_column=_column_ref(name_col.find(E + "Source")) if name_col is not None else None,
        is_key=_text(node, "Usage") == "Key",
        visible=_text(node, "AttributeHierarchyVisible", "true").lower() != "false",
        display_folder=_text(node, "AttributeHierarchyDisplayFolder"),
        related_attribute_ids=[
            required_text(rel, "AttributeID", "Attribute relationship")
            for rel in node.findall(f"{E}AttributeRelationships/{E}AttributeRelationship")
        ],
        description=_text(node, "Description"),
        attr_type=_text(node, "Type"),
        order_by=_text(node, "OrderBy", "Key"),
        usage=_text(node, "Usage") or "Regular",
        unary_operator_column=_rollup_ref(rollups["UnaryOperatorColumn"]),
        custom_rollup_column=_rollup_ref(rollups["CustomRollupColumn"]),
        custom_rollup_properties_column=_rollup_ref(rollups["CustomRollupPropertiesColumn"]),
        rollup_bindings={
            tag: ET.tostring(column, encoding="unicode") for tag, column in rollups.items() if column is not None
        },
    )


def _member_item(node: ET.Element, collation: str | None = None) -> MemberDataItem:
    trimming = _text(node, "Trimming", "Right")
    if trimming not in {"Right", "Left", "LeftRight", "None"}:
        raise ValueError(f"Unsupported member DataItem Trimming={trimming}")
    format_value = _text(node, "Format")
    format_modes = {"TrimRight": "Right", "TrimLeft": "Left", "TrimAll": "LeftRight", "TrimNone": "None"}
    if format_value in format_modes:
        if node.find(E + "Trimming") is not None and trimming != format_modes[format_value]:
            raise ValueError("Conflicting member DataItem Format and Trimming")
        trimming = format_modes[format_value]
    elif format_value and _text(node, "DataType") in {"Char", "WChar"}:
        raise ValueError(f"Unsupported text member DataItem Format={format_value}")
    return MemberDataItem(
        _text(node, "DataType"),
        trimming,
        format_value,
        _text(node, "Collation") or collation,
        _text(node, "NullProcessing", "Automatic"),
    )


def _rollup_ref(column: ET.Element | None):
    return _column_ref(column.find(E + "Source")) if column is not None else None


def _hierarchy(node: ET.Element) -> Hierarchy:
    levels = node.findall(f"{E}Levels/{E}Level")
    return Hierarchy(
        name=required_text(node, "Name", "Hierarchy"),
        level_attribute_ids=[required_text(level, "SourceAttributeID", "Hierarchy level") for level in levels],
        level_names=[required_text(level, "Name", "Hierarchy level") for level in levels],
        hide_member_if=[_text(level, "HideMemberIf", "Never") for level in levels],
    )


def _measure_group(node: ET.Element) -> MeasureGroup:
    group = MeasureGroup(
        id=required_text(node, "ID", "Measure group"),
        name=required_text(node, "Name", "Measure group"),
        fact_table_id=None,
        description=_text(node, "Description"),
    )
    for measure in node.findall(f"{E}Measures/{E}Measure"):
        read_measure(group, measure)
    for dimension in node.findall(f"{E}Dimensions/{E}Dimension"):
        group.dimensions.append(read_mg_dimension(dimension))
    _partitions(group, node)
    return group


def read_measure(group: MeasureGroup, node: ET.Element) -> None:
    source = node.find(E + "Source")
    binding = source.find(E + "Source") if source is not None else None
    ref = _column_ref(binding)
    binding_kind = binding.get(XSI_TYPE) if binding is not None else None
    table_id = _text(binding, "TableID")
    if group.fact_table_id is None and binding_kind in {"ColumnBinding", "RowBinding"}:
        group.fact_table_id = table_id
    group.measures.append(
        Measure(
            id=required_text(node, "ID", "Measure"),
            name=required_text(node, "Name", "Measure"),
            aggregate=_text(node, "AggregateFunction", "Sum"),
            source=ref,
            display_folder=_text(node, "DisplayFolder"),
            format_string=_text(node, "FormatString"),
            visible=_text(node, "Visible", "true").lower() != "false",
            measure_expression=_text(node, "MeasureExpression"),
            description=_text(node, "Description"),
            source_data_type=_text(source, "DataType"),
            null_processing=_text(source, "NullProcessing", "Automatic"),
        )
    )


def _partitions(group: MeasureGroup, node: ET.Element) -> None:
    for partition in node.findall(f"{E}Partitions/{E}Partition"):
        source = partition.find(E + "Source")
        binding = source.get(XSI_TYPE) if source is not None else None
        part = Partition(
            name=required_text(partition, "Name", "Partition"),
            binding=binding or "Unknown",
            table_id=_text(source, "TableID"),
            query=_text(source, "QueryDefinition"),
        )
        group.partitions.append(part)
        if group.fact_table_id is None and part.table_id:
            group.fact_table_id = part.table_id


def read_mg_dimension(node: ET.Element) -> MeasureGroupDimension:
    xsi_type = node.get(XSI_TYPE)
    kind = MG_DIMENSION_KINDS.get(xsi_type, xsi_type) if xsi_type else "Unknown"
    measure_group_dimension = MeasureGroupDimension(
        cube_dimension_id=required_text(node, "CubeDimensionID", "Measure group dimension"), kind=kind
    )
    _granularity(measure_group_dimension, node)
    measure_group_dimension.intermediate_cube_dimension_id = _text(node, "IntermediateCubeDimensionID")
    measure_group_dimension.intermediate_attribute_id = _text(node, "IntermediateGranularityAttributeID")
    measure_group_dimension.intermediate_measure_group_id = _text(node, "MeasureGroupID")
    return measure_group_dimension


def _granularity(measure_group_dimension: MeasureGroupDimension, node: ET.Element) -> None:
    for attr in node.findall(f"{E}Attributes/{E}Attribute"):
        if _text(attr, "Type") != "Granularity":
            continue
        measure_group_dimension.granularity_attribute_id = _text(attr, "AttributeID")
        key_columns = attr.findall(f"{E}KeyColumns/{E}KeyColumn")
        keys = [_column_ref(key.find(E + "Source")) for key in key_columns]
        measure_group_dimension.fact_columns = [key for key in keys if key is not None]
        measure_group_dimension.null_processing = next(
            (_text(key, "NullProcessing") for key in key_columns if _text(key, "NullProcessing")), None
        )
