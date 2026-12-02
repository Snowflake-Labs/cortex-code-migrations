"""Source DataItem string semantics at the member boundary: trimming, captions and case-merged expressions.

SSAS returns every member name as text. A caption whose source is not a string column is rendered here
the way SSAS renders it, while joins and sorting keep the native key (see references/semantics/member-captions.md).
"""

from __future__ import annotations

from ..model.cube import MemberDataItem

# SSAS renders a member name from the relational type of its source column, not its DataItem type.
_SQL_CLASSES = {
    **dict.fromkeys(["bigint", "int", "integer", "smallint", "tinyint"], "integer"),
    **dict.fromkeys(["decimal", "numeric"], "numeric"),
    **dict.fromkeys(["money", "smallmoney"], "money"),
    **dict.fromkeys(["float", "real", "double", "double precision"], "float"),
    **dict.fromkeys(["datetime", "datetime2", "smalldatetime"], "datetime"),
    "date": "date",
}
# Without a source type the DSV type decides; xs:decimal cannot tell money from numeric and reads as numeric.
_XS_CLASSES = {
    **dict.fromkeys(
        ["int", "short", "long", "byte", "unsignedByte", "unsignedShort", "unsignedInt", "unsignedLong"], "integer"
    ),
    "decimal": "numeric",
    **dict.fromkeys(["double", "float"], "float"),
    "dateTime": "datetime",
    "date": "date",
}
_BLANK_NULLS = {"Automatic", "ZeroOrBlank"}
STRING_XS_TYPES = {"string", "char"}


def is_text_source(xs_type: str) -> bool:
    """SSAS trimming applies to string columns; an untyped binding keeps the DataItem's trimming."""
    return xs_type in STRING_XS_TYPES or not xs_type


def expression(column: str, item: MemberDataItem | None, source_is_text: bool = True) -> str:
    """The member's native value: SSAS trimming on a string column, the column itself otherwise."""
    mode = item.text_trimming if item and source_is_text else "None"
    functions = {"Right": "RTRIM", "Left": "LTRIM", "LeftRight": "TRIM"}
    if mode not in {"None", *functions}:
        raise ValueError(
            f"Unsupported member trimming mode {mode} on column {column}; supported modes are None, Left, Right, LeftRight"
        )
    return f"{functions[mode]}({column}, ' ')" if mode in functions else column


def caption_class(item: MemberDataItem | None, xs_type: str, sql_type: str | None = None) -> str | None:
    """How SSAS turns a non-string member value into its name; None keeps the source expression."""
    if item is None or xs_type in STRING_XS_TYPES:
        return None
    if sql_type:
        return _SQL_CLASSES.get(sql_type.strip().lower())
    return _XS_CLASSES.get(xs_type)


def caption_expression(column: str, item: MemberDataItem | None, xs_type: str, sql_type: str | None = None) -> str:
    """The member name as SSAS returns it: always text when SSAS would convert the value."""
    kind = caption_class(item, xs_type, sql_type)
    if kind is None or item is None:
        return expression(column, item, is_text_source(xs_type))
    render = {
        "integer": _integer_caption,
        "numeric": _numeric_caption,
        "money": _money_caption,
        "float": _float_caption,
        "datetime": _datetime_caption,
        "date": _date_caption,
    }
    return _null_caption(render[kind](column), item)


def is_converted_caption(item: MemberDataItem | None, xs_type: str, sql_type: str | None = None) -> bool:
    return caption_class(item, xs_type, sql_type) is not None


def guesses_money(item: MemberDataItem | None, xs_type: str, sql_type: str | None) -> bool:
    """An xs:decimal caption rendered by the numeric rule only because its source type is unknown."""
    return not sql_type and caption_class(item, xs_type) == "numeric"


# The renderings below are the only place each SSAS caption format lives. Formats were measured against a
# live SSAS instance (references/semantics/member-captions.md); explicit format strings avoid session settings.


def _integer_caption(column: str) -> str:
    return f"TO_VARCHAR({column})"


def _numeric_caption(column: str) -> str:
    """decimal/numeric(p,s): fixed scale with no leading zero ('17.50000', '.10000', '-.50000')."""
    return f"REGEXP_REPLACE(TO_VARCHAR({column}), '^(-?)0\\\\.', '\\\\1.')"


def _money_caption(column: str) -> str:
    """money/smallmoney: trailing zeros trimmed ('9993656.3', '1000000')."""
    return f"TO_VARCHAR({column}::FLOAT)"


def _float_caption(column: str) -> str:
    """float/real: not measured against SSAS yet; assumed to render like money."""
    return f"TO_VARCHAR({column}::FLOAT)"


def _datetime_caption(column: str) -> str:
    return f"TO_VARCHAR({column}, 'YYYY-MM-DD HH24:MI:SS.FF3')"


def _date_caption(column: str) -> str:
    return f"TO_VARCHAR({column}, 'YYYY-MM-DD')"


def _null_caption(rendered: str, item: MemberDataItem) -> str:
    """NullProcessing Automatic/ZeroOrBlank keeps a NULL row as a member with an empty name."""
    return f"COALESCE({rendered}, '')" if item.null_processing in _BLANK_NULLS else rendered


def merged_expression(column: str, item: MemberDataItem) -> str:
    """One spelling per case-insensitive member: the alphabetically first trimmed variant."""
    member = expression(column, item)
    return f"MIN({member}) OVER (PARTITION BY UPPER({member}))"
