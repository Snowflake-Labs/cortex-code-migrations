"""Namespaces and element helpers shared by the ASSL/XMLA readers."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import overload

from ..model.cube import ColumnRef

E = "{http://schemas.microsoft.com/analysisservices/2003/engine}"
ENGINE_PREFIX = E[:-1]
XS = "{http://www.w3.org/2001/XMLSchema}"
XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
MSDATA = "{urn:schemas-microsoft-com:xml-msdata}"
MSPROP = "{urn:schemas-microsoft-com:xml-msprop}"

MG_DIMENSION_KINDS = {
    "RegularMeasureGroupDimension": "Regular",
    "ReferenceMeasureGroupDimension": "Reference",
    "ManyToManyMeasureGroupDimension": "ManyToMany",
    "DegenerateMeasureGroupDimension": "Fact",
    "DataMiningMeasureGroupDimension": "DataMining",
}


@overload
def _text(node: ET.Element | None, tag: str, default: str) -> str: ...
@overload
def _text(node: ET.Element | None, tag: str, default: None = None) -> str | None: ...
def _text(node: ET.Element | None, tag: str, default: str | None = None) -> str | None:
    if node is None:
        return default
    child = node.find(E + tag)
    if child is None or child.text is None:
        return default
    return child.text.strip()


def required_text(node: ET.Element | None, tag: str, what: str) -> str:
    """Read a child element the ASSL schema makes mandatory; a missing one is a malformed document."""
    value = _text(node, tag)
    if value is None:
        raise ValueError(f"{what} has no {tag}")
    return value


def required_attr(node: ET.Element, name: str, what: str) -> str:
    """Read an XML attribute the document cannot do without."""
    value = node.get(name)
    if value is None:
        raise ValueError(f"{what} has no {name}")
    return value


def _column_ref(source: ET.Element | None) -> ColumnRef | None:
    """Read a ColumnBinding (<Source xsi:type="ColumnBinding"><TableID/><ColumnID/>)."""
    if source is None or source.get(XSI_TYPE) != "ColumnBinding":
        return None
    return ColumnRef(
        required_text(source, "TableID", "ColumnBinding"), required_text(source, "ColumnID", "ColumnBinding")
    )


def retag_engine_namespace(root: ET.Element) -> None:
    """Move a definition written in a newer engine namespace (".../engine/2", ".../engine/300") onto the 2003 one."""
    database = next((e for e in root.iter() if e.tag.startswith(ENGINE_PREFIX) and e.tag.endswith("}Database")), None)
    if database is None:
        return
    namespace = database.tag[: database.tag.index("}") + 1]
    if namespace == E:
        return
    for element in root.iter():
        if element.tag.startswith(namespace):
            element.tag = E + element.tag[len(namespace) :]
