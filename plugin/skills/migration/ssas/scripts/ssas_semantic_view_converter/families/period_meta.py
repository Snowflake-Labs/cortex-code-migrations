"""Proof queries and metadata a period-domain family adds to the manifest and validation script."""

from __future__ import annotations

from ..model.vocabulary import CheckColumn
from .period_names import CURRENT, MEMBER_KEY, POS, PRIOR, ROLE, UNKNOWN_CAPTION, UNKNOWN_KEY, YEAR_POS, PriorShape
from .period_queries import contribution_key
from .sql import (
    _unknown_enabled,
)


def proofs(fact, path, levels, unknown: bool = False) -> list[dict]:
    checks = []
    for level in levels:
        view = level["member_view"]
        checks.append(
            {
                "sql": f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM (SELECT {MEMBER_KEY} FROM {view} "
                f"GROUP BY {MEMBER_KEY} HAVING COUNT(*) > 1)",
                "expected": 0,
                "message": f"[{level['level']}] member identity maps to several captions",
            }
        )
        checks.append(
            {
                "sql": f"SELECT ABS((SELECT COUNT(*) FROM {level['contribution_view']} WHERE {ROLE} = 'CURRENT') "
                f"- (SELECT COUNT(*) FROM {fact.fqn} f"
                + ("" if unknown else " WHERE " + " AND ".join(f"f.{left} IS NOT NULL" for left, _ in path[0].columns))
                + f")) AS {CheckColumn.VIOLATIONS}",
                "expected": 0,
                "message": f"[{level['level']}] facts with a period key must match exactly one member",
            }
        )
        key = contribution_key(fact)
        if key:
            checks.append(
                {
                    "sql": f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM (SELECT 1 FROM {level['contribution_view']} "
                    f"GROUP BY {', '.join(key)} HAVING COUNT(*) > 1)",
                    "expected": 0,
                    "message": f"[{level['level']}] contribution key must be unique",
                }
            )
    return checks


def dates_check(dates_view: str, path) -> dict:
    key = ", ".join([*(f"PP_K{n}" for n in range(len(path[0].columns))), MEMBER_KEY])
    return {
        "sql": f"SELECT COUNT(*) AS {CheckColumn.VIOLATIONS} FROM (SELECT 1 FROM {dates_view} GROUP BY {key} HAVING COUNT(*) > 1)",
        "expected": 0,
        "message": "per-member role dates must be unique per date key and display member",
    }


def metadata(x: PriorShape, family, levels: list[dict], dates_view: str | None, checks: list[dict]) -> dict:
    model, state, plan, fact, time = x.model, x.state, x.plan, x.fact, x.time
    return {
        "plan": plan["name"],
        "ssas_name": plan["ssas_name"],
        "kind": plan["kind"],
        "offset": plan["offset"],
        "source_view": model.fqn,
        "semantic_view": family.fqn,
        "source_metric": plan["source_metric"],
        "time_table": time.fqn,
        "fact_table": fact.fqn,
        "dates_view": dates_view,
        "dates_table": time.name if dates_view else None,
        "dates_columns": ([dim.name for dim in family.table(time.name).dimensions] if dates_view else []),
        "levels": _level_metadata(levels),
        "all_metric": f"{levels[0]['contribution_table']}.{plan['name']}_AT_ALL",
        "contribution_columns": [*state.tables[fact.name].columns, MEMBER_KEY, CURRENT, PRIOR, ROLE],
        "display_columns_extra": [YEAR_POS, POS, MEMBER_KEY],
        "semantics": _semantics(plan, dates_view),
        "unknown_member_enabled": _unknown_enabled(plan),
        "unknown_member_key": UNKNOWN_KEY,
        "checks": checks,
        "live_verified": False,
        "replacement_eligible": False,
        "dependencies": [
            time.fqn,
            fact.fqn,
            *(item for entry in levels for item in (entry["member_view"], entry["contribution_view"])),
            *([dates_view] if dates_view else []),
        ],
    }


def _level_metadata(levels) -> list[dict]:
    return [
        {
            "level": entry["level"],
            "metric": f"{entry['contribution_table']}.{entry['metric']}",
            "contribution_table": entry["contribution_table"],
            "display_table": entry["display_table"],
            "member_view": entry["member_view"],
            "contribution_view": entry["contribution_view"],
            "display_dimensions": {
                ref: f"{entry['display_table']}.{ref.split('.', 1)[1]}" for ref in entry["projected"]
            },
            "member_columns": entry["projected"],
        }
        for entry in levels
    ]


def _semantics(plan, dates_view) -> dict:
    return {
        "prior": "positional cousin among dimension members (SSAS ParallelPeriod)",
        "prior_only_periods": "row present; growth = -prior",
        "growth": "empty-as-zero; both empty is NULL",
        "same_dimension_filters": (
            "AutoExists: a role-date attribute holds the contributing fact's own "
            "value only where it coexists with the display member"
            if dates_view
            else "filter the contributing facts' own date only"
        ),
        "all_level": "NULL (documented deviation for growth 'NA')",
        "null_period_keys": (
            f"NULL role keys -> '{UNKNOWN_CAPTION}' member (key '{UNKNOWN_KEY}', NULL "
            "coordinates) at every level, ordered after the last member; prior = the "
            "last real year (first child of it below Year), growth empty-as-zero"
            if _unknown_enabled(plan)
            else "facts with a NULL period key contribute nowhere"
        ),
    }
