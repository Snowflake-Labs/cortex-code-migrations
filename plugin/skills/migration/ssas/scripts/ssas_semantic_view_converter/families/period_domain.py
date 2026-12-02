"""Period-domain families: prior-period and growth metrics over generated member and date domains."""

from __future__ import annotations

from copy import deepcopy

from ..model import semantic as sm
from ..model.naming import sql_name
from ..model.state import CompileState
from .period_meta import dates_check, metadata, proofs
from .period_names import HELPERS, PriorShape
from .period_queries import (
    connected,
    contribution_query,
    dates_query,
    exists_shape,
    fact_edges,
    level_refs,
    member_query,
    plan_refs,
)
from .period_tables import contribution_table, dates_table, display_table, level_relationships
from .sql import (
    FamilyArtifacts,
    Unsupported,
    _helper_view,
    _join_path,
    _metric,
    _table,
    _unknown_enabled,
    _view,
    build_families,
    sum_base,
)


class PeriodDomains(FamilyArtifacts):
    """Generated period-domain dependencies and family models; local generation is not backend parity."""


def _shape(model, state, plan: dict):
    if not plan.get("shift_level_is_top"):
        raise Unsupported("ParallelPeriod level is not the first hierarchy level; ancestor ordinal unproven")
    if plan["kind"] not in ("prior_period", "growth") or not isinstance(plan.get("offset"), int):
        raise Unsupported("only ParallelPeriod prior/growth with a constant offset is generated")
    levels = plan["levels"]
    for level in levels:
        if level.get("order_by") != "Key" or len(level["key_dimensions"]) != 1 or not level.get("dimension"):
            raise Unsupported(f"level [{level['level']}] needs one Key-ordered key dimension for member ordinals")
    fact, metric = _metric(model, plan["source_metric"])
    base = sum_base(metric.expr)
    if base is None or metric.non_additive:
        raise Unsupported("period-domain contributions require one additive SUM base expression")
    refs = [ref for level in levels for ref in [*level["key_dimensions"], level["dimension"]]]
    owners = {ref.split(".", 1)[0] for ref in refs}
    if len(owners) != 1:
        raise Unsupported("hierarchy member identity spans multiple tables")
    time = _table(model, owners.pop())
    if time.name == fact.name:
        raise Unsupported("fact-bound member domain is not a full dimension domain")
    path = _join_path(model, fact.name, time.name)
    taken = {column.strip('"').upper() for column in state.tables[fact.name].columns}
    if taken & HELPERS or any(column.startswith("PP_D") for column in taken):
        raise Unsupported("period-domain helper columns collide with source columns")
    return fact, metric, base, time, path


def _family(x: PriorShape, levels: list[dict], dates_view: str | None = None):
    """Contribution and display tables per level plus every table of the base measure group.

    SSAS groups a prior measure by any attribute of its measure group, many-to-many dimensions through
    their bridges included, so the family keeps the base model's table graph with the fact replaced by
    the contributions. The role's own date table stays: its hierarchy coordinates move to
    PRIOR_DISPLAY_<LEVEL>, and its other attributes restrict the contributing fact row's own date.
    """
    model, plan, fact, time, path = x.model, x.plan, x.fact, x.time, x.path
    family = deepcopy(model)
    family.name = sql_name(f"{model.name}_PRIOR_{plan['name']}")
    family.description = "Generated positional ParallelPeriod model; public backend parity remains unverified."
    business = fact_edges(model, fact)
    kept = connected(model.relationships, fact.name) - {fact.name}
    hidden = {ref.split(".", 1)[1] for ref in plan_refs(plan) if ref.split(".", 1)[0] == time.name}
    family.tables = [
        deepcopy(table) if table.name != time.name or not dates_view else dates_table(time, path, dates_view)
        for table in model.tables
        if table.name in kept
    ]
    for table in family.tables:
        table.metrics = []
        if table.name == time.name:
            table.dimensions = [item for item in table.dimensions if item.name not in hidden]
    family.metrics = []
    family.relationships = [
        deepcopy(rel) for rel in model.relationships if rel.left_table in kept and rel.right_table in kept
    ]
    source = model.table(fact.name)
    for level in levels:
        contribution, display = contribution_table(plan, fact, source, level), display_table(level)
        family.tables.extend([contribution, display])
        family.relationships.extend(level_relationships(contribution.name, display.name, business, path, dates_view))
    family.sql_generation = (
        "Each prior/growth metric is answered on its own level: group by the dimensions of "
        "the matching PRIOR_DISPLAY_<LEVEL> table for the period, plus any other dimension. Prior is the value of the member at the "
        "same ordinal inside the year that many year ordinals earlier among dimension members "
        "(SSAS ParallelPeriod); a period with prior data but no current data has a row."
    )
    family.question_categorization = "Generated prior-period model; public backend acceptance pending."
    return family


def _emit(model, state, plan, result):
    fact, metric, raw, time, path = _shape(model, state, plan)
    x = PriorShape(model, state, plan, fact, metric, raw, time, path, sql_name(f"{model.name}_{plan['name']}"))
    levels, sections = _levels(x)
    if len({entry["contribution_table"] for entry in levels}) != len(levels) or any(
        model.table(entry["contribution_table"]) or model.table(entry["display_table"]) for entry in levels
    ):
        raise Unsupported("generated period-domain logical aliases collide")
    dates_view = None
    if exists_shape(model, time, path):
        dates_view = _helper_view(model, state, f"PRIOR_DATES_{x.suffix}")
        sections.append(_view(dates_view, dates_query(model, time, path, plan, levels)))
    family = _family(x, levels, dates_view)
    checks = proofs(fact, path, levels, _unknown_enabled(plan))
    if dates_view:
        checks.append(dates_check(dates_view, path))
    result.models.append(family)
    result.checks.extend(checks)
    result.objects.append(metadata(x, family, levels, dates_view, checks))
    return sections


def _levels(x: PriorShape) -> tuple[list[dict], list[str]]:
    """Per source level: the member and contribution views, and the entry describing them."""
    model, state, plan, suffix = x.model, x.state, x.plan, x.suffix
    levels, sections = [], []
    for index, level in enumerate(plan["levels"]):
        label = sql_name(level["level"])
        member_view = _helper_view(model, state, f"PRIOR_MEMBERS_{suffix}_{label}")
        contribution_view = _helper_view(model, state, f"PRIOR_CONTRIB_{suffix}_{label}")
        projected = {ref: f"PP_D{position}" for position, ref in enumerate(level_refs(plan, index))}
        name = plan["name"] if not level["suffix"] else f"{plan['name']}_{level['suffix']}"
        entry = {
            "level": level["level"],
            "index": index,
            "member_view": member_view,
            "contribution_view": contribution_view,
            "projected": projected,
            "metric": name,
            "contribution_table": f"PRIOR_CONTRIB_{label}",
            "display_table": f"PRIOR_DISPLAY_{label}",
            "description": f"{x.metric.description} ({plan['ssas_name']}; level {level['level']}; positional "
            f"ParallelPeriod over dimension members; group by PRIOR_DISPLAY_{label} only)",
        }
        levels.append(entry)
        sections += [
            _view(member_view, member_query(model, x.time, plan, index, projected)),
            _view(
                contribution_view,
                contribution_query(model, state, plan, index, x.fact, x.raw, x.path, member_view),
            ),
        ]
    return levels, sections


def build(models: list[sm.SemanticModel], state: CompileState) -> PeriodDomains:
    """Generate period-domain families; unprovable shapes are reported, never approximated."""
    return build_families(PeriodDomains(), state.prior_plan, models, state, "prior_period_domain", _emit)
