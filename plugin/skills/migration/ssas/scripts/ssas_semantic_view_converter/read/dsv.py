"""Data-source view tables, keys, and relationships."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ..model.cube import DsvColumn, DsvRelationship, DsvTable, MdDatabase
from .xml import MSDATA, MSPROP, XS, E, required_attr


def read_dsv(dsv: ET.Element, model: MdDatabase) -> None:
    schema = dsv.find(f"{E}Schema/{XS}schema")
    if schema is None:
        raise ValueError("Data source view has no Schema")
    _tables(schema, model)
    _primary_keys(schema, model)
    _relationships(schema, model)


def _tables(schema: ET.Element, model: MdDatabase) -> None:
    dataset = schema.find(f"{XS}element")
    if dataset is None:
        raise ValueError("Data source view schema has no dataset element")
    tables = dataset.findall(f"{XS}complexType/{XS}choice/{XS}element")
    tables += dataset.findall(f"{XS}complexType/{XS}sequence/{XS}element")
    for node in tables:
        query = node.get(MSPROP + "QueryDefinition")
        table = DsvTable(
            id=required_attr(node, "name", "Data source view table"),
            db_schema=node.get(MSPROP + "DbSchemaName"),
            db_table=node.get(MSPROP + "DbTableName"),
            query=query,
        )
        _columns(node, table)
        model.dsv_tables[table.id] = table


def _columns(node: ET.Element, table: DsvTable) -> None:
    for column in node.findall(f"{XS}complexType/{XS}sequence/{XS}element"):
        xs_type = column.get("type")
        if xs_type is None:
            restriction = column.find(f"{XS}simpleType/{XS}restriction")
            xs_type = (
                required_attr(restriction, "base", "Column restriction") if restriction is not None else "xs:string"
            )
        column_id = required_attr(column, "name", "Data source view column")
        table.columns[column_id] = DsvColumn(
            id=column_id,
            db_name=column.get(MSPROP + "DbColumnName") or column_id,
            xs_type=xs_type.split(":")[-1],
            expression=column.get(MSPROP + "ComputedColumnExpression"),
            description=column.get(MSPROP + "Description") or None,
        )


def _primary_keys(schema: ET.Element, model: MdDatabase) -> None:
    for unique in schema.iter(f"{XS}unique"):
        if unique.get(MSDATA + "PrimaryKey") != "true":
            continue
        selector = unique.find(f"{XS}selector")
        table_id = (
            required_attr(selector, "xpath", "Primary key selector").split("/")[-1] if selector is not None else None
        )
        if table_id in model.dsv_tables:
            model.dsv_tables[table_id].primary_key = [
                required_attr(field, "xpath", "Primary key field") for field in unique.findall(f"{XS}field")
            ]


def _relationships(schema: ET.Element, model: MdDatabase) -> None:
    for relation in schema.iter(MSDATA + "Relationship"):
        model.dsv_relationships.append(
            DsvRelationship(
                name=required_attr(relation, "name", "Relationship"),
                child_table=required_attr(relation, MSDATA + "child", "Relationship"),
                child_columns=required_attr(relation, MSDATA + "childkey", "Relationship").split(),
                parent_table=required_attr(relation, MSDATA + "parent", "Relationship"),
                parent_columns=required_attr(relation, MSDATA + "parentkey", "Relationship").split(),
            )
        )
