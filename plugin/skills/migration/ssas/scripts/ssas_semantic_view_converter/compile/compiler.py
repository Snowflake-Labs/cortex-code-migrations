"""Compile one SSAS Multidimensional cube into semantic models, views and gaps.

Stages, each a small class over the shared CompileState:
  PhysicalLayer     one view per DSV table (computed columns, named queries)
  StructureBuilder  measure groups, dimension roles, reference links, snowflaked tables
  BridgeBuilder     every many-to-many dimension as a bridge
  MeasureBuilder    facts, metrics and the MDX calculated members with a known equivalent
  FlattenBuilder    semi-additive metrics sliced by a bridged attribute, as flattened facts
  Assembler         one SemanticModel per semantic view
  build_gaps        what is left for the AI step, a re-run or a person
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from ..families.period_domain import PeriodDomains
from ..families.period_domain import build as build_period_domains
from ..families.ytd_contributions import YtdContributions
from ..families.ytd_contributions import build as build_ytd_contributions
from ..link.bridges import BridgeBuilder
from ..link.linker import StructureBuilder
from ..link.member_folds import register_case_merges, register_null_folds
from ..link.physical import PhysicalLayer
from ..model.contracts import Options
from ..model.cube import Cube, MdDatabase
from ..model.state import CompileState
from ..model.vocabulary import CheckColumn, GapKind, GapStatus
from .assemble import AssembledView, Assembler
from .flatten import FlattenBuilder
from .gaps import build_gaps, status
from .measures import MeasureBuilder
from .parent_child import ParentChildBuilder

_FEATURE_ISSUES = {
    "perspective": (
        "info",
        "Perspectives are not converted. Create a focused semantic view per perspective if needed.",
    ),
    "kpi": ("warning", "KPIs are not converted."),
    "action": ("info", "Actions (drillthrough, URL, reporting) are client features and are not converted."),
    "named_set": ("warning", "Named sets are not converted."),
    "scope_assignment": ("warning", "MDX SCOPE assignments change cell values and are not converted."),
    "writeback": ("warning", "Writeback is not supported by semantic views."),
    "parent_child": ("warning", "Parent-child hierarchy: only the flat attribute is exposed."),
    "default_member": ("warning", "A default member filters SSAS queries implicitly; it is not converted."),
    "translation": ("info", "Translated captions are not converted."),
    "mdx_statement": ("warning", "This MDX script statement is not recognised and is not converted."),
}


@dataclass
class Compilation:
    state: CompileState
    views: list[AssembledView]
    gaps: list[dict]
    stub_tables_sql: str
    ytd_contributions: YtdContributions | None = None
    period_domains: PeriodDomains | None = None

    @property
    def status(self) -> str:
        return status(self.gaps, self.state.issues)


def pick_cube(db: MdDatabase, name: str | None) -> Cube:
    if not db.cubes:
        raise ValueError("No cube found in the SSAS project")
    if name:
        for c in db.cubes.values():
            if name in (c.name, c.id):
                return c
        raise ValueError(f"Cube {name!r} not found; available: {[c.name for c in db.cubes.values()]}")
    if len(db.cubes) > 1:
        raise ValueError(f"Several cubes found; choose one with --cube: {[c.name for c in db.cubes.values()]}")
    return next(iter(db.cubes.values()))


def compile_cube(db: MdDatabase, options: Options) -> Compilation:
    state = CompileState(db, options, pick_cube(db, options.cube))
    physical = PhysicalLayer(state)
    physical.build()
    linker = StructureBuilder(state, physical)
    linker.build()
    for cd in state.cube.dimensions.values():
        dimension = state.db.dimensions[cd.dimension_id]
        for attribute in dimension.attributes.values():
            caption = state.dimension_names.get((cd.id, attribute.id))
            if caption and (
                attribute.has_separate_name or len(attribute.key_columns) > 1 or linker.converts_caption(attribute)
            ):
                keys = linker.key_dimensions(cd.id, attribute.id)
                if keys:
                    state.member_identities[caption] = keys
    _note_unknown_decimal_captions(state)
    ParentChildBuilder(state).build()
    BridgeBuilder(state, linker, physical).build()
    measures = MeasureBuilder(state, linker)
    measures.build()
    FlattenBuilder(state, measures.non_additive).build()
    register_case_merges(state)
    register_null_folds(state)
    physical.render()
    _report_source_features(state)
    _check_target_inventory(state, physical)
    views = Assembler(state).views()
    _add_data_checks(state, views)
    contributions = build_ytd_contributions([view.model for view in views], state)
    for refused in contributions.skipped:
        _ytd_gap(state, f"{refused.ssas_name}: ordinary YTD", refused.reason, refused.plan)
    for item in contributions.objects:
        _ytd_family_gap(state, item)
    domains = build_period_domains([view.model for view in views], state)
    for refused in domains.skipped:
        _ytd_gap(state, f"{refused.ssas_name}: period domain", refused.reason, refused.plan)
    return Compilation(state, views, build_gaps(state, views), physical.stub_tables(), contributions, domains)


def _ytd_gap(state: CompileState, name: str, message: str, evidence: str) -> None:
    state.issue("warning", "calculated_member", name, message)
    state.unconverted.append(
        {
            "kind": GapKind.UNCONVERTED_CALCULATED_MEMBER,
            "object": name,
            "message": message,
            "evidence": evidence,
            "table": None,
        }
    )


def _ytd_family_gap(state: CompileState, item: dict) -> None:
    """A generated YTD family converts its member; the gap is recorded as closed by the converter."""
    name = f"{item['ssas_name']}: ordinary YTD"
    message = (
        f"Converted as the YTD family {item['semantic_view']}, accumulating at "
        f"[{item['effective_granularity_attribute_id']}]."
    )
    if "below_relationship_grain" in item["open_contexts"]:
        message += " Levels below the fact's relationship grain are not exposed."
    state.issue("info", "calculated_member", name, message)
    state.unconverted.append(
        {
            "kind": GapKind.UNCONVERTED_CALCULATED_MEMBER,
            "object": name,
            "message": message,
            "evidence": item["semantic_view"],
            "table": None,
            "resolved": True,
        }
    )


def _note_unknown_decimal_captions(s: CompileState) -> None:
    """xs:decimal is money or numeric in the source; without its type the caption follows numeric."""
    if not s.unknown_decimal_captions:
        return
    columns = ", ".join(sorted(s.unknown_decimal_captions))
    s.issue(
        "warning",
        "member_caption",
        f"{len(s.unknown_decimal_captions)} member columns",
        "Decimal captions rendered with the numeric rule (fixed scale); give the source type in the mapping's "
        f"source_types if any is money, which SSAS renders without trailing zeros: {columns}",
    )
    s.review_notes.append(
        "Decimal member captions assume numeric(p,s) formatting; money columns render without trailing zeros in "
        f"SSAS. Confirm the source types of: {columns}."
    )


def _report_source_features(s: CompileState) -> None:
    """Info and warnings for what the semantic views cannot carry, in the order the report lists them."""
    _report_hierarchies(s)
    _report_features(s)
    _report_security(s)
    used = {d.dimension_id for d in s.cube.dimensions.values()}
    for d in s.db.dimensions.values():
        if d.id not in used:
            s.issue("info", "dimension", d.name, "Database dimension not used by the cube; not converted")
    for original, new in s.n.renamed.items():
        s.issue("info", "naming", original, f"Not a plain SQL identifier; emitted as {new}")


def _report_hierarchies(s: CompileState) -> None:
    for cd in s.cube.dimensions.values():
        dim = s.db.dimensions[cd.dimension_id]
        for h in dim.hierarchies:
            levels = " > ".join(dim.attributes[a].name for a in h.level_attribute_ids if a in dim.attributes)
            s.issue(
                "info",
                "hierarchy",
                f"{cd.name}.{h.name}",
                f"Semantic views have no hierarchies; the levels are separate dimensions: {levels}",
            )


def _report_features(s: CompileState) -> None:
    for f in s.db.features:
        if f.kind == "parent_child" and (f.owner, f.name) in s.flattened_parent_child:
            s.issue(
                "info",
                "parent_child",
                f"{f.owner}.{f.name}",
                "Flattened into depth, path and level columns on the dimension.",
            )
            continue
        severity, message = _FEATURE_ISSUES[f.kind]
        s.issue(
            severity,
            "unsupported_feature",
            f"{f.kind}: {f.owner}" + (f".{f.name}" if f.name else ""),
            message + (f" ({f.detail})" if f.detail else ""),
        )


def _report_security(s: CompileState) -> None:
    if s.cube.has_cell_security:
        s.issue(
            "info",
            "security",
            s.cube.name,
            "Cube cell security is not carried onto the semantic view. A semantic view has no cell security.",
        )
    for role in s.db.roles.values():
        s.issue(
            "info",
            "security",
            role.name,
            "SSAS role is not carried onto the semantic view. Snowflake roles and row access policies are "
            "separate objects.",
        )


def _check_target_inventory(s: CompileState, physical: PhysicalLayer) -> None:
    """When the migrated inventory is known, missing tables or columns are errors: the views would not compile."""
    objects = {o.upper() for o in s.o.target_objects}
    columns = {k.upper(): {c.upper() for c in v} for k, v in s.o.target_columns.items()}
    if not objects and not columns:
        return
    for t in sorted((t for t in s.db.dsv_tables.values() if not t.is_named_query), key=lambda t: t.id):
        target = physical.source_name(t).rsplit(".", 1)[-1].strip('"').upper()
        if objects and target not in objects:
            s.issue("error", "target_inventory", t.id, f"Source table {target} was not found in the target inventory")
            continue
        if target in columns:
            missing = sorted(
                c.db_name
                for c in t.columns.values()
                if not c.is_computed and c.db_name and c.db_name.strip('"').upper() not in columns[target]
            )
            if missing:
                s.issue("error", "target_inventory", t.id, f"Columns missing in target {target}: {', '.join(missing)}")


def _add_data_checks(s: CompileState, views: list[AssembledView]) -> None:
    """Row counts per view, and each additive metric against the same aggregate over its physical view."""
    names = sorted({t.view for t in s.tables.values()})
    s.validation.append(
        "-- Row counts: every view should return rows once data is loaded\n"
        + "\nUNION ALL\n".join(
            f"SELECT '{v}' AS view_name, COUNT(*) AS {CheckColumn.ROW_COUNT} FROM {v}" for v in names
        )
        + ";"
    )
    branches = []
    for alias, metric, physical_expr in s.metric_parity:
        view = next(
            (
                v
                for v in views
                if any(t.name == alias and any(m.name == metric for m in t.metrics) for t in v.model.tables)
            ),
            None,
        )
        if view is None:
            continue
        branches.append(
            f"SELECT '{alias}.{metric}' AS metric, (SELECT * FROM SEMANTIC_VIEW({view.model.fqn} "
            f"METRICS {alias}.{metric})) AS semantic_value, "
            f"(SELECT {physical_expr} FROM {s.tables[alias].view}) AS physical_value"
        )
    if branches:
        s.validation.append(
            "-- Metric parity: semantic-view value vs the same aggregate over the physical view "
            "(diff must be 0)\nSELECT metric, semantic_value, physical_value, "
            f"semantic_value - physical_value AS {CheckColumn.DIFF} FROM (\n" + "\nUNION ALL\n".join(branches) + "\n);"
        )


def report_dict(c: Compilation) -> dict:
    s = c.state
    return {
        "cube": s.cube.name,
        "status": c.status,
        "source": {"database": s.o.source_database, "schema": s.o.source_schema},
        "target": {"database": s.o.target_database, "schema": s.o.target_schema},
        "summary": _summary(c),
        "issues": [asdict(i) for i in s.issues],
    }


def _summary(c: Compilation) -> dict:
    s = c.state
    by_severity: dict[str, int] = {}
    for i in s.issues:
        by_severity[i.severity] = by_severity.get(i.severity, 0) + 1
    usages = [d for g in s.cube.measure_groups.values() for d in g.dimensions]
    return {
        "dsv_tables": len(s.db.dsv_tables),
        "computed_columns": sum(1 for t in s.db.dsv_tables.values() for col in t.columns.values() if col.is_computed),
        "views_generated": len(s.views),
        "semantic_views": len(c.views),
        "logical_tables": len(s.tables),
        "relationships": len(s.relationships),
        "dimensions": sum(len(t.dimensions) for t in s.tables.values()),
        "facts": sum(len(t.facts) for t in s.tables.values()),
        "measures_in_cube": sum(len(g.measures) for g in s.cube.measure_groups.values()),
        "metrics_from_measures": s.counts["converted_metrics"],
        "calculated_members": s.counts["calculated_members"],
        "derived_metrics": s.counts["derived_metrics"],
        "window_metrics": s.counts["window_metrics"],
        "dimension_usages": {k: sum(1 for d in usages if d.kind == k) for k in sorted({d.kind for d in usages})},
        "issues": by_severity,
        "open_gaps": sum(1 for g in c.gaps if g["status"] == GapStatus.OPEN),
    }
