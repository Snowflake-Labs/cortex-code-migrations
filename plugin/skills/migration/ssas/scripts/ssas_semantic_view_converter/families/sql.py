"""SQL-building helpers shared by the generated period-domain and YTD contribution objects."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from ..model.naming import QuotedIdent, is_bridge_table
from ..model.sql_shapes import create_view

# A quoted literal matches first so a format string such as 'HH24:MI:SS.FF3' is never read as a reference.
_REF = re.compile(r"'(?:[^']|'')*'|\b([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\b")
_AGGREGATE = re.compile(r"^\s*(SUM|COUNT|MIN|MAX|AVG)\s*\(", re.IGNORECASE)


class Unsupported(ValueError):
    """A plan shape this emitter does not cover; it is recorded as skipped or rejected."""


def sum_base(expr: str) -> str | None:
    """The argument of ``expr`` when it is exactly one ``SUM(...)`` call, else None."""
    text = expr.strip()
    if not re.match(r"SUM\(", text, re.IGNORECASE) or not text.endswith(")"):
        return None
    depth, quote = 0, ""
    for position in range(3, len(text)):
        char = text[position]
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return text[4:position] if position == len(text) - 1 else None
    return None


def _owner(models, ref: str):
    table_name = ref.split(".", 1)[0]
    model = next((m for m in models if m.table(table_name) is not None), None)
    if model is None:
        raise Unsupported("source metric has no assembled model")
    return model


def _table(model, name: str):
    table = model.table(name)
    if table is None:
        raise Unsupported(f"unknown table {name}")
    return table


def _column_expr(model, table_name: str, dim_name: str) -> str:
    dim = next((d for d in _table(model, table_name).dimensions if d.name.upper() == dim_name.upper()), None)
    if dim is None:
        raise Unsupported(f"{table_name}.{dim_name} is not a dimension")
    return dim.expr


def _rewrite(expr: str, aliases: dict[str, str]) -> str:
    """Replace TABLE.COLUMN with ALIAS.COLUMN; any table outside the aliases is unsupported."""
    if re.search(r"\bOVER\b", expr, re.IGNORECASE):
        raise Unsupported("window expression")

    def sub(match):
        table, column = match.group(1), match.group(2)
        if table is None:
            return match.group(0)
        if table not in aliases:
            raise Unsupported(f"reference to {table}")
        return f"{aliases[table]}.{column}"

    return _REF.sub(sub, expr)


def _metric(model, ref: str):
    table_name, metric_name = ref.split(".", 1)
    table = _table(model, table_name)
    metric = next((m for m in table.metrics if m.name.upper() == metric_name.upper()), None)
    if metric is None:
        raise Unsupported(f"unknown metric {ref}")
    if not _AGGREGATE.match(metric.expr):
        raise Unsupported(f"{ref} is not a plain aggregate")
    names = {m.name.upper() for m in table.metrics}
    if any(m.group(2) and m.group(2).upper() in names for m in _REF.finditer(metric.expr)):
        raise Unsupported(f"{ref} builds on another metric")
    return table, metric


def _join_path(model, source: str, target: str):
    """Shortest chain of many-to-one relationships from source to target; bridges fan out, so they are excluded."""
    parents: dict[str, Any] = {source: None}
    queue = [source]
    while queue and target not in parents:
        node = queue.pop(0)
        for rel in model.relationships:
            if rel.left_table != node or rel.right_table in parents or is_bridge_table(rel.right_table):
                continue
            parents[rel.right_table] = rel
            queue.append(rel.right_table)
    if target not in parents:
        raise Unsupported(f"no relationship path {source} -> {target}")
    hops, node = [], target
    while parents[node] is not None:
        hops.append(parents[node])
        node = parents[node].left_table
    return list(reversed(hops))


def _view(name: QuotedIdent, query: str) -> str:
    return create_view(name, query) + "\n"


def _key_part(expr: str) -> str:
    """Type-agnostic, prefix-free text for one key value: '~' escapes itself and '|', '~N' is NULL."""
    return f"COALESCE(REPLACE(REPLACE(CAST({expr} AS VARCHAR), '~', '~~'), '|', '~|'), '~N')"


def row_key(prefix: str, exprs: list[str]) -> str:
    return " || '|' || ".join([f"'{prefix}'", *(_key_part(expr) for expr in exprs)])


def _unknown_enabled(plan: dict) -> bool:
    """Source NullProcessing=UnknownMember on a dimension whose Unknown member exists routes NULL keys to Unknown."""
    return plan.get("key_null_processing") == "UnknownMember" and plan.get("unknown_member") in ("Visible", "Hidden")


def _role_key_null(path, alias: str = "f") -> str:
    """Any NULL fact-side key on the role edge (SSAS NullProcessing input)."""
    prefix = f"{alias}." if alias else ""
    return " OR ".join(f"{prefix}{left} IS NULL" for left, _ in path[0].columns)


def _fact_joins(model, fact, path) -> tuple[dict[str, str], list[str]]:
    aliases, joins = {fact.name: "f"}, []
    for rel in path:
        alias = f"s{len(aliases)}"
        aliases[rel.right_table] = alias
        on = " AND ".join(f"{aliases[rel.left_table]}.{left} = {alias}.{right}" for left, right in rel.columns)
        joins.append(f"LEFT JOIN {_table(model, rel.right_table).fqn} {alias} ON {on}")
    return aliases, joins


def _helper_view(model, state, name: str) -> QuotedIdent:
    return QuotedIdent(f"{model.database}.{model.schema}.{state.o.view_prefix}{name}")


def growth_case(current: str, prior: str) -> str:
    """MDX empty-as-zero arithmetic: one empty operand counts as 0, both empty stays empty."""
    return f"CASE WHEN {current} IS NULL AND {prior} IS NULL THEN NULL ELSE COALESCE({current}, 0) - COALESCE({prior}, 0) END"


@dataclass(frozen=True)
class SkippedPlan:
    """A plan the family builder refused, with the reason a person reads in the gap report."""

    kind: str
    plan: str
    ssas_name: str
    reason: str


@dataclass
class FamilyArtifacts:
    """Generated dependencies and family models; local generation is not backend parity."""

    sql: str = ""
    models: list = field(default_factory=list)
    objects: list[dict] = field(default_factory=list)
    skipped: list[SkippedPlan] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)


Artifacts = TypeVar("Artifacts", bound=FamilyArtifacts)


def build_families(
    result: Artifacts, plans: list[dict], models, state, kind: str, emit: Callable[..., list[str]]
) -> Artifacts:
    """Emit one family per plan; an unprovable plan is recorded as skipped, never approximated."""
    sections = []
    for plan in plans:
        try:
            model = _owner(models, plan["source_metric"])
            sections.extend(emit(model, state, plan, result))
        except Unsupported as reason:
            result.skipped.append(SkippedPlan(kind, plan["name"], plan["ssas_name"], str(reason)))
    result.sql = "\n".join(sections)
    names = [model.fqn for model in result.models]
    if len(names) != len(set(names)):
        raise ValueError(f"{kind.replace('_', ' ')} family names collide")
    return result
