"""Column and alias names, and the shape record, the generated period-domain code shares."""

from __future__ import annotations

from dataclasses import dataclass

from ..model import semantic as sm
from ..model.state import CompileState

YEAR_POS = "PP_YPOS"


POS = "PP_POS"


MEMBER_KEY = "PP_MEMBER_KEY"


CURRENT = "PP_CURRENT"


PRIOR = "PP_PRIOR"


ROLE = "PP_ROLE"


FACT_KEY = "PP_FACT_MEMBER_KEY"


VALUE = "PP_VALUE"


HELPERS = {YEAR_POS, POS, MEMBER_KEY, CURRENT, PRIOR, ROLE, FACT_KEY, VALUE}


MEMBER_PREFIX = "MEMBER"


UNKNOWN_KEY = "UNKNOWN"


UNKNOWN_CAPTION = "Unknown"


@dataclass
class PriorShape:
    """One prior/growth plan's resolved source tables and the suffix of its generated view names."""

    model: sm.SemanticModel
    state: CompileState
    plan: dict
    fact: sm.Table
    metric: sm.Metric
    raw: str
    time: sm.Table
    path: list
    suffix: str
