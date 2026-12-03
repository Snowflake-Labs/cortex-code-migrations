"""Perspectives, KPIs, roles, and other cube features that are reported, not converted."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from ..model.cube import Feature, MdDatabase, Role
from .mdx import unrecognised_statements
from .xml import E, _text, required_text


def scan_features(db: ET.Element) -> list[Feature]:
    found: set[Feature] = set()
    for cube in db.findall(f"{E}Cubes/{E}Cube"):
        found.update(_cube_features(cube))
    for dim in db.findall(f"{E}Dimensions/{E}Dimension"):
        found.update(_dimension_features(dim))
    return sorted(found)


def read_roles(db: ET.Element, model: MdDatabase) -> None:
    for node in db.findall(f"{E}Roles/{E}Role"):
        role = Role(id=required_text(node, "ID", "Role"), name=required_text(node, "Name", "Role"))
        role.members = [
            required_text(member, "Name", "Role member") for member in node.findall(f"{E}Members/{E}Member")
        ]
        model.roles[role.id] = role
    _permissions(db, model)


def _cube_features(cube: ET.Element) -> set[Feature]:
    owner = required_text(cube, "Name", "Cube")
    found = _catalog_features(cube, owner)
    script = "\n".join(
        _text(cmd, "Text", "") for cmd in cube.findall(f".//{E}MdxScripts/{E}MdxScript/{E}Commands/{E}Command")
    )
    for match in re.finditer(r"CREATE\s+(?:DYNAMIC\s+)?SET\s+(?:CURRENTCUBE\s*\.\s*)?\[([^\]]+)\]", script, re.I):
        found.add(Feature("named_set", owner, match.group(1)))
    for statement in unrecognised_statements(script):
        found.add(Feature("mdx_statement", owner, statement))
    if re.search(r"\bSCOPE\s*\(", script, re.I):
        found.add(Feature("scope_assignment", owner, "MDX SCOPE"))
    if cube.find(f".//{E}Writeback") is not None:
        found.add(Feature("writeback", owner))
    return found


def _catalog_features(cube: ET.Element, owner: str) -> set[Feature]:
    found: set[Feature] = set()
    for section, item, kind in (
        ("Perspectives", "Perspective", "perspective"),
        ("Kpis", "Kpi", "kpi"),
        ("Actions", "Action", "action"),
    ):
        for node in cube.findall(f"{E}{section}/{E}{item}"):
            detail = ""
            if kind == "kpi":
                detail = "; ".join(
                    f"{tag}: {_text(node, tag)}" for tag in ("Value", "Goal", "Status", "Trend") if _text(node, tag)
                )
            found.add(Feature(kind, owner, _text(node, "Name") or "", detail))
    return found


def _dimension_features(dim: ET.Element) -> set[Feature]:
    owner = required_text(dim, "Name", "Dimension")
    found: set[Feature] = set()
    for attr in dim.findall(f"{E}Attributes/{E}Attribute"):
        name = _text(attr, "Name") or ""
        if _text(attr, "Usage") == "Parent":
            found.add(Feature("parent_child", owner, name))
        default = attr.find(f"{E}DefaultMember")
        default_text = (default.text or "").strip() if default is not None else ""
        if default_text:
            found.add(Feature("default_member", owner, name, default_text))
    if dim.find(f".//{E}Translations/{E}Translation") is not None:
        found.add(Feature("translation", owner))
    return found


def _restriction_evidence(permission: ET.Element) -> list[str]:
    restrictions = []
    for node in permission.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        text = (node.text or "").strip()
        if tag in ("AllowedSet", "DeniedSet", "DefaultMember", "VisualTotals", "Read", "ReadContingent") and text:
            restrictions.append(f"{tag}={text}")
    return restrictions


def _permissions(db: ET.Element, model: MdDatabase) -> None:
    def describe(perm: ET.Element, scope: str) -> None:
        role = model.roles.get(_text(perm, "RoleID", ""))
        if role is None:
            return
        rights = [
            tag
            for tag in ("Read", "ReadDefinition", "ReadSourceData", "Process", "Administer")
            if _text(perm, tag, "").lower() in ("allowed", "true")
        ]
        restrictions = _restriction_evidence(perm)
        role.permissions.append(
            f"{scope}: {', '.join(rights) or 'none'}" + ("; " + "; ".join(restrictions) if restrictions else "")
        )

    for perm in db.findall(f"{E}DatabasePermissions/{E}DatabasePermission"):
        describe(perm, "Database")
    for cube in db.findall(f"{E}Cubes/{E}Cube"):
        for perm in cube.findall(f"{E}CubePermissions/{E}CubePermission"):
            describe(perm, f"Cube {_text(cube, 'Name')}")
    for dim in db.findall(f"{E}Dimensions/{E}Dimension"):
        for permission in dim.findall(f"{E}DimensionPermissions/{E}DimensionPermission"):
            describe(permission, f"Dimension {_text(dim, 'Name')}")
        if dim.find(f".//{E}DimensionPermission/{E}AttributePermissions") is not None:
            model.dimensions[required_text(dim, "ID", "Dimension")].has_security = True
