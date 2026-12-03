"""Read an SSAS Multidimensional database from a scripted XMLA file, an .asdatabase file or a project."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from ..model.cube import MdDatabase
from .cube import read_cube, read_dimension
from .dsv import read_dsv
from .features import read_roles, scan_features
from .project import SSASManifest, stitch_xml
from .xml import E, _text, required_text, retag_engine_namespace


def load(path: str | Path) -> MdDatabase:
    """Load from a .xmla file, an .asdatabase file, a .dwproj file or a project directory."""
    path = Path(path)
    root = _root(path)
    retag_engine_namespace(root)
    db = _database(root, path)
    try:
        return _read_database(db)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def _read_database(db: ET.Element) -> MdDatabase:
    model = MdDatabase(name=required_text(db, "Name", "Database"))
    for dsv in db.findall(f"{E}DataSourceViews/{E}DataSourceView"):
        read_dsv(dsv, model)
    for dim in db.findall(f"{E}Dimensions/{E}Dimension"):
        dimension = read_dimension(dim, _text(db, "Collation"))
        model.dimensions[dimension.id] = dimension
    for cube in db.findall(f"{E}Cubes/{E}Cube"):
        parsed_cube = read_cube(cube)
        model.cubes[parsed_cube.id] = parsed_cube
    read_roles(db, model)
    model.features = scan_features(db)
    return model


def _root(path: Path) -> ET.Element:
    try:
        if path.is_dir() or path.suffix.lower() == ".dwproj":
            return ET.fromstring(stitch_xml(SSASManifest.from_dwproj(path)).encode("utf-8"))
        return ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ValueError(f"{path} is not well-formed XML ({exc})") from exc


def _database(root: ET.Element, path: Path) -> ET.Element:
    db = root if root.tag == E + "Database" else root.find(f"{E}ObjectDefinition/{E}Database")
    if db is None:
        db = root.find(f"{E}Envelope/{E}ObjectDefinition/{E}Database")
    if db is None:
        raise ValueError(f"{path} does not contain an SSAS <Database> definition")
    if db.find(f"{E}Cubes/{E}Cube") is None and db.find(f"{E}Dimensions/{E}Dimension") is None:
        raise ValueError(f"{path} has no Multidimensional cubes or dimensions (Tabular models use .bim/.tmdl)")
    return db
