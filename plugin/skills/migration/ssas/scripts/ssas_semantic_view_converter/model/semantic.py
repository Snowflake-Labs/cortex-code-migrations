"""A Snowflake semantic view as data, shaped like the semantic-view YAML specification.

`to_dict` gives the YAML document; the DDL is rendered from the same model.
Field names follow https://docs.snowflake.com/en/user-guide/views-semantic/semantic-view-yaml-spec.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _drop_empty(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v not in (None, "", [], {}, False)}


@dataclass
class Dimension:
    name: str
    expr: str
    description: str = ""
    synonyms: list[str] = field(default_factory=list)
    data_type: str | None = None
    time: bool = False

    def to_dict(self) -> dict[str, Any]:
        return _drop_empty(
            {
                "name": self.name,
                "synonyms": self.synonyms,
                "description": self.description,
                "expr": self.expr,
                "data_type": self.data_type,
            }
        )


@dataclass
class Fact:
    name: str
    expr: str
    description: str = ""
    synonyms: list[str] = field(default_factory=list)
    private: bool = False
    data_type: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return _drop_empty(
            {
                "name": self.name,
                "synonyms": self.synonyms,
                "description": self.description,
                "access_modifier": "private_access" if self.private else None,
                "expr": self.expr,
                "data_type": self.data_type,
            }
        )


@dataclass
class NonAdditive:
    table: str
    dimension: str
    sort_direction: str = "ascending"
    null_order: str | None = None  # "first" | "last"; None keeps Snowflake's default for the direction

    def to_dict(self) -> dict[str, Any]:
        return _drop_empty(
            {
                "table": self.table,
                "dimension": self.dimension,
                "sort_direction": self.sort_direction,
                "null_order": self.null_order,
            }
        )


@dataclass
class Metric:
    name: str
    expr: str
    description: str = ""
    synonyms: list[str] = field(default_factory=list)
    private: bool = False
    non_additive: list[NonAdditive] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return _drop_empty(
            {
                "name": self.name,
                "synonyms": self.synonyms,
                "description": self.description,
                "access_modifier": "private_access" if self.private else None,
                "expr": self.expr,
                "non_additive_dimensions": [n.to_dict() for n in self.non_additive],
            }
        )


@dataclass
class Table:
    name: str
    database: str
    schema: str
    table: str
    description: str = ""
    primary_key: list[str] = field(default_factory=list)
    synonyms: list[str] = field(default_factory=list)
    dimensions: list[Dimension] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)
    metrics: list[Metric] = field(default_factory=list)

    @property
    def fqn(self) -> str:
        return f"{self.database}.{self.schema}.{self.table}"

    def to_dict(self) -> dict[str, Any]:
        return _drop_empty(
            {
                "name": self.name,
                "synonyms": self.synonyms,
                "description": self.description,
                "base_table": {"database": self.database, "schema": self.schema, "table": self.table},
                "primary_key": {"columns": self.primary_key} if self.primary_key else None,
                "dimensions": [d.to_dict() for d in self.dimensions if not d.time],
                "time_dimensions": [d.to_dict() for d in self.dimensions if d.time],
                "facts": [f.to_dict() for f in self.facts],
                "metrics": [m.to_dict() for m in self.metrics],
            }
        )


@dataclass
class SemanticRelationship:
    name: str
    left_table: str
    right_table: str
    columns: list[tuple[str, str]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "left_table": self.left_table,
            "right_table": self.right_table,
            "relationship_columns": [{"left_column": lc, "right_column": rc} for lc, rc in self.columns],
        }


@dataclass
class SemanticModel:
    name: str
    database: str
    schema: str
    description: str = ""
    tables: list[Table] = field(default_factory=list)
    relationships: list[SemanticRelationship] = field(default_factory=list)
    metrics: list[Metric] = field(default_factory=list)
    sql_generation: str = ""
    question_categorization: str = ""

    @property
    def fqn(self) -> str:
        return f"{self.database}.{self.schema}.{self.name}"

    def table(self, name: str) -> Table | None:
        return next((t for t in self.tables if t.name.upper() == name.upper()), None)

    def to_dict(self) -> dict[str, Any]:
        instructions = _drop_empty(
            {"sql_generation": self.sql_generation, "question_categorization": self.question_categorization}
        )
        return _drop_empty(
            {
                "name": self.name,
                "description": self.description,
                "tables": [t.to_dict() for t in self.tables],
                "relationships": [r.to_dict() for r in self.relationships],
                "metrics": [m.to_dict() for m in self.metrics],
                "module_custom_instructions": instructions,
            }
        )
