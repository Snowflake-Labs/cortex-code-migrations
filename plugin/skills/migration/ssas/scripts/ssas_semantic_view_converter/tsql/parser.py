"""Recursive-descent parser and the public translation entry points."""

from __future__ import annotations

import re

from .calls import CallRules
from .casts import CastRules
from .expressions import ExpressionRules
from .tokens import (
    UNKNOWN,
    QueryTranslation,
    Result,
    Tok,
    Translation,
    quote_ident,
    snowflake_string,
    tokenize,
    tsql_string_value,
)


class _Parser(CallRules, CastRules, ExpressionRules):
    """Recursive-descent parser that emits Snowflake SQL while it parses."""

    def __init__(self, tokens: list[Tok], column_types: dict[str, str], column_names: dict[str, str]):
        self.toks = tokens
        self.i = 0
        self.column_types = {k.lower(): v for k, v in column_types.items()}
        self.column_names = {k.lower(): v for k, v in column_names.items()}
        self.issues: list[str] = []
        self.dependencies: set = set()

    # -- token helpers -------------------------------------------------------
    def peek(self, offset: int = 0) -> Tok | None:
        j = self.i + offset
        return self.toks[j] if j < len(self.toks) else None

    def is_(self, kind: str, value: str | None = None, offset: int = 0) -> bool:
        t = self.peek(offset)
        return t is not None and t.kind == kind and (value is None or t.value.upper() == value.upper())

    def peek_value(self, kind: str) -> str | None:
        """Value of the next token when it is of ``kind``, else None."""
        t = self.peek()
        return t.value if t is not None and t.kind == kind else None

    def take(self, kind: str | None = None, value: str | None = None) -> Tok:
        t = self.peek()
        if t is None or (kind and t.kind != kind) or (value and t.value.upper() != value.upper()):
            raise ValueError(f"Expected {value or kind}, found {t.value if t else 'end of expression'}")
        self.i += 1
        return t

    # -- grammar -------------------------------------------------------------
    def parse(self) -> Result:
        r = self.or_expr()
        extra = self.peek()
        if extra is not None:
            raise ValueError(f"Unexpected token {extra.value!r}")
        return r


def translate(expr: str, column_types: dict[str, str], column_names: dict[str, str] | None = None) -> Translation:
    """Translate one T-SQL scalar expression.

    column_types maps column name -> type family (string/number/date/boolean).
    column_names optionally maps a source column name to the name it should be emitted as.
    An expression that cannot be translated safely has sql None, so the caller leaves it out.
    """
    try:
        parser = _Parser(tokenize(expr), column_types, column_names or {})
        result = parser.parse()
    except ValueError as e:
        return Translation(sql=None, type=UNKNOWN, issues=[f"Could not translate expression ({e})"])
    return Translation(
        sql=result.sql, type=result.type, issues=parser.issues, dependencies=sorted(parser.dependencies, key=str.lower)
    )


def column_dependencies(expr: str) -> list[str]:
    """Source columns an expression reads, so computed columns can be ordered. Empty if it cannot be parsed."""
    return translate(expr, {}).dependencies


def translate_query(sql: str, table_map: dict[str, str]) -> QueryTranslation:
    """Best-effort translation of a DSV named query.

    Table names after FROM/JOIN are replaced with their Snowflake names and keep the
    original name as an alias, so qualified references such as DimUwBranch.* or
    DimUwBranch.Col still resolve. A named query can be any T-SQL statement, so the
    result is always flagged for review.
    """
    issues = ["Named query translated with table-name substitution only; review the SQL"]
    names = "|".join(re.escape(n) for n in sorted(table_map, key=len, reverse=True))
    pattern = re.compile(
        rf"\b(FROM|JOIN)(\s+)(?:\[?dbo\]?\.)?\[?({names})\]?(?![\w\[])(\s+(?:AS\s+)?(?!(?:WHERE|INNER|LEFT|RIGHT|FULL|CROSS|JOIN|ON|GROUP|ORDER|UNION|HAVING)\b)[A-Za-z_]\w*)?",
        re.I,
    )

    def sub(m):
        original = next(k for k in table_map if k.lower() == m.group(3).lower())
        alias = m.group(4) if m.group(4) else f" AS {original}"
        return f"{m.group(1)}{m.group(2)}{table_map[original]}{alias}"

    code, literals = _mask_literals(sql.strip())
    out = pattern.sub(sub, code) if names else code
    out = re.sub(r"\[((?:[^\]]|\]\])+)\]", lambda m: quote_ident(m.group(1).replace("]]", "]")), out)
    out = _MASK.sub(lambda m: literals[int(m.group(1))], out)
    if re.search(r"\bTOP\s+\d+|\bWITH\s*\(\s*NOLOCK|\bISNULL\s*\(|\bGETDATE\s*\(", out, re.I):
        issues.append("Named query uses T-SQL-only syntax (TOP/NOLOCK/ISNULL/GETDATE); translate manually")
    return QueryTranslation(sql=out, issues=issues)


# T-SQL strings, double-quoted identifiers and comments, which the rewrites above must not touch.
_LITERAL = re.compile(r"(?<!\w)N?'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|--[^\n]*|/\*.*?\*/", re.S)
_MASK = re.compile("\x00(\\d+)\x00")


def _mask_literals(sql: str) -> tuple[str, list[str]]:
    """The query with each literal replaced by a placeholder, and the Snowflake text of each one.

    A T-SQL string is re-emitted as a Snowflake string, where a backslash is an escape character.
    """
    literals: list[str] = []
    if "\x00" in sql:
        raise ValueError("holds a NUL character")

    def keep(m: re.Match[str]) -> str:
        text = m.group()
        literals.append(snowflake_string(tsql_string_value(text)) if text[0] in "N'" else text)
        return f"\x00{len(literals) - 1}\x00"

    return _LITERAL.sub(keep, sql), literals


# Ends a -- or // comment. Wider than Snowflake's own set, so a comment never hides text Snowflake runs.
_LINE_END = re.compile("[\n\r\x0b\x0c\x85\u2028\u2029]")


def single_query(sql: str) -> str:
    """The named query as the body of one view, or ValueError if it is not exactly one SELECT or WITH query.

    SSAS runs a named query as a subquery, so a working cube never holds a second statement.
    Strings, quoted identifiers and comments are skipped as Snowflake reads them; text it might
    read differently ($$ strings, an unclosed quote or comment) is refused. A trailing line
    comment gets a newline, so it cannot swallow the semicolon that ends the view.
    """
    body = sql.strip()
    if body.endswith(";"):
        body = body[:-1].rstrip()
    code, ends_in_line_comment = _code_outside_literals(body)
    if ";" in code:
        raise ValueError("holds more than one statement")
    if not re.match(r"[\s(]*(SELECT|WITH)\b", code, re.I):
        raise ValueError("is not a SELECT or WITH query")
    return body + "\n" if ends_in_line_comment else body


def _code_outside_literals(sql: str) -> tuple[str, bool]:
    """The text with strings, quoted identifiers and comments blanked, and whether it ends in a line comment."""
    if "$$" in sql:
        raise ValueError("uses a $$ string")
    out, i, n = [], 0, len(sql)
    while i < n:
        c, pair = sql[i], sql[i : i + 2]
        if c in "'\"":
            i = _skip_quoted(sql, i)
            out.append(" ")
        elif pair in ("--", "//"):
            line_end = _LINE_END.search(sql, i)
            if line_end is None:
                return "".join(out), True
            out.append(" ")
            i = line_end.start()
        elif pair == "/*":
            close = sql.find("*/", i + 2)
            if close == -1:
                raise ValueError("has an unclosed /* comment")
            out.append(" ")
            i = close + 2
        else:
            out.append(c)
            i += 1
    return "".join(out), False


def _skip_quoted(sql: str, start: int) -> int:
    """Index after the quoted run at start: '' and \\ escape in a string, "" in an identifier."""
    quote, i = sql[start], start + 1
    while i < len(sql):
        c = sql[i]
        if quote == "'" and c == "\\":
            i += 2
        elif c == quote and sql[i + 1 : i + 2] == quote:
            i += 2
        elif c == quote:
            return i + 1
        else:
            i += 1
    raise ValueError(f"has an unclosed {quote} quote")
