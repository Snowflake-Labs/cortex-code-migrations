"""Parse MDX script calculated members and classify them for semantic-view conversion.

Only patterns with a verified semantic-view equivalent are converted:
  alias        [Measures].[X] or SUM([Measures].[X])                   -> derived metric
  arithmetic   +, -, *, / and numbers over measures                     -> derived metric
  ytd          SUM(YTD(<time member>), [Measures].[X])                  -> window metric
  prior_period ([Measures].[X] at PARALLELPERIOD(level, n))            -> window metric over the encoded period key
  growth       CASE ... current - PARALLELPERIOD ... END                -> window metric (current - prior)
prior_ytd (YTD of a PARALLELPERIOD member) and everything else is classified and reported as a gap.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .mdx_kinds import classify

PROPERTY_NAMES = (
    "FORMAT_STRING",
    "NON_EMPTY_BEHAVIOR",
    "VISIBLE",
    "DISPLAY_FOLDER",
    "ASSOCIATED_MEASURE_GROUP",
    "FORE_COLOR",
    "BACK_COLOR",
    "FONT_NAME",
    "FONT_SIZE",
    "FONT_FLAGS",
    "LANGUAGE",
    "SOLVE_ORDER",
    "SCOPE_ISOLATION",
    "DESCRIPTION",
    "CAPTION",
)


@dataclass
class CalcMember:
    name: str
    expression: str
    properties: dict[str, str] = field(default_factory=dict)
    ignored_properties: list[str] = field(default_factory=list)
    kind: str = "other"
    measures: list[str] = field(default_factory=list)
    cube_dimension: str | None = None
    hierarchy: str | None = None
    level: str | None = None
    offset: int = 0
    note: str | None = None
    periods_to_date_level: str | None = None
    # The boundary's name is not English "Year": the compiler accepts it only when its ASSL Type is Years.
    boundary_needs_years_type: bool = False

    @property
    def visible(self) -> bool:
        return self.properties.get("VISIBLE", "1").strip().lower() not in ("0", "false")


def strip_comments(script: str) -> str:
    out, i, n = [], 0, len(script)
    quote = None
    while i < n:
        ch = script[i]
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
            i += 1
        elif ch in ("'", '"'):
            quote = ch
            out.append(ch)
            i += 1
        elif script.startswith("/*", i):
            end = script.find("*/", i + 2)
            i = n if end < 0 else end + 2
        elif script.startswith("--", i) or script.startswith("//", i):
            end = script.find("\n", i)
            i = n if end < 0 else end
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _scan(ch: str, quote: str | None, bracket: bool, depth: int) -> tuple[str | None, bool, int, bool]:
    if quote:
        return (None if ch == quote else quote), bracket, depth, False
    if bracket:
        return quote, ch != "]", depth, False
    if ch in ("'", '"'):
        return ch, bracket, depth, False
    if ch == "[":
        return quote, True, depth, False
    if ch == "(":
        return quote, bracket, depth + 1, False
    if ch == ")":
        return quote, bracket, depth - 1, False
    return quote, bracket, depth, True


def split_top_level(text: str, sep: str) -> list[str]:
    """Split on a separator that is outside quotes, brackets and parentheses."""
    parts, depth, bracket, quote, start = [], 0, False, None, 0
    for i, ch in enumerate(text):
        quote, bracket, depth, exposed = _scan(ch, quote, bracket, depth)
        if exposed and ch == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return parts


def parse_script(script: str) -> list[CalcMember]:
    members = []
    for stmt in split_top_level(strip_comments(script), ";"):
        m = re.match(
            r"\s*CREATE\s+(?:MEMBER\s+)?(?:CURRENTCUBE\s*\.\s*)?\[Measures\]\s*\.\s*\[([^\]]+)\]\s+AS\s+(.*)$",
            stmt,
            re.I | re.S,
        )
        if not m:
            continue
        name, body = m.group(1), m.group(2)
        expr_parts, props, ignored = [], {}, []
        for chunk in split_top_level(body, ","):
            key = re.match(r"\s*([A-Z_]+)\s*=\s*(.*)$", chunk, re.S)
            if key and key.group(1).upper() in PROPERTY_NAMES:
                props[key.group(1).upper()] = key.group(2).strip().strip("'\"")
            elif not props:
                expr_parts.append(chunk)
            else:
                ignored.append(chunk.strip())
        member = CalcMember(
            name=name, expression=",".join(expr_parts).strip(), properties=props, ignored_properties=ignored
        )
        classify(member)
        members.append(member)
    return members


# Statements the reader converts, or that features.py already reports (SET, SCOPE and what runs inside a scope).
_KNOWN_STATEMENT = re.compile(
    r"\s*(?:CALCULATE|SCOPE\b|END\s+SCOPE|FREEZE\b|THIS\b|\[|\(|"
    r"CREATE\s+(?:DYNAMIC\s+)?SET\b|CREATE\s+(?:MEMBER\s+)?(?:CURRENTCUBE\s*\.\s*)?\[Measures\])",
    re.I,
)


def unrecognised_statements(script: str) -> list[str]:
    """First line of every script statement that is neither converted nor already reported."""
    found = []
    for statement in split_top_level(strip_comments(script), ";"):
        if statement.strip() and not _KNOWN_STATEMENT.match(statement):
            found.append(re.sub(r"\s+", " ", statement.strip().splitlines()[0]))
    return found
