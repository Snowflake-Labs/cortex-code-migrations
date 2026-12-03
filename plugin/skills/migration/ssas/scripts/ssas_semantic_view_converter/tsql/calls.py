"""T-SQL function names mapped onto Snowflake functions."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import MappingProxyType

from .rules import ParserProtocol, RuleBase
from .tokens import (
    DATE,
    DATENAME_MONTH_FORMAT,
    DATENAME_NUMERIC_PARTS,
    DATEPART_ALIASES,
    DOTNET_DATE_TOKENS,
    INVARIANT_CULTURES,
    NUM,
    NUMERIC_FORMAT_CODES,
    NUMERIC_FORMAT_PATTERN,
    SAME_NAME_FUNCS,
    SNOWFLAKE_STRING,
    STR,
    UNKNOWN,
    Result,
    snowflake_string,
    snowflake_string_value,
)

_DATE_PARTS = frozenset(DATEPART_ALIASES.values())
# Fewest arguments a translated function needs; fewer would index past its argument list.
_MIN_ARGS = {"LEN": 1, "ISNULL": 2, "IIF": 2, "EOMONTH": 1, "FORMAT": 2}
# The same for the date functions, counted after the leading date part.
_MIN_DATE_ARGS = {"DATENAME": 1, "DATEPART": 1, "DATEADD": 2, "DATEDIFF": 2}


def _require(name: str, count: int, minimum: int, *, after_part: bool = False) -> None:
    if count < minimum:
        where = " after the date part" if after_part else ""
        raise ValueError(f"{name} needs at least {minimum} argument(s){where} but got {count}")


class CallRules(RuleBase):
    def function_call(self) -> Result:
        name = self.take("ident").value.upper()
        if name in _MIN_DATE_ARGS:
            part, rest = _date_arguments(self)
            _require(name, len(rest), _MIN_DATE_ARGS[name], after_part=True)
            return self.date_function(name, part, rest)
        arguments = self.args()
        if name in _MIN_ARGS:
            _require(name, len(arguments), _MIN_ARGS[name])
        return _scalar_call(self, name, arguments)

    def date_function(self, name: str, part: str, rest: list[Result]) -> Result:
        sql = [x.sql for x in rest]
        if name == "DATENAME":
            d = sql[0]
            if part == "month":
                return Result(f"TO_CHAR({d}, '{DATENAME_MONTH_FORMAT}')", STR)
            if part in DATENAME_NUMERIC_PARTS:
                return Result(f"CAST(DATE_PART({part}, {d}) AS VARCHAR)", STR)
            if part == "dayofweek":
                self.issues.append(
                    f"DATENAME(weekday, ...) returns the full day name in SQL Server; DAYNAME returns the 3-letter abbreviation: {d}"
                )
                return Result(f"DAYNAME({d})", STR)
        if name == "DATEPART":
            if part == "dayofweek":
                self.issues.append(
                    "DATEPART(weekday) depends on SET DATEFIRST in SQL Server; verify the Snowflake WEEK_START setting"
                )
            return Result(f"DATE_PART({part}, {sql[0]})", NUM)
        if name == "DATEADD":
            return Result(f"DATEADD({part}, {sql[0]}, {sql[1]})", DATE)
        if name == "DATEDIFF":
            return Result(f"DATEDIFF({part}, {sql[0]}, {sql[1]})", NUM)
        self.issues.append(f"{name}({part}, ...) is not mapped")
        return Result(f"{name}({part}, {', '.join(sql)})", UNKNOWN)

    def format_function(self, a: list[Result]) -> Result:
        value, fmt = a[0], a[1].sql
        if len(a) == 3 and a[2].sql.strip("'").lower() not in INVARIANT_CULTURES:
            self.issues.append(f"FORMAT culture {a[2].sql} is ignored; output uses Snowflake defaults")
        if not SNOWFLAKE_STRING.fullmatch(fmt):
            self.issues.append(f"FORMAT with a non-literal pattern can't be translated: {fmt}")
            return Result(f"TO_CHAR({value.sql})", STR)
        pattern = snowflake_string_value(fmt)
        if value.type == NUM or NUMERIC_FORMAT_PATTERN.fullmatch(pattern) or pattern.upper() in NUMERIC_FORMAT_CODES:
            self.issues.append(f"Numeric FORMAT pattern '{pattern}' needs a manual TO_CHAR format")
            return Result(f"TO_CHAR({value.sql})", STR)
        return Result(f"TO_CHAR({value.sql}, {snowflake_string(_snowflake_date_format(pattern))})", STR)


def _snowflake_date_format(pattern: str) -> str:
    out, i = "", 0
    while i < len(pattern):
        for src, dst in DOTNET_DATE_TOKENS:
            if pattern.startswith(src, i):
                out += dst
                i += len(src)
                break
        else:
            out += pattern[i]
            i += 1
    return out


def _date_arguments(parser: ParserProtocol) -> tuple[str, list[Result]]:
    parser.take("op", "(")
    part_tok = parser.take()
    part = DATEPART_ALIASES.get(part_tok.value.lower().strip("'"), part_tok.value.lower())
    if part not in _DATE_PARTS:
        raise ValueError(f"{part_tok.value!r} is not a T-SQL date part")
    rest = []
    while parser.is_("op", ","):
        parser.take()
        rest.append(parser.or_expr())
    parser.take("op", ")")
    return part, rest


Rename = Callable[[list[Result], list[str]], Result]
Special = Callable[[ParserProtocol, list[Result], list[str]], Result | None]


def _isnull(parser: ParserProtocol, arguments: list[Result], sql: list[str]) -> Result:
    fallback = arguments[0].type if arguments[0].type != UNKNOWN else arguments[1].type
    return Result(f"COALESCE({', '.join(sql)})", fallback)


def _eomonth(parser: ParserProtocol, arguments: list[Result], sql: list[str]) -> Result:
    if len(arguments) == 2:
        return Result(f"LAST_DAY(DATEADD(month, {sql[1]}, {sql[0]}))", DATE)
    return Result(f"LAST_DAY({sql[0]})", DATE)


def _format(parser: ParserProtocol, arguments: list[Result], sql: list[str]) -> Result:
    return parser.format_function(arguments)


def _round(parser: ParserProtocol, arguments: list[Result], sql: list[str]) -> Result | None:
    if len(arguments) != 3:
        return None
    parser.issues.append(
        f"ROUND with a third argument (truncation in SQL Server) translated to TRUNCATE: ROUND({', '.join(sql)})"
    )
    return Result(f"TRUNCATE({sql[0]}, {sql[1]})", NUM)


# Functions that need the parser (issues, other rules) or decide from the argument count; None falls through.
SPECIAL_FUNCTIONS: Mapping[str, Special] = MappingProxyType(
    {"ISNULL": _isnull, "EOMONTH": _eomonth, "FORMAT": _format, "ROUND": _round}
)

# Functions that map to one Snowflake call over the translated arguments.
RENAMED_FUNCTIONS: Mapping[str, Rename] = MappingProxyType(
    {
        "LEN": lambda arguments, sql: Result(f"LENGTH(RTRIM({sql[0]}))", NUM),
        "SUBSTRING": lambda arguments, sql: Result(f"SUBSTR({', '.join(sql)})", STR),
        "GETDATE": lambda arguments, sql: Result("CURRENT_TIMESTAMP()", DATE),
        "SYSDATETIME": lambda arguments, sql: Result("CURRENT_TIMESTAMP()", DATE),
        "IIF": lambda arguments, sql: Result(f"IFF({', '.join(sql)})", arguments[1].type),
        "CEILING": lambda arguments, sql: Result(f"CEIL({', '.join(sql)})", NUM),
        "REPLICATE": lambda arguments, sql: Result(f"REPEAT({', '.join(sql)})", STR),
        "CHARINDEX": lambda arguments, sql: Result(f"CHARINDEX({', '.join(sql)})", NUM),
    }
)


def _scalar_call(parser: ParserProtocol, name: str, arguments: list[Result]) -> Result:
    sql = [item.sql for item in arguments]
    special = SPECIAL_FUNCTIONS.get(name)
    if special is not None and (result := special(parser, arguments, sql)) is not None:
        return result
    rename = RENAMED_FUNCTIONS.get(name)
    if rename is not None:
        return rename(arguments, sql)
    return _known_or_kept(parser, name, arguments, sql)


def _known_or_kept(parser: ParserProtocol, name: str, arguments: list[Result], sql: list[str]) -> Result:
    if name in SAME_NAME_FUNCS:
        out_type = SAME_NAME_FUNCS[name]
        if out_type == UNKNOWN:
            out_type = next((item.type for item in arguments if item.type != UNKNOWN), UNKNOWN)
        return Result(f"{name}({', '.join(sql)})", out_type)
    parser.issues.append(
        f"Function {name}(...) has no known Snowflake mapping and was kept as-is; deployment fails unless "
        "Snowflake defines it. Replace it in the source expression or add the mapping to tsql/calls.py or tsql/tokens.py"
    )
    return Result(f"{name}({', '.join(sql)})", UNKNOWN)
