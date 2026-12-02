"""Options and issues shared by the compiler stages."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .naming import PLAIN


@dataclass
class Options:
    source_database: str | None
    source_schema: str | None
    target_database: str
    target_schema: str
    semantic_view_name: str | None = None
    view_prefix: str = "V_"
    quoted_identifiers: bool = False
    flatten_attributes: list[str] | None = None  # None: every visible attribute of each bridged dimension
    period_key_steps: dict[str, int] = field(default_factory=dict)
    hierarchy_levels: int = 8
    include_hidden_attributes: bool = True
    cube: str | None = None
    target_mapping: TargetMapping | None = None
    target_objects: list[str] = field(default_factory=list)
    target_columns: dict[str, list[str]] = field(default_factory=dict)
    calculated_hierarchies: dict[str, dict[str, str]] = field(default_factory=dict)

    def __post_init__(self):
        for valid, message in _OPTION_RULES:
            if not valid(self):
                raise ValueError(message)
        mapping = self.target_mapping
        if mapping is not None:
            # The mapping locates the migrated tables, which the views read from.
            self.source_database = self.source_database or mapping.database
            self.source_schema = self.source_schema or mapping.schema
            self.target_objects = sorted(mapping.target_objects)
            self.target_columns = {key: sorted(values) for key, values in mapping.target_columns.items()}
        if not self.source_database:
            raise ValueError("--source-database is required unless the mapping file sets target_database")
        for option, value in self._locations():
            if not PLAIN.fullmatch(value):
                raise ValueError(
                    f"{option} must be a plain identifier (letters, digits, _ and $, not starting with a digit)"
                )

    def _locations(self) -> list[tuple[str, str]]:
        """The names spliced into every generated statement, checked once the mapping has filled in defaults."""
        names = [
            ("--source-database", self.source_database),
            ("--source-schema", self.source_schema),
            ("--target-database", self.target_database),
            ("--target-schema", self.target_schema),
        ]
        located = [(option, value) for option, value in names if value is not None]
        return located + ([("--view-prefix", self.view_prefix)] if self.view_prefix else [])


def _named(name) -> bool:
    return isinstance(name, str) and bool(name.strip())


# The semantic view base name is also a file name under the output directory.
_SEMANTIC_VIEW_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _valid_binding(member, binding) -> bool:
    return (
        _named(member)
        and isinstance(binding, dict)
        and set(binding) == {"cubeDimension", "hierarchy"}
        and all(_named(value) for value in binding.values())
    )


# Checked in order; the first failing rule's message is raised.
_OPTION_RULES: list[tuple[Callable[[Options], bool], str]] = [
    (
        lambda o: o.semantic_view_name is None or bool(_SEMANTIC_VIEW_NAME.fullmatch(o.semantic_view_name)),
        "--name must be a plain identifier (letters, digits and _, not starting with a digit)",
    ),
    (lambda o: isinstance(o.calculated_hierarchies, dict), "calculated_hierarchies must be a dictionary"),
    (
        lambda o: all(_valid_binding(member, binding) for member, binding in o.calculated_hierarchies.items()),
        "calculated_hierarchies must map exact member names to cubeDimension/hierarchy bindings",
    ),
]


@dataclass
class Issue:
    severity: str  # error: not converted | warning: converted, review | info
    category: str
    object: str
    message: str


@dataclass
class TargetMapping:
    """Normalized source-to-target mapping and inventory information."""

    database: str | None = None
    schema: str | None = None
    tables: dict[str, str] = field(default_factory=dict)
    target_objects: set[str] = field(default_factory=set)
    target_columns: dict[str, set[str]] = field(default_factory=dict)
    # TABLE.COLUMN (DSV DbTableName and DbColumnName, upper case) -> relational type of the source column.
    source_types: dict[str, str] = field(default_factory=dict)
    uppercase: bool = True

    @classmethod
    def from_config(cls, config: dict | None) -> TargetMapping:
        config = config or {}
        raw_columns = config.get("target_columns") or {}
        columns = {}
        for key, values in raw_columns.items():
            columns[str(key).upper()] = {str(value).strip('"').upper() for value in values}
        source_types = {str(key).upper(): str(value) for key, value in (config.get("source_types") or {}).items()}
        overrides = {str(key).lower(): str(value) for key, value in (config.get("tables") or {}).items()}
        return cls(
            database=config.get("target_database") or config.get("database"),
            schema=config.get("target_schema") or config.get("schema"),
            tables=overrides,
            target_objects={str(value).upper() for value in (config.get("target_objects") or [])},
            target_columns=columns,
            source_types=source_types,
            uppercase=bool(config.get("uppercase", True)),
        )

    def target_name(self, source_id: str, physical_name: str | None = None) -> str:
        """Return the physical migrated table name for an SSAS/DSV table."""
        candidates = [source_id, physical_name]
        for candidate in candidates:
            if candidate and candidate.lower() in self.tables:
                value = self.tables[candidate.lower()]
                return value.upper() if self.uppercase else value
        fallback = physical_name or source_id
        return fallback.upper() if self.uppercase else fallback


def load_mapping(path: str | Path | None) -> TargetMapping:
    if not path:
        return TargetMapping()
    with open(path, encoding="utf-8") as handle:
        return TargetMapping.from_config(json.load(handle))
