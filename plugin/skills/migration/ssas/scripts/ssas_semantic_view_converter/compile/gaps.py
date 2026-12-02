"""What the converter left undone, as a deterministic report (the manifest's `gaps`).

Each gap names who can close it: `rerun` (run the converter again with an option) or `human`
(a decision, a source change, or a Snowflake object outside the semantic view).
"""

from __future__ import annotations

from ..model.state import CompileState
from ..model.vocabulary import GapKind, GapStatus, Resolver, Status
from .assemble import AssembledView

GAP_ERROR_CATEGORIES = {"measure", "calculated_member", "cross_fact_metric", "many_to_many"}

_FEATURES = {
    "kpi": (Resolver.HUMAN, "KPI not converted. Define its value and goal as metrics by hand if users need them."),
    "named_set": (Resolver.HUMAN, "Named set not converted. Recreate it as a filter where users need it."),
    "scope_assignment": (
        Resolver.HUMAN,
        "MDX SCOPE assignments overwrite cell values; check every affected metric by hand.",
    ),
    "default_member": (
        Resolver.HUMAN,
        "A default member filters every SSAS query implicitly; semantic views have no "
        "default filter, so tell users to apply it.",
    ),
    "parent_child": (
        Resolver.HUMAN,
        "Parent-child hierarchy: semantic views can't recurse, so only the flat attribute is "
        "exposed. Flatten the hierarchy into level columns upstream if users need it.",
    ),
    "writeback": (Resolver.HUMAN, "Writeback has no semantic-view equivalent."),
}


def _views_with(views: list[AssembledView], table: str | None) -> list[str]:
    return [v.model.name for v in views if table is None or table in v.tables]


def _feature(state: CompileState, feature) -> tuple[str, str, bool]:
    if feature.kind == "parent_child" and (feature.owner, feature.name) in state.flattened_parent_child:
        return (Resolver.HUMAN, "Parent-child hierarchy flattened into depth, path and level columns.", True)
    resolver, message = _FEATURES[feature.kind]
    return resolver, message, False


def _gap(kind: str, resolvable_by: str, obj: str, message: str, target: list[str], evidence="", **extra) -> dict:
    return {
        "id": f"{kind}:{obj}",
        "kind": kind,
        "resolvable_by": resolvable_by,
        "object": obj,
        "message": message,
        "evidence": evidence,
        "target": target,
        **extra,
        "status": GapStatus.OPEN,
        "resolution": None,
    }


def _close_by_converter(gap: dict) -> None:
    gap["status"] = GapStatus.RESOLVED
    gap["resolution"] = {"by": "converter", "support": "supported", "live_verified": False}


def _source_gaps(state: CompileState, views: list[AssembledView], gaps: list[dict]) -> None:
    for item in state.unconverted:
        gaps.append(
            _gap(
                item["kind"],
                Resolver.HUMAN,
                item["object"],
                item["message"],
                _views_with(views, item["table"]),
                item["evidence"],
            )
        )
        if item.get("resolved"):
            _close_by_converter(gaps[-1])
    for feature in state.db.features:
        if feature.kind not in _FEATURES:
            continue
        resolver, message, resolved = _feature(state, feature)
        obj = f"{feature.kind}:{feature.owner}" + (f".{feature.name}" if feature.name else "")
        gaps.append(_gap(GapKind.UNSUPPORTED_FEATURE, resolver, obj, message, _views_with(views, None), feature.detail))
        if resolved:
            _close_by_converter(gaps[-1])


def build_gaps(state: CompileState, views: list[AssembledView]) -> list[dict]:
    gaps: list[dict] = []
    _source_gaps(state, views, gaps)
    return gaps


def status(gaps: list[dict], issues) -> Status:
    """The next action: blocked (fix and re-run), needs_review (a person), complete.

    An unresolvable gap is closed but still needs a person to accept it.
    """
    open_gaps = [g for g in gaps if g["status"] == GapStatus.OPEN]
    structural = [i for i in issues if i.severity == "error" and i.category not in GAP_ERROR_CATEGORIES]
    if structural or any(g["resolvable_by"] == Resolver.RERUN for g in open_gaps):
        return Status.BLOCKED
    if open_gaps or any(g["status"] == GapStatus.UNRESOLVABLE for g in gaps):
        return Status.NEEDS_REVIEW
    return Status.COMPLETE
