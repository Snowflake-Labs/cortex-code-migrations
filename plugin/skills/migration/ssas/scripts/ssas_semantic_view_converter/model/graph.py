"""JoinEdge-graph checks for one semantic view, which Snowflake would otherwise reject at create or query time."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .contracts import Issue


@dataclass
class JoinEdge:
    name: str
    child: str
    child_columns: list[str]
    parent: str
    parent_columns: list[str]


def reach(seeds: Iterable[str], neighbors: Callable[[str], Iterable[str]]) -> set[str]:
    """The seeds and every node reachable from them through `neighbors`."""
    seen, stack = set(seeds), list(seeds)
    while stack:
        for nxt in neighbors(stack.pop()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def check_view(view: str, relationships: list[JoinEdge]) -> list[Issue]:
    """A cycle is an error; two join paths between the same tables is a warning, since a query using both fails."""
    issues = _cycles(view, relationships)
    return issues or _multipath(view, relationships)


def _cycles(view: str, relationships: list[JoinEdge]) -> list[Issue]:
    issues: list[Issue] = []
    edges: dict[str, list[str]] = {}
    for r in relationships:
        edges.setdefault(r.child, []).append(r.parent)
    state: dict[str, int] = {}
    for node in list(edges):
        if node not in state:
            _visit(node, [], edges, state, view, issues)
    return issues


def _visit(
    node: str, trail: list[str], edges: dict[str, list[str]], state: dict[str, int], view: str, issues: list[Issue]
) -> None:
    state[node] = 1
    for nxt in edges.get(node, []):
        if state.get(nxt) == 1:
            issues.append(
                Issue("error", "relationship_graph", view, "Circular relationship: " + " -> ".join(trail + [node, nxt]))
            )
        elif nxt not in state:
            _visit(nxt, trail + [node], edges, state, view, issues)
    state[node] = 2


def _root(parent: dict[str, str], node: str) -> str:
    parent.setdefault(node, node)
    while parent[node] != node:
        parent[node] = parent[parent[node]]
        node = parent[node]
    return node


def _multipath(view: str, relationships: list[JoinEdge]) -> list[Issue]:
    issues: list[Issue] = []
    parent: dict[str, str] = {}
    for r in relationships:
        a, b = _root(parent, r.child), _root(parent, r.parent)
        if a == b:
            issues.append(
                Issue(
                    "warning",
                    "relationship_graph",
                    view,
                    f"JoinEdge {r.name} closes a loop: {r.child} and {r.parent} are already joined "
                    "another way. A query that needs both paths fails with a multi-path error.",
                )
            )
        else:
            parent[a] = b
    return issues
