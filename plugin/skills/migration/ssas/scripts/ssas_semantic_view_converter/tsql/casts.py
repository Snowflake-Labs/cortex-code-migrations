"""CAST and CONVERT, including the month/day/year date rewrite."""

from __future__ import annotations

import re

from .rules import RuleBase
from .tokens import (
    CONVERT_STYLES,
    DATE,
    DEFAULT_CHAR_LENGTH,
    PRECISION_TYPES,
    SIZED_TEXT_TYPES,
    SQL_TYPES,
    STR,
    TYPE_NAME,
    UNKNOWN,
    Result,
    quote_ident,
)


class CastRules(RuleBase):
    def data_type(self) -> tuple[str, str, str | None]:
        """Parse a T-SQL type name with optional (n) or (p,s). Returns (sql_type, family, length)."""
        token = self.take()
        name = token.value.lower()
        if token.kind != "ident" or not TYPE_NAME.fullmatch(name):
            raise ValueError(f"{token.value!r} is not a T-SQL data type")
        args = []
        if self.is_("op", "("):
            self.take()
            while not self.is_("op", ")"):
                tok = self.take()
                if tok.kind in ("num", "ident"):
                    args.append(tok.value)
            self.take("op", ")")
        if name not in SQL_TYPES:
            self.issues.append(f"Unknown T-SQL data type '{name}' kept as-is")
            return name.upper(), UNKNOWN, None
        sf_type, family = SQL_TYPES[name]
        length = args[0] if args else None
        if name in PRECISION_TYPES and args:
            sf_type = f"NUMBER({','.join(args)})"
        elif name in SIZED_TEXT_TYPES and args and args[0].lower() != "max":
            sf_type = f"VARCHAR({args[0]})"
        return sf_type, family, length

    _MDY_PARTS = re.compile(
        r"CONVERT\(CHAR\(\d+\),(?P<m>[^,()]+)\)(?P<lits>(?:\+'[^']*')+)\+CONVERT\(CHAR\(\d+\),(?P<y>[^,()]+)\)$", re.I
    )

    def _mdy_date_from_parts(self, start: int, end: int) -> Result | None:
        """Rewrite CAST(CONVERT(CHAR,m) + '/d/' + CONVERT(CHAR,y) AS DATE) as DATE_FROM_PARTS.

        The literals between the month and year may be split ('/ ' + '1/'); after removing
        spaces they must spell /d/. The text form only parses when the session reads
        month/day/year, which is SQL Server's us_english default; numeric parts have no such
        dependency.
        """
        flat = "".join(t.value for t in self.toks[start:end]).replace("[", "").replace("]", "")
        m = self._MDY_PARTS.match(flat)
        if not m:
            return None
        literal = "".join(re.findall(r"'([^']*)'", m.group("lits"))).replace(" ", "")
        day = re.fullmatch(r"/(\d{1,2})/", literal)
        if not day:
            return None

        def col(raw: str) -> str:
            self.dependencies.add(raw)
            mapped = self.column_names.get(raw.lower(), raw)
            return mapped if mapped.startswith('"') else quote_ident(mapped)

        self.issues.append(
            "Text-to-date rewritten as DATE_FROM_PARTS assuming month/day/year order (SQL Server us_english default)"
        )
        return Result(f"DATE_FROM_PARTS({col(m.group('y'))}, {col(m.group('m'))}, {int(day.group(1))})", DATE)

    def cast_expr(self) -> Result:
        self.take("kw", "CAST")
        self.take("op", "(")
        start = self.i
        value = self.or_expr()
        end = self.i
        self.take("kw", "AS")
        sf_type, family, length = self.data_type()
        self.take("op", ")")
        if sf_type == "DATE" and value.type == STR:
            rewritten = self._mdy_date_from_parts(start, end)
            if rewritten is not None:
                return rewritten
        return self.emit_conversion(value, sf_type, family, length, style=None)

    def convert_expr(self) -> Result:
        self.take("kw", "CONVERT")
        self.take("op", "(")
        sf_type, family, length = self.data_type()
        self.take("op", ",")
        value = self.or_expr()
        style = None
        if self.is_("op", ","):
            self.take()
            style = self.take("num").value
        self.take("op", ")")
        return self.emit_conversion(value, sf_type, family, length, style)

    def emit_conversion(
        self, value: Result, sf_type: str, family: str, length: str | None, style: str | None
    ) -> Result:
        if family == STR and value.type == DATE:
            if style is None:
                self.issues.append(
                    f"Date converted to text without a style; SQL Server's default format differs from Snowflake's: {value.sql}"
                )
                return Result(f"TO_CHAR({value.sql})", STR)
            fmt = CONVERT_STYLES.get(style)
            if fmt is None:
                self.issues.append(f"CONVERT style {style} is not mapped; review {value.sql}")
                return Result(f"TO_CHAR({value.sql})", STR)
            return Result(f"TO_CHAR({value.sql}, '{fmt}')", STR)
        if sf_type == "CHAR":
            # CHAR(n) pads with spaces (and truncates) in SQL Server; RPAD reproduces both.
            n = length or DEFAULT_CHAR_LENGTH
            text = value.sql if value.type == STR else f"CAST({value.sql} AS VARCHAR)"
            return Result(f"RPAD({text}, {n}, ' ')", STR)
        if family == DATE and value.type == STR:
            self.issues.append(
                f"Text converted to a date relies on SQL Server's string parsing; verify the format is accepted by Snowflake: {value.sql}"
            )
        return Result(f"CAST({value.sql} AS {sf_type})", family)

    def args(self) -> list[Result]:
        self.take("op", "(")
        out = []
        if not self.is_("op", ")"):
            out.append(self.or_expr())
            while self.is_("op", ","):
                self.take()
                out.append(self.or_expr())
        self.take("op", ")")
        return out
