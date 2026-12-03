"""YTD contribution families: the entry point that assembles each family model and its SQL."""

from __future__ import annotations

from copy import deepcopy

from ..model import semantic as sm
from ..model.naming import is_bridge_table, sql_name
from ..model.state import CompileState
from .sql import (
    FamilyArtifacts,
    Unsupported,
    _helper_view,
    _join_path,
    _view,
    build_families,
)
from .ytd_contribution import (
    bridge_only_tables,
    business_edges,
    contribution_query,
    contribution_table,
    degenerate_dimensions,
    display_keys,
    generated_aliases,
    many_to_one_reach,
    omit_source_dimensions,
    raw_display_query,
    raw_member_key_column,
    second_hop_edges,
)
from .ytd_m2m import build_m2m_families
from .ytd_members import (
    member_query,
    period_ends,
    same_dimension_attributes,
    slicer_columns,
    source_columns,
    source_shape,
)
from .ytd_metadata import (
    add_context_flags,
    column_metadata,
    context_metadata,
    identity_metadata,
    m2m_metadata,
    slicer_metadata,
)
from .ytd_names import (
    ANCHOR,
    CARRIER_KEY,
    CELL_SUPPORT,
    MEMBER_CAPTION,
    MEMBER_KEY,
    NON_NULL_SUPPORT,
    RAW_VALUE,
    ROW_KEY,
    SOURCE_SUPPORT,
    SUPPORT,
    UNKNOWN_CAPTION,
    VALUE,
)
from .ytd_proofs import proofs
from .ytd_types import Contribution, Family, FamilyInputs


class YtdContributions(FamilyArtifacts):
    """Generated YTD dependencies and family models; local generation is not backend parity."""


def _family_model(x: FamilyInputs):
    model, state, plan, fact, time = x.model, x.state, x.plan, x.fact, x.time
    projected, extra, raw_member_key = x.projected, x.extra, x.raw_member_key
    family = deepcopy(model)
    family.name = f"{model.name}_YTD_{sql_name(plan['name'])}"
    family.description = "Generated raw-fact and YTD display model; public backend parity remains unverified."
    contribution_alias, display_alias = generated_aliases(model, fact, time)
    # Only the targeted window is replaced; raw SUM/COUNT and their source graph retain their grain.
    raw = family.table(fact.name)
    if raw is None:
        raise Unsupported(f"{fact.name} is not a table of {model.name}")
    # Every YTD window metric is dropped, not only this family's: another family's window YTD has different
    # semantics on the same interface. That family's own contribution YTD lives in its own view.
    windows = {item["name"] for item in state.ytd_plan}
    for table in family.tables:
        table.metrics = [item for item in table.metrics if item.name not in windows]
    # Same logical name and identity; only the backing view adds the display keys for the display edge.
    raw.database, raw.schema, raw.table = x.raw_view.split(".", 2)
    contribution = contribution_table(fact, x.metric, plan, x.contribution_view, x.identity, contribution_alias, extra)
    database, schema, table_name = x.member_view.split(".", 2)
    members = sm.Table(display_alias, database, schema, table_name, primary_key=[MEMBER_KEY])
    members.dimensions = [
        sm.Dimension(ref.split(".", 1)[1], f"{display_alias}.{column}") for ref, column in projected.items()
    ]
    members.dimensions += [
        sm.Dimension(MEMBER_KEY, f"{display_alias}.{MEMBER_KEY}", data_type="VARCHAR"),
        sm.Dimension(MEMBER_CAPTION, f"{display_alias}.{MEMBER_CAPTION}", data_type="VARCHAR"),
    ]
    omitted, kept = omit_source_dimensions(family, time, extra)
    family.tables.extend([contribution, members])
    family.relationships.extend(
        sm.SemanticRelationship(
            f"{contribution_alias}_{rel.name}", contribution_alias, rel.right_table, list(rel.columns)
        )
        for rel in model.relationships
        if rel.left_table == fact.name
        and not is_bridge_table(rel.right_table)
        # The slicer columns replace the source-date edge: no second, source-only path.
        and not (extra and rel.name == x.path[0].name)
    )
    family.relationships.append(
        sm.SemanticRelationship(
            f"{contribution_alias}_TO_DISPLAY", contribution_alias, display_alias, [(MEMBER_KEY, MEMBER_KEY)]
        )
    )
    # Many-to-one onto unique display members: raw SUM/COUNT keep the original fact grain.
    family.relationships.append(
        sm.SemanticRelationship(f"{fact.name}_TO_DISPLAY", fact.name, display_alias, [(raw_member_key, MEMBER_KEY)])
    )
    bridge_only = bridge_only_tables(model, fact)
    for start in (contribution_alias, display_alias):
        if leaked := many_to_one_reach(family.relationships, start) & set(bridge_only):
            raise Unsupported(f"YTD table {start} reaches bridge-only dimensions many-to-one: {sorted(leaked)}")
    family.sql_generation = (
        "Source-date coordinates and YTD display coordinates have distinct logical tables. "
        "Base metrics use only the unexpanded original fact table, which reaches the display "
        "members on its own projected display keys (<fact>_TO_DISPLAY). Public mixed-metric "
        "Month/Year/All and explicit EMPTY rows require backend acceptance. Do not sum "
        "expanded raw values or completed YTD answers. NULL role keys show under the "
        f"'{UNKNOWN_CAPTION}' display member, whose YTD equals its base value (SSAS-captured). Same-dimension date "
        f"attributes are slicer dimensions on {contribution_alias}: one filter there restricts "
        "both the display coordinate and the contributing facts' source date; YTD has no "
        "source-date edge. Dimensions reached only through a bridge are intentionally unreachable from YTD tables (many-to-many fails closed)."
    )
    family.question_categorization = "Generated YTD model; public multi-measure backend acceptance pending."
    degenerate = degenerate_dimensions(
        contribution, business_edges(model, fact, _join_path(model, fact.name, time.name))
    )
    return family, {
        "degenerate_dimensions": degenerate,
        "omitted_source_dimensions": omitted,
        "kept_source_dimensions": kept,
        "bridge_only_tables": bridge_only,
    }


def _emit(model, state, plan, result):
    b, sections = _assemble(model, state, plan)
    metadata = {
        **identity_metadata(b),
        **slicer_metadata(b),
        **m2m_metadata(b),
        **column_metadata(b),
        **context_metadata(b),
    }
    add_context_flags(b, metadata)
    result.models.append(b.family)
    result.objects.append(metadata)
    result.checks.extend(b.checks)
    return sections


def _assemble(model, state, plan) -> tuple[Family, list[str]]:
    fact, metric, raw, time, path, dimensions = source_shape(model, state, plan)
    suffix = sql_name(f"{model.name}_{plan['name']}")
    member_view = _helper_view(model, state, f"YTD_MEMBERS_{suffix}")
    contribution_view = _helper_view(model, state, f"YTD_CONTRIBUTIONS_{suffix}")
    raw_view = _helper_view(model, state, f"YTD_RAW_{suffix}")
    attributes = same_dimension_attributes(model, state, time, plan, dimensions)
    members, projected, extra = member_query(model, time, plan, dimensions, attributes)
    query, identity, coordinates = contribution_query(
        Contribution(model, state, plan, fact, raw, path, member_view, projected, attributes, extra)
    )
    slicers = slicer_columns(extra)
    raw_keys = display_keys(time, plan, projected, state.tables[fact.name].columns)
    raw_member_key = raw_member_key_column(time, state.tables[fact.name].columns)
    raw_query = raw_display_query(model, plan, fact, path, raw_keys, raw_member_key)
    inputs = FamilyInputs(
        model,
        state,
        plan,
        fact,
        metric,
        time,
        path,
        projected,
        extra,
        identity,
        member_view,
        contribution_view,
        raw_view,
        raw_member_key,
    )
    family, shape = _family_model(inputs)
    checks = proofs(inputs)
    second_hops = second_hop_edges(model, fact, business_edges(model, fact, path))
    contribution_alias, display_alias = generated_aliases(model, fact, time)
    m2m_sections, m2m_families, m2m_checks = build_m2m_families(inputs, family, suffix)
    orphan = checks[-1]
    checks += m2m_checks
    helper_columns = [
        *state.tables[fact.name].columns,
        *projected.values(),
        ANCHOR,
        MEMBER_KEY,
        *(flag for flag, _ in period_ends(plan).values()),
        *slicers.values(),
        *source_columns(extra).values(),
        VALUE,
        SUPPORT,
        NON_NULL_SUPPORT,
        CELL_SUPPORT,
        RAW_VALUE,
        SOURCE_SUPPORT,
        CARRIER_KEY,
        ROW_KEY,
    ]
    b = Family(
        model,
        state,
        plan,
        fact,
        time,
        path,
        member_view,
        contribution_view,
        raw_view,
        projected,
        extra,
        identity,
        coordinates,
        slicers,
        raw_keys,
        raw_member_key,
        family,
        shape,
        checks,
        orphan,
        second_hops,
        contribution_alias,
        display_alias,
        m2m_families,
        helper_columns,
    )
    sections = [_view(member_view, members), _view(contribution_view, query), _view(raw_view, raw_query), *m2m_sections]
    return b, sections


def build(models: list[sm.SemanticModel], state: CompileState) -> YtdContributions:
    """Generate normal YTD family artifacts, explicitly diagnosing unproved source contexts."""
    return build_families(YtdContributions(), state.ytd_plan, models, state, "ytd_contributions", _emit)
