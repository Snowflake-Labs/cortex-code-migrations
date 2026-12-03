"""Metadata describing each generated YTD family, for the manifest and reviewers."""

from __future__ import annotations

from ..model.naming import is_bridge_table, sql_name
from .sql import (
    _unknown_enabled,
)
from .ytd_contribution import (
    declared_key,
    result_cast,
)
from .ytd_members import period_ends, source_columns
from .ytd_names import (
    ANCHOR,
    CARRIER_KEY,
    CELL_SUPPORT,
    FACT_ROW,
    MEMBER_CAPTION,
    MEMBER_KEY,
    NON_NULL_SUPPORT,
    RAW_VALUE,
    ROW_KEY,
    SOURCE_SUPPORT,
    SUPPORT,
    UNKNOWN_CAPTION,
    UNKNOWN_KEY,
    VALUE,
)
from .ytd_proofs import key_not_found
from .ytd_types import Family


def identity_metadata(b: Family) -> dict:
    return {
        "plan": b.plan["name"],
        "ssas_name": b.plan["ssas_name"],
        "source_view": b.model.fqn,
        "semantic_view": b.family.fqn,
        "metric": f"{b.contribution_alias}.{b.plan['name']}",
        "raw_fact_table": b.fact.name,
        "contribution_table": b.contribution_alias,
        "raw_display_relationship": f"{b.fact.name}_TO_DISPLAY",
        "raw_view": b.raw_view,
        # raw_display_columns are the display edge's join columns; coordinates stay in the view too.
        "raw_display_columns": {MEMBER_KEY: b.raw_member_key},
        "raw_coordinate_columns": b.raw_keys,
        "raw_member_key_column": b.raw_member_key,
        "member_key_column": MEMBER_KEY,
        "member_caption_column": MEMBER_CAPTION,
        "unknown_member_enabled": _unknown_enabled(b.plan),
        "unknown_member_key": UNKNOWN_KEY,
        "unknown_member_caption": UNKNOWN_CAPTION,
        "unknown_member_ytd": "base_value" if _unknown_enabled(b.plan) else "not_applicable",
        "key_not_found": key_not_found(b.plan),
        "orphan_check": b.orphan,
    }


def slicer_metadata(b: Family) -> dict:
    return {
        "same_dimension_slicers": {
            name: {"dimension": f"{b.contribution_alias}.{name}", "column": column, "display_column": b.extra[name]}
            for name, column in b.slicers.items()
        },
        "source_date_attributes": {
            name: {
                "dimension": f"{b.contribution_alias}.SOURCE_{name}",
                "column": column,
                "use_with": "period_end_metrics",
                "no_fact_carriers": "NULL (one NULL group, YTD NULL)",
            }
            for name, column in source_columns(b.extra).items()
        },
        "display_same_dimension_attributes": {name: f"{b.contribution_alias}.{name}" for name in b.slicers},
        "same_dimension_cross_hierarchy_filter": "row_level_slicer" if b.slicers else "not_applicable",
        "removed_source_date_relationship": f"{b.contribution_alias}_{b.path[0].name}" if b.slicers else None,
        "omitted_source_dimensions": {b.time.name: b.shape["omitted_source_dimensions"]},
        "kept_source_dimensions": {
            b.time.name: b.shape["kept_source_dimensions"],
            "reason": "referenced by a retained metric; filters there restrict "
            "contributing facts by source date, not the display coordinate",
        },
    }


def m2m_metadata(b: Family) -> dict:
    return {
        "m2m_diagnostic": {
            "code": "YTD_M2M_BRIDGE_ONLY",
            "status": "fail_closed",
            "dimensions": b.shape["bridge_only_tables"],
            "message": "No many-to-one path from YTD contribution/display tables; the "
            "semantic view rejects YTD grouped or filtered by these dimensions.",
            "bridge_families": [item["dimension"] for item in b.m2m_families],
        },
        "m2m_families": b.m2m_families,
        "period_end_metrics": {
            level: {
                "metric": f"{b.contribution_alias}.{sql_name(b.plan['name'] + '_AT_' + level)}",
                "flag_column": flag,
                "period_keys": [b.projected[ref] for ref in keys],
            }
            for level, (flag, keys) in period_ends(b.plan).items()
        },
        "second_hop_carriers": [
            {"name": rel.name, "via": rel.left_table, "dimension": rel.right_table} for rel in b.second_hops
        ],
        "degenerate_dimensions": b.shape["degenerate_dimensions"],
        "unsupported_cases": [
            {
                "code": "YTD_CARRIER_DEGENERATE_GROUP",
                "dimensions": b.shape["degenerate_dimensions"],
                "message": "DOMAIN rows of display members with no eligible fact have no fact-row "
                "attribute values. When any exists, YTD grouped by a degenerate dimension returns "
                "one extra NULL group whose YTD is NULL; SSAS shows no such member. The generated "
                "view does not drop it; consumers must treat that NULL group as absent.",
            },
            {
                "code": "zero_fact_second_hop_member_without_intermediate",
                "message": "Only eligible facts are expanded, so a business or second-hop member "
                "with no eligible fact is absent, not an EMPTY row.",
            },
        ],
    }


def column_metadata(b: Family) -> dict:
    return {
        "display_table": b.display_alias,
        "contribution_columns": b.helper_columns,
        "source_metric_type": b.plan.get("result_data_type"),
        "result_cast": result_cast(b.plan),
        "source_metric_metadata": b.plan.get("source_metric_metadata", {}),
        "display_dimensions": {ref: f"{b.display_alias}.{ref.split('.', 1)[1]}" for ref in b.projected},
        "filter_key_columns": {
            rel.right_table: [left for left, _ in rel.columns]
            for rel in b.model.relationships
            if rel.left_table == b.fact.name and not is_bridge_table(rel.right_table)
        },
        "source_support_column": SOURCE_SUPPORT,
        "member_view": b.member_view,
        "contribution_view": b.contribution_view,
        "fact_identity": list(b.fact.primary_key),
        "contribution_identity": b.coordinates,
        "contribution_member_identity": b.identity,
        "contribution_primary_key": declared_key(b.identity, b.fact),
        "carrier_key_column": CARRIER_KEY,
        "row_key_column": ROW_KEY,
        "fact_row_kind": FACT_ROW,
        "member_columns": b.projected,
        "display_columns": [*b.projected.values(), *b.extra.values(), ANCHOR, MEMBER_KEY, MEMBER_CAPTION],
        "anchor_column": ANCHOR,
        "value_column": VALUE,
        "support_column": SUPPORT,
        "non_null_support_column": NON_NULL_SUPPORT,
        "cell_support_column": CELL_SUPPORT,
        "raw_value_column": RAW_VALUE,
        "source_role": b.plan.get("cube_dimension"),
        "source_levels": b.plan.get("source_levels", b.plan["levels"]),
        "effective_granularity_attribute_id": b.plan.get("effective_granularity_attribute_id"),
        "relationship_granularity_attribute_id": b.plan.get("relationship_granularity_attribute_id"),
        "below_grain_levels": b.plan.get("below_grain_levels", []),
        "key_null_processing": b.plan.get("key_null_processing"),
    }


def context_metadata(b: Family) -> dict:
    return {
        "context_contract": {
            "accumulation_role": b.plan.get("cube_dimension_id"),
            "omitted_hierarchy": "All; do not bind another calculation to this family's anchor",
            "same_dimension_coordinates": "Intersect source member keys before accumulation; empty intersection is absent tuple, not zero",
            "member_domain": b.time.fqn,
            "unknown_or_orphan": (
                f"NULL role keys -> '{UNKNOWN_CAPTION}' member (YTD = its base value, SSAS-captured); "
                "non-NULL unmatched keys fail the orphan proof"
            ),
            "all_identity": "Original unexpanded fact primary key; never sum expanded raw values",
            "support_semantics": {
                SUPPORT: "eligible contribution",
                NON_NULL_SUPPORT: "eligible non-null value",
                CELL_SUPPORT: "explicit display member carrier; not source AutoExists proof",
                SOURCE_SUPPORT: "matched source member identity independently of display",
            },
        },
        "source_hierarchy": b.plan.get("hierarchy"),
        "year_keys": b.plan["year_keys"],
        "levels": b.plan["levels"],
        "unknown_member": b.plan.get("unknown_member"),
        "business_relationships": [
            {"name": rel.name, "left": rel.left_table, "right": rel.right_table, "columns": rel.columns}
            for rel in b.family.relationships
            if rel.right_table != b.time.name
        ],
        "all_behavior": b.plan.get("all_behavior", "unverified"),
        "semantics": b.plan.get("semantics"),
        "source_script_sha256": b.plan.get("source_script_sha256"),
        "live_verified": False,
        "replacement_eligible": False,
        "checks": b.checks,
        "dependencies": [b.time.fqn, b.fact.fqn, b.member_view, b.contribution_view, b.raw_view],
        "open_contexts": [
            "unknown_or_orphan_members",
            "same_date_autoexists",
            "independent_hierarchy_metrics",
            "multiselect_context",
            "source_empty_cell_type_parity",
            "backend_dispatch",
        ],
    }


def add_context_flags(b: Family, metadata: dict) -> None:
    metadata["supported_contexts"] = ["generated_same_year_contributions", "unexpanded_base_metrics"]
    metadata["open_contexts"] += ["zero_fact_business_member", "public_mixed_metric_dispatch", "source_all_branch"]
    if b.state.fact_bridges.get(b.fact.name) or b.shape["bridge_only_tables"]:
        metadata["open_contexts"].append("many_to_many_business_filters")
    if result_cast(b.plan) is None:
        metadata["open_contexts"].append("source_result_type_mapping")
    if b.plan.get("below_grain_levels"):
        metadata["open_contexts"].append("below_relationship_grain")
    metadata["context_diagnostics"] = [
        {
            "code": "YTD_OMITTED_HIERARCHY_CONTEXT",
            "status": "unverified",
            "message": "A selected hierarchy anchor must not become CurrentMember of an omitted hierarchy; mixed named metrics need independent anchors.",
        },
        {
            "code": "YTD_SAME_DIMENSION_AUTOEXISTS",
            "status": "unverified",
            "message": "Same-dimension calendar coordinates require source leaf-key intersection, independently of fact support or equal printed period keys."
            + (
                " Emitted as row-level slicer dimensions on the contribution table; backend parity unverified."
                if b.slicers
                else ""
            ),
        },
        {
            "code": "YTD_UNKNOWN_ALL_IDENTITY",
            "status": "unverified",
            "message": "Unmatched facts retain raw values and display carriers but no eligible source member; All must use original fact identity and source-bound processing policy.",
        },
        {
            "code": "YTD_M2M_BRIDGE_ONLY",
            "status": "fail_closed",
            "dimensions": b.shape["bridge_only_tables"],
            "message": "Bridge-only dimensions are unreachable from the main YTD tables. Per-member YTD is the separate "
            "<YTD>_BY_<DIM> metric on a bridge-level table (each fact once per member); never sum it at All.",
        },
        {
            "code": "YTD_UNKNOWN_MEMBER_YTD",
            "status": "supported" if _unknown_enabled(b.plan) else "not_applicable",
            "message": "Unknown is its own year ancestor in SSAS (PeriodsToDate = {Unknown}): its YTD equals its base value, "
            "EMPTY when no NULL-key fact has a value (captured open_items_20261104 unknown_COD/Calendar).",
        },
    ]
