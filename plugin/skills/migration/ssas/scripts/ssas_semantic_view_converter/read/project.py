"""Inventory of an SSAS Multidimensional Visual Studio project.

The project manifest (.dwproj) is authoritative: files in the folder that it does not list
are never read, so a stale copy of a .cube or .dim cannot leak into the conversion.
"""

from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

_SECTIONS = {
    "Cubes": "cube",
    "Dimensions": "dimension",
    "DataSources": "data_source",
    "DataSourceViews": "data_source_view",
    "Roles": "role",
}


@dataclass(frozen=True)
class ManifestAsset:
    kind: str
    name: str
    path: Path
    dependency_of: str | None = None


@dataclass
class SSASManifest:
    project_path: Path
    assets: list[ManifestAsset]

    @property
    def by_kind(self) -> dict[str, list[ManifestAsset]]:
        result: dict[str, list[ManifestAsset]] = {}
        for asset in self.assets:
            result.setdefault(asset.kind, []).append(asset)
        return result

    @classmethod
    def from_dwproj(cls, project_path: str | Path) -> SSASManifest:
        project = _project_file(project_path)
        return cls(project, _assets(ET.parse(project).getroot(), project.parent))


def _project_file(project_path: str | Path) -> Path:
    project = Path(project_path).expanduser().resolve()
    if project.is_dir():
        candidates = sorted(project.glob("*.dwproj"))
        if len(candidates) != 1:
            raise ValueError(f"Expected one .dwproj under {project}, found {len(candidates)}")
        project = candidates[0]
    if project.suffix.lower() != ".dwproj":
        raise ValueError(f"Expected an SSAS .dwproj file, got {project}")
    return project


def _assets(root: ET.Element, project_dir: Path) -> list[ManifestAsset]:
    assets: list[ManifestAsset] = []
    db_item = root.find("./{*}Database")
    db_path = db_item.findtext("./{*}FullPath") if db_item is not None else None
    if db_item is not None and db_path:
        assets.append(ManifestAsset("database", db_item.findtext("./{*}Name") or "", _contained(project_dir, db_path)))
    for section, kind in _SECTIONS.items():
        for item in root.findall("./{*}" + section + "/{*}ProjectItem"):
            assets.extend(_item(item, kind, project_dir))
    assets = list(dict.fromkeys(assets))
    missing = [str(a.path) for a in assets if not a.path.is_file()]
    if missing:
        raise FileNotFoundError("Manifest assets missing: " + ", ".join(missing))
    return assets


def _item(item: ET.Element, kind: str, project_dir: Path) -> list[ManifestAsset]:
    name = item.findtext("./{*}Name") or item.findtext("./{*}FullPath")
    full_path = item.findtext("./{*}FullPath") or name
    if not name or not full_path:
        return []
    assets = [ManifestAsset(kind, name, _contained(project_dir, full_path))]
    for dep in item.findall("./{*}Dependencies/{*}ProjectItem"):
        dep_name = dep.findtext("./{*}Name") or dep.findtext("./{*}FullPath")
        dep_path = dep.findtext("./{*}FullPath") or dep_name
        if dep_name and dep_path:
            assets.append(ManifestAsset("dependency", dep_name, _contained(project_dir, dep_path), name))
    return assets


def _contained(project_dir: Path, raw: str) -> Path:
    """The project item at ``raw``; it must resolve, symlinks included, inside the project folder."""
    path = project_dir / raw
    if (
        Path(raw).is_absolute()
        or PureWindowsPath(raw).anchor
        or not path.resolve().is_relative_to(project_dir.resolve())
    ):
        raise ValueError(f"Project item {raw!r} is outside the project folder {project_dir}")
    return path


NS = "http://schemas.microsoft.com/analysisservices/2003/engine"
_SECTION_FOR_KIND = {kind: section for section, kind in _SECTIONS.items()}


def _q(tag: str) -> str:
    return f"{{{NS}}}{tag}"


def _section(db: ET.Element, tag: str) -> ET.Element:
    sec = db.find(_q(tag))
    if sec is None:
        sec = ET.SubElement(db, _q(tag))
    return sec


def _merge_partitions(cube: ET.Element, parts: ET.Element) -> None:
    by_id = {measure_group.findtext(_q("ID")): measure_group for measure_group in cube.iter(_q("MeasureGroup"))}
    for pmg in parts.iter(_q("MeasureGroup")):
        target = by_id.get(pmg.findtext(_q("ID")))
        src = pmg.find(_q("Partitions"))
        if target is None or src is None:
            continue
        old = target.find(_q("Partitions"))
        if old is not None:
            target.remove(old)
        target.append(copy.deepcopy(src))


def _load(path: Path) -> ET.Element:
    return ET.parse(path).getroot()


def stitch_xml(manifest: SSASManifest) -> str:
    """Return the stitched XMLA text: the .database file with every listed project item inside it."""
    kinds = manifest.by_kind
    db_assets = kinds.get("database", [])
    if not db_assets:
        raise ValueError("Manifest has no Database entry")
    db = _load(db_assets[0].path)
    for tag in _SECTION_FOR_KIND.values():
        sec = _section(db, tag)
        for child in list(sec):
            sec.remove(child)
    cubes: dict[str, ET.Element] = {}
    for kind, tag in _SECTION_FOR_KIND.items():
        for asset in kinds.get(kind, []):
            elem = _load(asset.path)
            _section(db, tag).append(elem)
            if kind == "cube":
                cubes[asset.name] = elem
    for dep in kinds.get("dependency", []):
        if dep.path.suffix.lower() == ".partitions" and dep.dependency_of in cubes:
            _merge_partitions(cubes[dep.dependency_of], _load(dep.path))

    envelope = ET.Element(_q("Envelope"))
    ET.SubElement(envelope, _q("ObjectDefinition")).append(db)
    ET.register_namespace("", NS)
    return ET.tostring(envelope, encoding="unicode")
