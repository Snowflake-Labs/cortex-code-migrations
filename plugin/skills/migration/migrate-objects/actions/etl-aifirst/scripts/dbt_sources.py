"""Read the `sources:` declarations of a dbt properties file (`models/sources.yml`).

The scripts have no runtime dependency, so PyYAML is used when it can be imported (dbt's own
environment has it) and otherwise a reader of the block YAML a sources file is written in: block
mappings and sequences by indentation, plain, single- and double-quoted scalars, `#` comments.
Anything outside that (flow collections, anchors, multi-line scalars, tabs) makes the fallback
return None, so a caller treats the file's schemas as unknown rather than reading a wrong one.
"""

from __future__ import annotations

import re
from pathlib import Path

_DOUBLE_ESCAPES = {"\\": "\\", '"': '"', "/": "/", "n": "\n", "t": "\t", "r": "\r", "0": "\0", " ": " "}
_KEY = re.compile(r"^(?P<key>[^\s#'\"{}\[\]&*!|>%@`,?:-][^:#]*?|'(?:[^']|'')*'|\"(?:[^\"\\]|\\.)*\")\s*:(?:\s+|$)")


class _Unsupported(ValueError):
    """YAML the fallback reader does not read."""


def load_sources(path: Path | str) -> list[dict] | None:
    """The file's `sources` list (each a dict), [] when it declares none, None when it cannot be read."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        import yaml  # noqa: PLC0415 - optional: the fallback below reads the same files
    except ImportError:
        try:
            doc = _parse(text)
        except _Unsupported:
            return None
    else:
        try:
            doc = yaml.safe_load(text)
        except yaml.YAMLError:
            return None
    sources = doc.get("sources") if isinstance(doc, dict) else None
    if sources is None:
        return []
    return [s for s in sources if isinstance(s, dict)] if isinstance(sources, list) else None


def _scalar(token: str):
    token = token.strip()
    if token.startswith("'"):
        if not token.endswith("'") or len(token) < 2:
            raise _Unsupported(token)
        return token[1:-1].replace("''", "'")
    if token.startswith('"'):
        if not token.endswith('"') or len(token) < 2:
            raise _Unsupported(token)
        body, out, i = token[1:-1], [], 0
        while i < len(body):
            if body[i] == "\\":
                if i + 1 >= len(body) or body[i + 1] not in _DOUBLE_ESCAPES:
                    raise _Unsupported(token)
                out.append(_DOUBLE_ESCAPES[body[i + 1]])
                i += 2
            else:
                out.append(body[i])
                i += 1
        return "".join(out)
    if not token or token[0] in "[{&*!|>%@`" or token in ("~", "null", "Null", "NULL"):
        if token[:1] in ("[", "{", "&", "*", "!", "|", ">", "%", "@", "`"):
            raise _Unsupported(token)
        return None
    if token in ("true", "True", "TRUE", "false", "False", "FALSE"):
        return token.lower() == "true"
    if re.fullmatch(r"[-+]?\d+", token):
        return int(token)
    return token


def _strip_comment(rest: str) -> str:
    """The value text before a ` #` comment, honouring quotes."""
    quote, skip = None, False
    for i, ch in enumerate(rest):
        if skip:
            skip = False
        elif quote:
            if (ch == "\\" and quote == '"') or (ch == quote == "'" and rest[i + 1:i + 2] == "'"):
                skip = True
            elif ch == quote:
                quote = None
        elif ch in "'\"" and (i == 0 or rest[i - 1].isspace()):
            quote = ch
        elif ch == "#" and (i == 0 or rest[i - 1].isspace()):
            return rest[:i]
    if quote:
        raise _Unsupported(rest)
    return rest


def _lines(text: str) -> list[tuple[int, str]]:
    out = []
    for raw in text.splitlines():
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise _Unsupported("tab indentation")
        body = _strip_comment(raw).rstrip()
        if body.strip() in ("", "---", "..."):
            continue
        out.append((len(body) - len(body.lstrip(" ")), body.strip()))
    return out


def _parse(text: str):
    lines = _lines(text)
    value, end = _block(lines, 0, lines[0][0] if lines else 0)
    if end != len(lines):
        raise _Unsupported("trailing content")
    return value


def _block(lines, i, indent):
    if i >= len(lines):
        return None, i
    if lines[i][1].startswith("- ") or lines[i][1] == "-":
        return _sequence(lines, i, indent)
    return _mapping(lines, i, indent)


def _mapping(lines, i, indent, first: str | None = None):
    out: dict = {}
    while i < len(lines) or first is not None:
        if first is not None:
            content, first = first, None
        else:
            col, content = lines[i]
            if col < indent:
                break
            if col > indent or content.startswith("-"):
                raise _Unsupported(content)
            i += 1
        match = _KEY.match(content + (" " if content.endswith(":") else ""))
        if not match:
            raise _Unsupported(content)
        key = _scalar(match.group("key"))
        rest = content[match.end():].strip()
        if rest:
            out[key] = _scalar(rest)
        elif i < len(lines) and (lines[i][0] > indent or (lines[i][0] == indent and lines[i][1].startswith("- "))):
            out[key], i = _block(lines, i, lines[i][0])
        else:
            out[key] = None
    return out, i


def _sequence(lines, i, indent):
    out = []
    while i < len(lines):
        col, content = lines[i]
        if col < indent:
            break
        if col > indent or not (content.startswith("- ") or content == "-"):
            raise _Unsupported(content)
        i += 1
        item = content[1:].strip()
        if not item:
            value, i = _block(lines, i, lines[i][0]) if i < len(lines) and lines[i][0] > indent else (None, i)
        elif _KEY.match(item + (" " if item.endswith(":") else "")):
            value, i = _mapping(lines, i, indent + 2, first=item)
        else:
            value = _scalar(item)
        out.append(value)
    return out, i
