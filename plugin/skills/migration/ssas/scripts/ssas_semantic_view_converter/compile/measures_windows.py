"""Window metrics: the entry points that turn YTD and ParallelPeriod calculated members into metrics."""

from __future__ import annotations

from ..families.periods import PeriodPlanner
from .period_keys import proven_step
from .period_shift import encoded_shift, period_base
from .ytd_binding import resolved_ytd_member, reviewed_ytd_member, ytd_base, ytd_level
from .ytd_emit import emit_ytd


def add_ytd(builder, member, owner: str | None, description: str, meta: str) -> None:
    member = resolved_ytd_member(builder, reviewed_ytd_member(builder, member))
    ready = ytd_base(builder, member, owner)
    if ready is None:
        return
    base, cd, levels = ready
    period_attr = ytd_level(builder, member, levels)
    emit_ytd(builder, member, cd, levels, period_attr, base, owner, description, meta)


def add_period_shift(builder, member, owner: str | None, description: str, meta: str) -> None:
    """Semantic-view metrics per level when the key step is proven, else prior-period member mappings."""
    ready = period_base(builder, member, owner)
    if ready is None:
        return
    base, cd, dim, levels = ready
    if proven_step(builder, member, cd, levels) is not None:
        encoded_shift(builder, member, cd, levels, base, owner, description, meta)
        return
    if PeriodPlanner(builder.s, builder.linker).build(member, base, cd, dim, levels):
        return
    encoded_shift(builder, member, cd, levels, base, owner, description, meta)
