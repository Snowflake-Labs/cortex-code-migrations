"""The identity of a schema or database name, as the producer's ProducerTargetKeys compares it.

Oracle rules: an unquoted name folds to upper case, a double-quoted one keeps its exact case, so
`"lower"` and `"LOWER"` are two schemas while `"LOWER"` and `lower` are one.
Inside a quoted name a doubled `""` is an escaped `"`: `"team""north"` is the stored name team"north, the
identity; a SQL spelling re-escapes it.
"""
from __future__ import annotations


def identifier_identity(name: str | None) -> str:
    """Return the comparison key of *name*: quoted names exact, `""` unescaped; unquoted upper-cased; '' when unstated."""
    trimmed = (name or "").strip()
    if len(trimmed) >= 2 and trimmed[0] == trimmed[-1] == '"':
        return trimmed[1:-1].replace('""', '"')
    return trimmed.upper()
