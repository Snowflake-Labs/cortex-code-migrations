"""The records the YTD family builders pass between each other."""

from __future__ import annotations

from dataclasses import dataclass

from ..model import semantic as sm
from ..model.naming import QuotedIdent
from ..model.state import CompileState


@dataclass
class Contribution:
    """Inputs of one family's contribution view."""

    model: sm.SemanticModel
    state: CompileState
    plan: dict
    fact: sm.Table
    raw: str
    path: list
    member_view: str
    projected: dict
    attributes: dict
    extra: dict


@dataclass
class FamilyInputs:
    """One family's resolved source shape and generated view names, shared by its model, proofs and M2M tables."""

    model: sm.SemanticModel
    state: CompileState
    plan: dict
    fact: sm.Table
    metric: sm.Metric
    time: sm.Table
    path: list
    projected: dict
    extra: dict
    identity: list
    member_view: QuotedIdent
    contribution_view: QuotedIdent
    raw_view: QuotedIdent
    raw_member_key: str


@dataclass
class Family:
    """Everything one YTD family's SQL generation produced, for the metadata sections."""

    model: sm.SemanticModel
    state: CompileState
    plan: dict
    fact: sm.Table
    time: sm.Table
    path: list
    member_view: str
    contribution_view: str
    raw_view: str
    projected: dict
    extra: dict
    identity: list
    coordinates: list
    slicers: dict
    raw_keys: dict
    raw_member_key: str
    family: sm.SemanticModel
    shape: dict
    checks: list
    orphan: dict
    second_hops: list
    contribution_alias: str
    display_alias: str
    m2m_families: list
    helper_columns: list
