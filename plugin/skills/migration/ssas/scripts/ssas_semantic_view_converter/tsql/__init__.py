"""T-SQL scalar expressions and named queries, translated to Snowflake SQL."""

from __future__ import annotations

from .parser import column_dependencies, single_query, translate, translate_query
from .tokens import XS_TYPES, quote_ident

__all__ = ["XS_TYPES", "column_dependencies", "quote_ident", "single_query", "translate", "translate_query"]
