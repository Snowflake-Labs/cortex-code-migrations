"""Tokens and type tables for the T-SQL scalar translator."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from ..model.naming import quote_identifier

STR, NUM, DATE, BOOL, UNKNOWN = "string", "number", "date", "boolean", "unknown"

XS_TYPES: Mapping[str, str] = MappingProxyType(
    {
        "string": STR,
        "char": STR,
        "int": NUM,
        "short": NUM,
        "long": NUM,
        "byte": NUM,
        "unsignedByte": NUM,
        "unsignedShort": NUM,
        "unsignedInt": NUM,
        "unsignedLong": NUM,
        "decimal": NUM,
        "double": NUM,
        "float": NUM,
        "dateTime": DATE,
        "date": DATE,
        "time": DATE,
        "boolean": BOOL,
    }
)

SQL_TYPES: Mapping[str, tuple[str, str]] = MappingProxyType(
    {
        "int": ("INT", NUM),
        "integer": ("INT", NUM),
        "bigint": ("BIGINT", NUM),
        "smallint": ("SMALLINT", NUM),
        "tinyint": ("TINYINT", NUM),
        "bit": ("BOOLEAN", BOOL),
        "money": ("NUMBER(19,4)", NUM),
        "smallmoney": ("NUMBER(10,4)", NUM),
        "float": ("FLOAT", NUM),
        "real": ("FLOAT", NUM),
        "decimal": ("NUMBER", NUM),
        "numeric": ("NUMBER", NUM),
        "varchar": ("VARCHAR", STR),
        "nvarchar": ("VARCHAR", STR),
        "char": ("CHAR", STR),
        "nchar": ("CHAR", STR),
        "text": ("VARCHAR", STR),
        "ntext": ("VARCHAR", STR),
        "date": ("DATE", DATE),
        "datetime": ("TIMESTAMP_NTZ", DATE),
        "datetime2": ("TIMESTAMP_NTZ", DATE),
        "smalldatetime": ("TIMESTAMP_NTZ", DATE),
        "time": ("TIME", DATE),
    }
)

# CONVERT(varchar, <date>, style) -> TO_CHAR format
CONVERT_STYLES: Mapping[str, str] = MappingProxyType(
    {
        "1": "MM/DD/YY",
        "101": "MM/DD/YYYY",
        "2": "YY.MM.DD",
        "102": "YYYY.MM.DD",
        "3": "DD/MM/YY",
        "103": "DD/MM/YYYY",
        "10": "MM-DD-YY",
        "110": "MM-DD-YYYY",
        "11": "YY/MM/DD",
        "111": "YYYY/MM/DD",
        "12": "YYMMDD",
        "112": "YYYYMMDD",
        "23": "YYYY-MM-DD",
        "120": "YYYY-MM-DD HH24:MI:SS",
        "121": "YYYY-MM-DD HH24:MI:SS.FF3",
        "126": 'YYYY-MM-DD"T"HH24:MI:SS.FF3',
    }
)

# .NET FORMAT() date tokens -> Snowflake TO_CHAR tokens, longest first
DOTNET_DATE_TOKENS = (
    ("yyyy", "YYYY"),
    ("yy", "YY"),
    ("MMMM", "MMMM"),
    ("MMM", "MON"),
    ("MM", "MM"),
    ("dddd", "DY"),
    ("dd", "DD"),
    ("HH", "HH24"),
    ("hh", "HH12"),
    ("mm", "MI"),
    ("ss", "SS"),
    ("tt", "AM"),
)

# One Snowflake string constant as snowflake_string writes it: '' is a quote, \\ a backslash.
SNOWFLAKE_STRING = re.compile(r"'(?:[^'\\]|''|\\\\)*'")
_SNOWFLAKE_ESCAPE = re.compile(r"''|\\\\")


def tsql_string_value(literal: str) -> str:
    """The text of one T-SQL string literal: an optional N prefix, '' for a quote, backslash literal."""
    return literal.removeprefix("N")[1:-1].replace("''", "'")


def snowflake_string(text: str) -> str:
    """Text as one Snowflake string constant. Backslash is an escape character there, unlike T-SQL."""
    return "'" + text.replace("\\", "\\\\").replace("'", "''") + "'"


def snowflake_string_value(literal: str) -> str:
    """The text of a constant written by snowflake_string."""
    return _SNOWFLAKE_ESCAPE.sub(lambda m: "'" if m.group() == "''" else "\\", literal[1:-1])


# FORMAT cultures whose output matches Snowflake's defaults.
INVARIANT_CULTURES = frozenset({"en-us", "en"})
# .NET numeric patterns and standard numeric codes, which have no TO_CHAR token mapping.
NUMERIC_FORMAT_PATTERN = re.compile(r"[#0,.%]+")
NUMERIC_FORMAT_CODES = frozenset({"N", "C", "P", "D"})

DATENAME_MONTH_FORMAT = "MMMM"
# DATENAME parts whose name is the number itself.
DATENAME_NUMERIC_PARTS = frozenset({"year", "day", "quarter", "dayofyear", "week", "hour", "minute", "second"})

# SQL Server's length for CHAR without one.
DEFAULT_CHAR_LENGTH = "30"
PRECISION_TYPES = frozenset({"decimal", "numeric"})
SIZED_TEXT_TYPES = frozenset({"varchar", "nvarchar"})
TYPE_NAME = re.compile(r"[a-z_][a-z0-9_]*")

DATEPART_ALIASES: Mapping[str, str] = MappingProxyType(
    {
        "yy": "year",
        "yyyy": "year",
        "year": "year",
        "qq": "quarter",
        "q": "quarter",
        "quarter": "quarter",
        "mm": "month",
        "m": "month",
        "month": "month",
        "dd": "day",
        "d": "day",
        "day": "day",
        "dy": "dayofyear",
        "y": "dayofyear",
        "dayofyear": "dayofyear",
        "wk": "week",
        "ww": "week",
        "week": "week",
        "dw": "dayofweek",
        "weekday": "dayofweek",
        "hh": "hour",
        "hour": "hour",
        "mi": "minute",
        "n": "minute",
        "minute": "minute",
        "ss": "second",
        "s": "second",
        "second": "second",
    }
)

SAME_NAME_FUNCS: Mapping[str, str] = MappingProxyType(
    {
        "LEFT": STR,
        "RIGHT": STR,
        "UPPER": STR,
        "LOWER": STR,
        "LTRIM": STR,
        "RTRIM": STR,
        "REPLACE": STR,
        "ABS": NUM,
        "ROUND": NUM,
        "FLOOR": NUM,
        "SIGN": NUM,
        "POWER": NUM,
        "SQRT": NUM,
        "YEAR": NUM,
        "MONTH": NUM,
        "DAY": NUM,
        "REVERSE": STR,
        "NULLIF": UNKNOWN,
        "COALESCE": UNKNOWN,
    }
)

KEYWORDS = frozenset(
    {
        "CASE",
        "WHEN",
        "THEN",
        "ELSE",
        "END",
        "AND",
        "OR",
        "NOT",
        "IN",
        "IS",
        "NULL",
        "LIKE",
        "BETWEEN",
        "AS",
        "CAST",
        "CONVERT",
    }
)

TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<str>N?'(?:[^']|'')*')
  | (?P<num>\d+\.\d*|\.\d+|\d+)
  | (?P<bracket>\[[^\]]+\])
  | (?P<ident>[A-Za-z_@#][A-Za-z0-9_@#$]*)
  | (?P<op><>|!=|>=|<=|\|\||[-+*/%=<>(),.])
""",
    re.X,
)


@dataclass
class Tok:
    kind: str
    value: str


def tokenize(expr: str) -> list[Tok]:
    pos, out = 0, []
    while pos < len(expr):
        m = TOKEN_RE.match(expr, pos)
        if not m:
            raise ValueError(f"Unexpected character {expr[pos]!r} at position {pos}")
        pos = m.end()
        kind = m.lastgroup
        assert kind is not None  # every TOKEN_RE alternative is a named group
        if kind == "ws":
            continue
        value = m.group(kind)
        if kind == "ident" and value.upper() in KEYWORDS:
            kind, value = "kw", value.upper()
        out.append(Tok(kind, value))
    return out


@dataclass
class Result:
    sql: str
    type: str


@dataclass
class Translation:
    sql: str | None  # None when the expression could not be translated
    type: str
    issues: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)  # source columns the expression reads


@dataclass
class QueryTranslation:
    sql: str
    issues: list[str] = field(default_factory=list)


# Kept under the translator's historical name; model.naming owns the one identifier quoter.
quote_ident = quote_identifier
