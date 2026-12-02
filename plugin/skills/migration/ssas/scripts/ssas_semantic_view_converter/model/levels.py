"""Calendar level detection: the ASSL Attribute.Type first, the English level name only as a fallback."""

from __future__ import annotations

import re

# ASSL Attribute.Type values that place an attribute on a calendar.
CALENDAR_TYPES = frozenset(
    {"Years", "HalfYears", "Quarters", "Trimesters", "Months", "Weeks", "TenDays", "Days", "Date", "DayOfYear"}
)


def is_level(attr, attr_type: str, name: str, word: bool = True) -> bool:
    """The ASSL Attribute.Type, or the level name for older projects that omit it."""
    if attr.attr_type == attr_type:
        return True
    return bool(re.search(rf"\b{name}\b", attr.name, re.I)) if word else name in attr.name.lower()


def has_calendar_levels(dim) -> bool:
    """A dimension whose attributes are typed as calendar levels, whatever their names."""
    return any(attr.attr_type in CALENDAR_TYPES for attr in dim.attributes.values())
