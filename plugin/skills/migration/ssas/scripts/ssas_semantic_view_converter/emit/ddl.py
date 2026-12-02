"""Render a semantic model as CREATE SEMANTIC VIEW DDL, and the YAML verification call.

Clause order is fixed by Snowflake: TABLES, RELATIONSHIPS, FACTS, DIMENSIONS, METRICS, COMMENT,
AI_SQL_GENERATION, AI_QUESTION_CATEGORIZATION.
"""

from __future__ import annotations

from ..model.semantic import Dimension, Fact, Metric, SemanticModel, Table
from ..tsql.tokens import snowflake_string

_SORT = {"ascending": "ASC", "descending": "DESC"}


def _synonyms(values: list[str]) -> str:
    return f"\n      WITH SYNONYMS = ({', '.join(snowflake_string(v) for v in values)})" if values else ""


def _comment(text: str) -> str:
    return f"\n      COMMENT = {snowflake_string(text)}" if text else ""


def _table(t: Table) -> str:
    pk = f" PRIMARY KEY ({', '.join(t.primary_key)})" if t.primary_key else ""
    return f"    {t.name} AS {t.fqn}{pk}{_synonyms(t.synonyms)}{_comment(t.description)}"


def _fact(table: str, f: Fact) -> str:
    access = "PRIVATE " if f.private else ""
    return f"    {access}{table}.{f.name} AS {f.expr}{_synonyms(f.synonyms)}{_comment(f.description)}"


def _dimension(table: str, d: Dimension) -> str:
    return f"    {table}.{d.name} AS {d.expr}{_synonyms(d.synonyms)}{_comment(d.description)}"


def _metric(table: str | None, m: Metric) -> str:
    access = "PRIVATE " if m.private else ""
    head = f"{table}.{m.name}" if table else m.name
    non_additive = ""
    if m.non_additive:
        dims = ", ".join(
            f"{n.table}.{n.dimension} {_SORT.get(n.sort_direction, 'ASC')}"
            + (f" NULLS {n.null_order.upper()}" if n.null_order else "")
            for n in m.non_additive
        )
        non_additive = f" NON ADDITIVE BY ({dims})"
    return f"    {access}{head}{non_additive} AS {m.expr}{_synonyms(m.synonyms)}{_comment(m.description)}"


def _block(keyword: str, items: list[str]) -> list[str]:
    return [f"  {keyword} (", ",\n".join(items), "  )"] if items else []


def _annotations(model: SemanticModel) -> list[str]:
    lines = []
    if model.description:
        lines.append(f"  COMMENT = {snowflake_string(model.description)}")
    if model.sql_generation:
        lines.append(f"  AI_SQL_GENERATION {snowflake_string(model.sql_generation)}")
    if model.question_categorization:
        lines.append(f"  AI_QUESTION_CATEGORIZATION {snowflake_string(model.question_categorization)}")
    return lines


def render_ddl(model: SemanticModel) -> str:
    lines = [f"CREATE OR REPLACE SEMANTIC VIEW {model.fqn}"]
    lines += _block("TABLES", [_table(t) for t in model.tables])
    lines += _block(
        "RELATIONSHIPS",
        [
            f"    {r.name} AS {r.left_table} ({', '.join(lc for lc, _ in r.columns)}) REFERENCES {r.right_table}"
            for r in model.relationships
        ],
    )
    lines += _block("FACTS", [_fact(t.name, f) for t in model.tables for f in t.facts])
    # Time dimensions last within each table: the YAML keeps them in a separate list, so this is the order a
    # reloaded model has, and re-rendering an unedited YAML gives the same DDL.
    lines += _block(
        "DIMENSIONS", [_dimension(t.name, d) for t in model.tables for d in sorted(t.dimensions, key=lambda d: d.time)]
    )
    lines += _block(
        "METRICS",
        [_metric(t.name, m) for t in model.tables for m in t.metrics] + [_metric(None, m) for m in model.metrics],
    )
    lines += _annotations(model)
    return "\n".join(lines) + ";"
