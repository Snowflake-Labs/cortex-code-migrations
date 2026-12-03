"""Closed vocabularies the emitted reports use; each member's value is the exact string written to JSON."""

from __future__ import annotations

from enum import StrEnum


class Status(StrEnum):
    """Conversion status, the next action: fix and re-run, a person reviews, or nothing left."""

    BLOCKED = "blocked"
    NEEDS_REVIEW = "needs_review"
    COMPLETE = "complete"


class GapStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    UNRESOLVABLE = "unresolvable"


class Resolver(StrEnum):
    """Who can close a gap."""

    RERUN = "rerun"
    HUMAN = "human"


class GapKind(StrEnum):
    UNCONVERTED_MEASURE = "unconverted_measure"
    UNCONVERTED_CALCULATED_MEMBER = "unconverted_calculated_member"
    CROSS_FACT_METRIC = "cross_fact_metric"
    UNSUPPORTED_FEATURE = "unsupported_feature"


class CheckColumn(StrEnum):
    """Result columns of the checks in validation.sql; the emitters alias their counts with these."""

    DUPLICATE_KEYS = "duplicate_keys"
    ORPHAN_ROWS = "orphan_rows"
    CASE_COLLISIONS = "case_collisions"
    NULL_MEMBERS = "null_members"
    MISSING_MEMBERS = "missing_members"
    MISSING_PRIOR_MEMBERS = "missing_prior_members"
    NULL_MEMBER_KEYS = "null_member_keys"
    ORPHAN_PARENTS = "orphan_parents"
    PARTIAL_NULL_PARENTS = "partial_null_parents"
    DEEPER_THAN_EXPOSED = "deeper_than_exposed"
    GAPS = "gaps"
    VIOLATIONS = "violations"
    DIFF = "diff"
    TRAILING_SPACE_MERGES = "trailing_space_merges"
    ROW_COUNT = "row_count"


# A check fails when one of these columns is non-zero; every other result column is information only
# (trailing_space_merges: raw spellings SSAS also trims into one member; row_count: view sizes).
MUST_BE_ZERO_CHECKS = frozenset(
    {
        CheckColumn.DUPLICATE_KEYS,
        CheckColumn.ORPHAN_ROWS,
        CheckColumn.CASE_COLLISIONS,
        CheckColumn.NULL_MEMBERS,
        CheckColumn.MISSING_MEMBERS,
        CheckColumn.MISSING_PRIOR_MEMBERS,
        CheckColumn.NULL_MEMBER_KEYS,
        CheckColumn.ORPHAN_PARENTS,
        CheckColumn.PARTIAL_NULL_PARENTS,
        CheckColumn.DEEPER_THAN_EXPOSED,
        CheckColumn.GAPS,
        CheckColumn.VIOLATIONS,
        CheckColumn.DIFF,
    }
)
