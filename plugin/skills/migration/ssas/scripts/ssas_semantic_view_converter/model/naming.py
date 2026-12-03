"""Identifier policy for generated SQL."""

from __future__ import annotations

import re
from typing import NewType

_UNSAFE = re.compile(r"[^A-Za-z0-9_]+")
# An identifier Snowflake accepts unquoted (it upper-cases it); the one pattern every check uses.
PLAIN = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")

# Snowflake reserved keywords: never usable unquoted as an identifier.
RESERVED = frozenset(
    """
ACCOUNT ALL ALTER AND ANY AS BETWEEN BY CASE CAST CHECK COLUMN CONNECT CONNECTION CONSTRAINT CREATE CROSS CURRENT
CURRENT_DATE CURRENT_TIME CURRENT_TIMESTAMP CURRENT_USER DATABASE DELETE DISTINCT DROP ELSE EXISTS FALSE FOLLOWING
FOR FROM FULL GRANT GROUP GSCLUSTER HAVING ILIKE IN INCREMENT INNER INSERT INTERSECT INTO IS ISSUE JOIN LATERAL LEFT
LIKE LOCALTIME LOCALTIMESTAMP MINUS NATURAL NOT NULL OF ON OR ORDER ORGANIZATION QUALIFY REGEXP REVOKE RIGHT RLIKE
ROW ROWS SAMPLE SCHEMA SELECT SET SOME START TABLE TABLESAMPLE THEN TO TRIGGER TRUE TRY_CAST UNION UNIQUE UPDATE
USING VALUES VIEW WHEN WHENEVER WHERE WITH
""".split()
)


def is_plain(name: str) -> bool:
    """Usable unquoted: a simple identifier that is not a reserved keyword."""
    return bool(PLAIN.fullmatch(name)) and name.upper() not in RESERVED


# An identifier, possibly database.schema-qualified, already safe to splice into generated SQL.
QuotedIdent = NewType("QuotedIdent", str)


def quote(name: str) -> str:
    """Always-quoted identifier: embedded double quotes are doubled."""
    return '"' + name.replace('"', '""') + '"'


def quote_identifier(name: str) -> str:
    """The single identifier quoter: plain names stay unquoted (Snowflake upper-cases them), plain
    reserved words are quoted upper-case, anything else is quoted verbatim."""
    if is_plain(name):
        return name
    if PLAIN.fullmatch(name):
        return quote(name.upper())
    return quote(name)


def sql_name(name: str) -> str:
    """Turn an SSAS display name into an upper-case unquoted Snowflake identifier."""
    cleaned = _UNSAFE.sub("_", name.strip()).strip("_").upper()
    if not cleaned:
        cleaned = "UNNAMED"
    if cleaned[0].isdigit():
        cleaned = "_" + cleaned
    if cleaned in RESERVED:
        cleaned += "_"
    return cleaned


_LINE_BREAKERS = re.compile(r"[\x00-\x1f\x7f\x85\u2028\u2029]+")


def sql_comment(text: str) -> str:
    """Text safe inside a -- comment line: a control character could end the comment, so each run becomes a space."""
    return _LINE_BREAKERS.sub(" ", text)


class Namer:
    """Renders column and object identifiers, and remembers every name it had to change."""

    def __init__(self, quoted: bool):
        self.quoted = quoted
        self.renamed: dict[str, str] = {}

    def col(self, name: str) -> str:
        if self.quoted:
            return quote(name)
        if PLAIN.fullmatch(name):
            return quote_identifier(name)
        safe = sql_name(name)
        self.renamed[name] = safe
        return safe


# The linker names a generated many-to-many bridge with this prefix; the families recognise a bridge by it.
BRIDGE_PREFIX = "BRG_"


def is_bridge_table(alias: str) -> bool:
    return alias.startswith(BRIDGE_PREFIX)
