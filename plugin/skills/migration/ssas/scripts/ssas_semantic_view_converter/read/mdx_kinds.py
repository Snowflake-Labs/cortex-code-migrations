"""MDX calculated-member shapes, one function per shape.

Add a new shape by appending a function to RULES. A function returns true when it
recognizes the expression and sets the member's kind.
"""

from __future__ import annotations

import re

MEASURE_REF = re.compile(r"\[Measures\]\s*\.\s*\[([^\]]+)\]", re.I)
MEMBER_PATH = re.compile(r"((?:\[[^\]]+\]\s*\.\s*)+)CurrentMember", re.I)
PARALLEL_PERIOD = re.compile(
    r"PARALLELPERIOD\s*\(\s*\[([^\]]+)\]\s*\.\s*\[([^\]]+)\]\s*\.\s*\[([^\]]+)\]\s*,\s*(\d+)", re.I
)
PERIODS_TO_DATE = re.compile(
    r"(?:SUM|AGGREGATE)\s*\(\s*PERIODSTODATE\s*\(\s*(\[[^\]]+\]\s*\.\s*\[[^\]]+\]\s*\.\s*\[[^\]]+\])\s*,\s*(.*?)\s*\)"
    r"\s*,\s*\[Measures\]\s*\.\s*\[[^\]]+\]\s*\)",
    re.I | re.S,
)
IIF_SAFE_DIVIDE = re.compile(
    r"IIF\s*\(\s*\[Measures\]\s*\.\s*\[([^\]]+)\]\s*=\s*0\s*,\s*NULL\s*,\s*(.*?)\s*/\s*"
    r"\[Measures\]\s*\.\s*\[\1\]\s*\)",
    re.I | re.S,
)


YEAR_BOUNDARY_ONLY = "Only an explicit Year boundary is supported for PeriodsToDate YTD classification"


def _member_path(text: str) -> tuple[str | None, str | None, str | None]:
    """(cube dimension, hierarchy, level) from a [Dim].[Hier].[Level].CurrentMember path."""
    m = MEMBER_PATH.search(text)
    if not m:
        return None, None, None
    names = re.findall(r"\[([^\]]+)\]", m.group(1))
    return (names[0] if names else None, names[1] if len(names) > 1 else None, names[2] if len(names) > 2 else None)


def classify(member) -> None:
    """Set the member's kind and parts from its MDX expression."""
    classify_member(member, re.sub(r"\s+", " ", member.expression).strip())


def classify_member(member, expr: str) -> None:
    member.measures = MEASURE_REF.findall(expr)
    for rule in RULES:
        if rule(member, expr):
            return
    member.kind = "other"


def _alias(member, expr: str) -> bool:
    single = re.fullmatch(r"(?:SUM\s*\(\s*)?\[Measures\]\s*\.\s*\[[^\]]+\](?:\s*\))?", expr, re.I)
    if not (single and len(member.measures) == 1):
        return False
    member.kind = "alias"
    return True


def _arithmetic(member, expr: str) -> bool:
    residue = MEASURE_REF.sub("0", expr)
    if not (member.measures and re.fullmatch(r"[\d\s.+\-*/()]+", residue)):
        return False
    member.kind = "arithmetic"
    return True


def _ytd(member, expr: str) -> bool:
    ytd = re.fullmatch(r"SUM\s*\(\s*YTD\s*\((.*)\)\s*,\s*\[Measures\]\s*\.\s*\[[^\]]+\]\s*\)", expr, re.I)
    if not (ytd and len(member.measures) == 1):
        return False
    parallel = PARALLEL_PERIOD.search(ytd.group(1))
    if parallel:
        member.kind = "prior_ytd"
        member.cube_dimension, member.hierarchy, member.level = parallel.group(1), parallel.group(2), parallel.group(3)
        member.offset = int(parallel.group(4))
        member.note = "YTD of a PARALLELPERIOD member (prior-year YTD) has no single-window equivalent"
        return True
    member.kind = "ytd"
    member.cube_dimension, member.hierarchy, member.level = _member_path(ytd.group(1))
    if not member.hierarchy:
        member.note = (
            "YTD() is given a dimension member without a hierarchy, so the year level it "
            "accumulates to is ambiguous in the source cube"
        )
    return True


def _periods_to_date(member, expr: str) -> bool:
    periods = PERIODS_TO_DATE.fullmatch(expr)
    if not (periods and len(member.measures) == 1):
        return False
    names = re.findall(r"\[([^\]]+)\]", periods.group(1))
    current = re.fullmatch(r"\[([^\]]+)\]\s*\.\s*\[([^\]]+)\]\s*\.\s*CurrentMember", periods.group(2), re.I)
    if current is None or tuple(names[:2]) != current.groups():
        member.kind = "other"
        member.note = "PeriodsToDate requires the exact same dimension/hierarchy and hierarchy.CurrentMember"
        return True
    if re.search(r"\b(month|quarter|day)\b", names[2], re.I):
        member.kind = "other"
        member.note = YEAR_BOUNDARY_ONLY
        return True
    # Level names need not be English; the compiler then requires the level's ASSL Type to be Years.
    member.boundary_needs_years_type = not re.search(r"\byear\b", names[2], re.I)
    member.kind = "ytd"
    member.cube_dimension, member.hierarchy = names[:2]
    # The boundary is not the CurrentMember grain; leaving level unset keeps
    # the existing hierarchy-current-member Month default and grain warning.
    member.level = None
    member.periods_to_date_level = names[2]
    member.note = (
        f"Explicit PeriodsToDate boundary [{names[2]}]; no ASSL time type is inferred. "
        "Requires a reviewed natural Year/Month hierarchy; SUM and AGGREGATE equivalence "
        "is limited to a SUM base measure."
    )
    return True


def _safe_divide(member, expr: str) -> bool:
    if not (IIF_SAFE_DIVIDE.fullmatch(expr) and len(member.measures) >= 2):
        return False
    member.kind = "safe_divide"
    return True


def _growth(member, expr: str) -> bool:
    if not (re.search(r"\bCASE\b", expr, re.I) and re.search(r"PARALLELPERIOD", expr, re.I)):
        return False
    member.kind = "growth"
    parallel = PARALLEL_PERIOD.search(expr)
    if parallel:
        member.cube_dimension, member.hierarchy, member.level = parallel.group(1), parallel.group(2), parallel.group(3)
        member.offset = int(parallel.group(4))
    shape = re.fullmatch(
        r"CASE WHEN \[(?P<d>[^\]]+)\]\.\[(?P<h>[^\]]+)\]\.CurrentMember\.Level IS \[(?P=d)\]\.\[(?P=h)\]\.\[\(All\)\] "
        r"THEN \"NA\" ELSE \(\[(?P=d)\]\.\[(?P=h)\]\.CurrentMember, ?\[Measures\]\.\[(?P<m>[^\]]+)\]\) - "
        r"\( ?PARALLELPERIOD ?\(\[(?P=d)\]\.\[(?P=h)\]\.\[[^\]]+\], ?\d+, ?\[(?P=d)\]\.\[(?P=h)\]\.CurrentMember\), ?"
        r"\[Measures\]\.\[(?P=m)\]\) END",
        expr,
        re.I,
    )
    if not (parallel and shape):
        member.note = "growth expression does not match the supported CASE/PARALLELPERIOD shape"
    return True


def _prior_period(member, expr: str) -> bool:
    period = r"PARALLELPERIOD\s*\(\s*\[([^\]]+)\]\s*\.\s*\[([^\]]+)\]\s*\.\s*\[([^\]]+)\]\s*,\s*(\d+)\s*,.*\)"
    measure = r"\[Measures\]\s*\.\s*\[[^\]]+\]"
    parallel = re.fullmatch(rf"\(\s*{period}\s*,\s*{measure}\s*\)", expr, re.I) or re.fullmatch(
        rf"\(\s*{measure}\s*,\s*{period}\s*\)", expr, re.I
    )
    if not (parallel and len(member.measures) == 1):
        return False
    member.kind = "prior_period"
    member.cube_dimension, member.hierarchy, member.level = parallel.group(1), parallel.group(2), parallel.group(3)
    member.offset = int(parallel.group(4))
    return True


RULES = (_alias, _arithmetic, _ytd, _periods_to_date, _safe_divide, _growth, _prior_period)
