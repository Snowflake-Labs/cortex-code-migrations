"""The parser state every grammar mixin reads, typed for static checking only."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from .tokens import Result, Tok


class ParserProtocol(Protocol):
    """Token cursor, column metadata and the cross-mixin rules the grammar calls on itself."""

    toks: list[Tok]
    i: int
    column_types: dict[str, str]
    column_names: dict[str, str]
    issues: list[str]
    dependencies: set[str]

    def peek(self, offset: int = 0) -> Tok | None: ...
    def is_(self, kind: str, value: str | None = None, offset: int = 0) -> bool: ...
    def peek_value(self, kind: str) -> str | None: ...
    def take(self, kind: str | None = None, value: str | None = None) -> Tok: ...
    def or_expr(self) -> Result: ...
    def function_call(self) -> Result: ...
    def cast_expr(self) -> Result: ...
    def convert_expr(self) -> Result: ...
    def args(self) -> list[Result]: ...
    def format_function(self, a: list[Result]) -> Result: ...


if TYPE_CHECKING:
    RuleBase = ParserProtocol
else:
    RuleBase = object
