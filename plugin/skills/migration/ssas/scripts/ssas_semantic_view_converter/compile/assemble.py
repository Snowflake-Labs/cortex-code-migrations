"""Turn the compiled state into one SemanticModel per semantic view.

Without many-to-many bridges the cube becomes one view. Bridges join facts to each other through
shared dimensions, which gives Snowflake several join paths, so then each fact gets its own view
with its own bridges.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..model import semantic as sm
from ..model.graph import check_view, reach
from ..model.naming import sql_name
from ..model.state import CompileState, JoinEdge, table_refs
from ..model.vocabulary import GapKind


@dataclass
class AssembledView:
    model: sm.SemanticModel
    tables: set[str]
    fact: str | None = None


class Assembler:
    def __init__(self, state: CompileState):
        self.s = state

    def base_name(self) -> str:
        return self.s.o.semantic_view_name or f"SV_{sql_name(self.s.cube.name)}"

    def views(self) -> list[AssembledView]:
        if not self.s.fact_bridges:
            views = [self._view(self.base_name(), set(self.s.tables), None)]
        else:
            facts = [a for a, t in self.s.tables.items() if t.kind in ("fact", "flattened")]
            views = [self._view(f"{self.base_name()}_{fact}", self._focus(fact), fact) for fact in facts]
        self._report_dropped(views)
        return views

    def _focus(self, fact: str) -> set[str]:
        """Tables of one fact's view: reachable from the fact or its bridges, never through a cube
        dimension its measure group does not use. SSAS ignores an unrelated dimension (the value
        repeats the total); a snowflaked path such as Account -> Open Date would slice it instead."""
        unrelated = self._unrelated_tables(fact)
        return reach(
            [fact, *self.s.fact_bridges.get(fact, ())],
            lambda node: [r.parent for r in self.s.relationships if r.child == node and r.parent not in unrelated],
        )

    def _unrelated_tables(self, fact: str) -> set[str]:
        source = next((f["fact"] for f in self.s.flattened if f["table"] == fact), fact)
        group = next((g for g in self.s.cube.measure_groups.values() if self.s.fact_alias.get(g.id) == source), None)
        if group is None:
            return set()
        related = {d.cube_dimension_id for d in group.dimensions}
        owners: dict[str, set[str]] = {}
        for cache in (self.s.dim_tables, self.s.outriggers):
            for (cube_dim_id, _), alias in cache.items():
                if alias:
                    owners.setdefault(alias, set()).add(cube_dim_id)
        return {alias for alias, dims in owners.items() if not dims & related}

    def _relationships(self, name: str, keep: set[str], fact: str | None) -> list[JoinEdge]:
        rels = [r for r in self.s.relationships if r.child in keep and r.parent in keep]
        bridges = self.s.fact_bridges.get(fact, set()) if fact else set()
        delivered = {r.parent for r in rels if r.child in bridges}
        kept = []
        for r in rels:
            if r.parent in delivered and r.child not in bridges and self.s.tables[r.child].kind != "fact":
                self.s.issue(
                    "warning",
                    "relationship_graph",
                    name,
                    f"Left out {r.name}: {r.parent} is reached through a many-to-many bridge in this view, "
                    f"so {r.child} can't also reach it.",
                )
                continue
            kept.append(r)
        return kept

    def _view(self, name: str, keep: set[str], fact: str | None) -> AssembledView:
        o = self.s.o
        rels = self._relationships(name, keep, fact)
        self.s.issues.extend(check_view(name, rels))
        tables = []
        for alias, t in self.s.tables.items():
            if alias not in keep:
                continue
            database, schema, table = t.view.split(".", 2)
            tables.append(
                sm.Table(
                    name=alias,
                    database=database,
                    schema=schema,
                    table=table,
                    description=t.description,
                    primary_key=list(t.primary_key),
                    dimensions=list(t.dimensions),
                    facts=list(t.facts),
                    metrics=[m for m in t.metrics if table_refs(m.expr) <= keep],
                )
            )
        derived = self._derived_metrics(keep, tables)
        model = sm.SemanticModel(
            name=name,
            database=o.target_database,
            schema=o.target_schema,
            description=self.s.cube.description
            or f"Converted from the SSAS cube {self.s.cube.name}" + (f", focused on {fact}." if fact else "."),
            tables=tables,
            relationships=[
                sm.SemanticRelationship(r.name, r.child, r.parent, list(zip(r.child_columns, r.parent_columns)))
                for r in rels
            ],
            metrics=derived,
            sql_generation=self._sql_instructions(keep),
            question_categorization=self._routing(keep),
        )
        return AssembledView(model, keep, fact)

    def _derived_metrics(self, keep: set[str], tables: list[sm.Table]) -> list[sm.Metric]:
        """Derived metrics whose table metrics, and the derived metrics they use, are all in this view."""
        table_metrics = {f"{t.name}.{m.name}".upper() for t in tables for m in t.metrics}
        derived_names = {m.name.upper() for m in self.s.view_metrics}
        kept: list[sm.Metric] = []
        kept_names: set[str] = set()
        for m in self.s.view_metrics:
            refs = {f"{a}.{n}".upper() for a, n in _qualified(m.expr)}
            words = {w.upper() for w in _bare_words(m.expr)} & derived_names
            if refs <= table_metrics and words <= kept_names:
                kept.append(m)
                kept_names.add(m.name.upper())
        return kept

    def _sql_instructions(self, keep: set[str]) -> str:
        grains = [
            f"{a} is one row per {self.s.db.dsv_tables[t.source_table_id].db_table or t.source_table_id} record"
            for a, t in self.s.tables.items()
            if a in keep and t.kind == "fact" and t.source_table_id in self.s.db.dsv_tables
        ]
        parts = ["Use the relationships in this semantic view instead of writing joins."]
        if grains:
            parts.append("Fact grains: " + "; ".join(grains) + ".")
        bridged = bridged_dimensions(self.s, keep)
        if bridged:
            parts.append(
                "These dimensions are reached through a many-to-many bridge. A fact row counts under every "
                "member it links to, so members can add up to more than the total. Filter them IS NOT NULL "
                "to match SSAS, which only returns members present in the bridge: " + ", ".join(bridged) + "."
            )
        parts.extend(self._flattened_notes(keep))
        rates = [r for r in self.s.rate_like_measures if r.split(".")[0] in keep]
        if rates:
            parts.append(
                "These metrics are rates that the source cube sums; only use them at their native grain: "
                + ", ".join(rates)
                + "."
            )
        parts.extend(self.s.review_notes)
        return "\n".join(parts)

    def _flattened_notes(self, keep: set[str]) -> list[str]:
        """How to group a flattened semi-additive metric, or which per-attribute view to use instead."""
        notes = []
        for f in self.s.flattened:
            if f["table"] in keep:
                notes.append(
                    f"Each {f['fact']} row appears once per distinct {f['dimension']} {f['attribute']}; "
                    f"group by {f['table']}.{f['attribute']} with {', '.join(f['metrics'])}. Do not add "
                    "rows across attribute values for a grand total; use the base fact view for totals."
                )
            elif f["fact"] in keep:
                notes.append(
                    f"{', '.join(f['metrics'])} by {f['dimension']} {f['attribute']}: use the semantic view "
                    f"{self.base_name()}_{f['table']}; Snowflake can't take a semi-additive metric through "
                    "the bridge here."
                )
        return notes

    def _routing(self, keep: set[str]) -> str:
        groups = [g for g in self.s.cube.measure_groups.values() if self.s.fact_alias.get(g.id) in keep]
        if len(groups) < 2:
            return ""
        return (
            "Pick the fact table whose measure group matches the question: "
            + "; ".join(f"{self.s.fact_alias[g.id]} for {g.name}" for g in groups)
            + "."
        )

    def _report_dropped(self, views: list[AssembledView]) -> None:
        """A metric left out of every view is a gap; left out of some is expected with per-fact views."""
        present = set()
        for v in views:
            present |= {f"{t.name}.{m.name}" for t in v.model.tables for m in t.metrics}
            present |= {m.name for m in v.model.metrics}
        everything = {f"{a}.{m.name}" for a, t in self.s.tables.items() for m in t.metrics} | {
            m.name for m in self.s.view_metrics
        }
        for missing in sorted(everything - present):
            metric = next((m for m in self.s.view_metrics if m.name == missing), None)
            evidence = metric.expr if metric else missing
            self.s.issue(
                "error",
                "cross_fact_metric",
                missing,
                "Metric combines facts that no single semantic view contains, so it was left out",
            )
            self.s.unconverted.append(
                {
                    "kind": GapKind.CROSS_FACT_METRIC,
                    "object": missing,
                    "message": "Combines measures from facts that are in different semantic views",
                    "evidence": evidence,
                    "table": None,
                }
            )


def bridged_dimensions(state: CompileState, keep: set[str]) -> list[str]:
    """`TABLE.DIM` dimensions in a view that a fact reaches only through a many-to-many bridge."""
    out: list[str] = []
    for bridge, targets in sorted(state.bridge_targets.items()):
        if bridge not in keep:
            continue
        for _, member, _ in targets:
            for table in [member, *sorted(state.reachable(member))]:
                if table in keep:
                    out += [f"{table}.{d.name}" for d in state.tables[table].dimensions]
    return list(dict.fromkeys(out))


def _qualified(expr: str) -> list[tuple[str, str]]:
    return re.findall(r"\b([A-Za-z_][A-Za-z0-9_$]*)\.([A-Za-z_][A-Za-z0-9_$]*)\b", expr)


def _bare_words(expr: str) -> list[str]:
    return re.findall(r"(?<![.\w])([A-Za-z_][A-Za-z0-9_$]*)(?![.\w(])", expr)
