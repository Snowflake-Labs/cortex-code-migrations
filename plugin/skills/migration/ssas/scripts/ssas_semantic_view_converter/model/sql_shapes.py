"""The view shapes the generated SQL is built from, so every emitter lays them out the same way."""

from __future__ import annotations

_INDENT = "    "


def create_view(fqn: str, body: str) -> str:
    """CREATE OR REPLACE VIEW over one query, without a trailing newline."""
    return f"CREATE OR REPLACE VIEW {fqn} AS\n{body};"


def select_columns(items: list[str], source: str, *, distinct: bool = False, where: list[str] | None = None) -> str:
    """SELECT one item per line FROM source, optionally DISTINCT and filtered by ANDed conditions."""
    head = "SELECT DISTINCT\n" if distinct else "SELECT\n"
    body = head + ",\n".join(_INDENT + item for item in items) + f"\nFROM {source}"
    return body + "\nWHERE " + " AND ".join(where) if where else body


def replace_columns(items: list[str], body: str) -> str:
    """Wrap body so the listed ``expr AS column`` items replace those columns and every other column passes through."""
    replaced = ",\n".join(_INDENT + item for item in items)
    return f"SELECT s.* REPLACE (\n{replaced}\n)\nFROM (\n{body}\n) s"


def with_row_id(row_id: str, order: list[str], body: str) -> str:
    """Wrap body with a generated ROW_NUMBER() key in front of its columns."""
    return f"SELECT ROW_NUMBER() OVER (ORDER BY {', '.join(order)}) AS {row_id}, s.*\nFROM (\n{body}\n) s"


def layered(source: str, columns: list[tuple[str, str]]) -> str:
    """Add ``(name, expr)`` columns one CTE at a time, so each expression can read the ones before it."""
    layers, previous = [], source
    for index, (name, expr) in enumerate(columns):
        layers.append(f"l{index} AS (SELECT s.*, {expr} AS {name} FROM {previous} s)")
        previous = f"l{index}"
    return "WITH " + ",\n     ".join(layers) + f"\nSELECT * FROM {previous}"
