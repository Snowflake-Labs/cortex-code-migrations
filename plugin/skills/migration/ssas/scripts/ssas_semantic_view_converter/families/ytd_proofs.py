"""Proof queries the YTD families add to the generated validation script."""

from __future__ import annotations

from ..model.vocabulary import CheckColumn
from .sql import (
    _role_key_null,
    _unknown_enabled,
)
from .ytd_contribution import declared_key, display_keys
from .ytd_names import MEMBER_KEY
from .ytd_types import FamilyInputs


def proofs(x: FamilyInputs):
    fact, plan, member_view, contribution_view, raw_view = (
        x.fact,
        x.plan,
        x.member_view,
        x.contribution_view,
        x.raw_view,
    )
    keys = ", ".join(declared_key(x.identity, fact))
    # A fact whose source year or leaf key is NULL joins no display member, so check it on the raw view.
    coordinates = display_keys(x.time, plan, x.projected, x.state.tables[fact.name].columns).values()
    unresolved = " OR ".join(f"{column} IS NULL" for column in coordinates)
    if _unknown_enabled(plan):
        unresolved = f"({unresolved}) AND NOT ({_role_key_null(x.path, '')})"
    member_keys = MEMBER_KEY
    return [
        {
            "sql": f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM (SELECT {member_keys} FROM {member_view} GROUP BY {member_keys} HAVING COUNT(*) > 1)",
            "expected": 0,
            "message": "YTD member identity maps to multiple captions or ancestors",
        },
        {
            "sql": f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM (SELECT {keys} FROM {contribution_view} GROUP BY {keys} HAVING COUNT(*) > 1)",
            "expected": 0,
            "message": "YTD raw fact/member contribution identity fans out",
        },
        {
            "sql": f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM (SELECT DISTINCT {', '.join(fact.primary_key)} FROM {raw_view} WHERE {unresolved})",
            "expected": 0,
            "message": "Unknown/null/orphan date support requires source processing-policy parity",
        },
        {
            "sql": f"SELECT ABS((SELECT COUNT(*) FROM {raw_view}) - (SELECT COUNT(*) FROM {fact.fqn})) AS {CheckColumn.VIOLATIONS}",
            "expected": 0,
            "message": "YTD raw display projection changes the original fact grain",
        },
        _orphan_check(raw_view, x.raw_member_key, plan),
    ]


def key_not_found(plan: dict) -> str:
    # The reader does not parse ErrorConfiguration yet; the SSAS engine default for KeyNotFound stops processing.
    return plan.get("key_not_found") or "ReportAndStop_assumed"


def _orphan_check(raw_view, raw_member_key, plan) -> dict:
    """Fail closed: SSAS KeyNotFound=ReportAndStop rejects the cube, so unmatched role keys must not exist."""
    return {
        "code": "YTD_ORPHAN_ROLE_KEY",
        "sql": f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM {raw_view} WHERE {raw_member_key} IS NULL",
        "expected": 0,
        "key_not_found": key_not_found(plan),
        "message": "Fact role key has no source member (SSAS KeyNotFound would stop processing); "
        "do not NULL-group orphan facts",
    }
