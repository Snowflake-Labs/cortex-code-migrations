#!/usr/bin/env python3
# Copyright 2026 Snowflake Inc.
# SPDX-License-Identifier: Apache-2.0
"""Disposition classes and duplicate hashes for Stage-0 residual markers.

Every residual ``!!!RESOLVE EWI!!!`` marker gets:

* ``class``      who can resolve it: agent_fixable, converter_owned,
                 needs_binding, informational, or unknown (code not in the table)
* ``pattern``    a deterministic sub-pattern (task type for SSIS0004, else the code)
* ``block_hash`` exact-duplicate key (whitespace-normalised marker text)
* ``shape_hash`` near-duplicate key (names, numbers and quoted text removed)

The table is a first-pass classification taken from the per-code docs in
``platforms/ssis/ewi``. Nothing here rewrites a file; it only labels.
"""
from __future__ import annotations

import re
from collections import Counter

AGENT_FIXABLE = "agent_fixable"
CONVERTER_OWNED = "converter_owned"
NEEDS_BINDING = "needs_binding"
INFORMATIONAL = "informational"
UNKNOWN = "unknown"

# Highest priority first: used to pick one class for an element that has several.
CLASS_PRIORITY = (NEEDS_BINDING, CONVERTER_OWNED, AGENT_FIXABLE, INFORMATIONAL, UNKNOWN)
ACTIONABLE_CLASSES = frozenset({AGENT_FIXABLE, CONVERTER_OWNED, NEEDS_BINDING})

# Codes shared by every platform (T-SQL / generic converter issues in procs).
_COMMON: dict[str, str] = {
    code: AGENT_FIXABLE
    for code in (
        "SSC-EWI-0003",
        "SSC-EWI-0006",
        "SSC-EWI-0013",
        "SSC-EWI-0021",
        "SSC-EWI-0031",
        "SSC-EWI-0040",
        "SSC-EWI-0058",
        "SSC-EWI-0073",
        "SSC-EWI-0110",
        "SSC-EWI-0130",
        "SSC-EWI-TS0085",
        "SSC-EWI-TS0100",
        "SSC-EWI-TS0121",
    )
}

_SSIS: dict[str, str] = {
    "SSC-EWI-SSIS0001": AGENT_FIXABLE,  # unsupported component: agent writes the stub body
    "SSC-EWI-SSIS0002": AGENT_FIXABLE,
    "SSC-EWI-SSIS0004": AGENT_FIXABLE,  # Script Task: never skipped (orchestration-fixer)
    "SSC-EWI-SSIS0005": AGENT_FIXABLE,
    "SSC-EWI-SSIS0007": AGENT_FIXABLE,
    "SSC-EWI-SSIS0008": AGENT_FIXABLE,
    "SSC-EWI-SSIS0011": AGENT_FIXABLE,
    "SSC-EWI-SSIS0013": AGENT_FIXABLE,
    "SSC-EWI-SSIS0016": AGENT_FIXABLE,
    "SSC-EWI-SSIS0028": AGENT_FIXABLE,
    "SSC-EWI-SSIS0032": AGENT_FIXABLE,
    "SSC-EWI-SSIS0036": AGENT_FIXABLE,
    "SSC-EWI-SSIS0044": AGENT_FIXABLE,
    "SSC-EWI-SSIS0046": CONVERTER_OWNED,  # System:: variables; the converter, not the agent, should emit these
    "SSC-EWI-SSIS0049": AGENT_FIXABLE,
    "SSC-EWI-SSIS0050": NEEDS_BINDING,  # unbound `?` parameter
    "SSC-EWI-SSIS0051": AGENT_FIXABLE,  # needs-user only when no layout exists
    "SSC-EWI-SSIS0053": AGENT_FIXABLE,
    "SSC-EWI-SSIS0054": AGENT_FIXABLE,  # no per-code doc; marker text says handle invalid values
}

PLATFORM_TABLES: dict[str, dict[str, str]] = {"ssis": _SSIS}


def classify_code(code: str, platform: str = "ssis") -> str:
    """Class for one code. FDM and PRF codes are informational by definition."""
    table = PLATFORM_TABLES.get(platform, {})
    if code in table:
        return table[code]
    if code in _COMMON:
        return _COMMON[code]
    if code.startswith(("SSC-FDM-", "SSC-PRF-")):
        return INFORMATIONAL
    return UNKNOWN


def primary_class(classes) -> str:
    """Most severe class among ``classes`` (see CLASS_PRIORITY)."""
    present = set(classes)
    for cls in CLASS_PRIORITY:
        if cls in present:
            return cls
    return UNKNOWN


def classify_codes(codes: list[str], platform: str = "ssis") -> str:
    """One class for a marker that carries several codes.

    Actionable codes win over informational ones, so a marker that mixes a
    hard EWI with an FDM note keeps the EWI's class.
    """
    return primary_class(classify_code(c, platform) for c in codes)


def hard_codes(platform: str = "ssis") -> frozenset[str]:
    """Codes whose marker needs real work (agent, converter or binding)."""
    table = PLATFORM_TABLES.get(platform, {})
    return frozenset(c for c, cls in {**_COMMON, **table}.items() if cls in ACTIONABLE_CLASSES)


def reason_for(codes: list[str], platform: str = "ssis") -> str:
    """Receipt ``reason``: hard_ewi, informational, or unknown (unlisted code)."""
    cls = classify_codes(codes, platform)
    if cls in ACTIONABLE_CLASSES:
        return "hard_ewi"
    if cls == INFORMATIONAL:
        return "informational"
    return "unknown"


_ELEMENT_RE = re.compile(r"CONTROL FLOW ELEMENT\s+(.+?)\s+CANNOT BE CONVERTED", re.I | re.S)


def _ssis0004_pattern(marker: str) -> str:
    m = _ELEMENT_RE.search(marker)
    if not m:
        return "ssis0004"
    element = m.group(1).strip().strip("'\"").split(" - ")[0].strip()
    element = re.sub(r"^microsoft\.", "", element, flags=re.I)
    token = re.sub(r"[^a-z0-9]+", "_", element.lower()).strip("_")
    return f"ssis0004:{token}" if token else "ssis0004"


def pattern_for(codes: list[str], marker: str) -> str:
    """Deterministic sub-pattern for a marker (first code decides)."""
    if not codes or codes[0] == "UNKNOWN":
        return "unknown"
    first = codes[0]
    if first == "SSC-EWI-SSIS0004":
        return _ssis0004_pattern(marker)
    return re.sub(r"^SSC-(?:EWI|FDM|PRF)-", "", first).lower()


_WS_RE = re.compile(r"\s+")
_QUOTED_RE = re.compile(r"'[^']*'|\"[^\"]*\"")
_VAR_RE = re.compile(r"\b\w+::\w+\b")
_NUM_RE = re.compile(r"\b\d+\b")


def _digest(text: str) -> str:
    import hashlib  # lazy: early-exit units never hash, so they should not pay for the import

    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def block_hash(marker: str) -> str:
    """Exact-duplicate key: marker text with whitespace collapsed."""
    return _digest(_WS_RE.sub(" ", marker.strip()))


def shape_hash(marker: str) -> str:
    """Near-duplicate key: same marker with names, numbers and quoted text removed."""
    text = _QUOTED_RE.sub("'?'", marker)
    text = _VAR_RE.sub("VAR", text)
    text = _NUM_RE.sub("#", text)
    return _digest(_WS_RE.sub(" ", text.strip()).lower())


def annotate_entry(entry: dict, platform: str = "ssis") -> dict:
    """Add class, pattern, block_hash, shape_hash to one residual entry (in place)."""
    codes = entry.get("codes") or []
    marker = entry.get("marker") or ""
    entry["class"] = classify_codes(codes, platform)
    entry["pattern"] = pattern_for(codes, marker)
    entry["block_hash"] = block_hash(marker)
    entry["shape_hash"] = shape_hash(marker)
    return entry


def entry_class(entry: dict, platform: str = "ssis") -> str:
    """Class of an entry; computed from codes for receipts written before classes were recorded."""
    return entry.get("class") or classify_codes(entry.get("codes") or [], platform)


def summarize(residual: list[dict]) -> dict:
    """Receipt ``summary``: counts by code and class, plus repeated shapes."""
    by_code: Counter[str] = Counter()
    by_class: Counter[str] = Counter()
    shapes: Counter[str] = Counter()
    shape_code: dict[str, str] = {}
    for e in residual:
        for code in e.get("codes") or []:
            by_code[code] += 1
        by_class[entry_class(e)] += 1
        sh = e.get("shape_hash")
        if sh:
            shapes[sh] += 1
            shape_code.setdefault(sh, (e.get("codes") or ["UNKNOWN"])[0])
    duplicates = [
        {"shape_hash": sh, "code": shape_code[sh], "count": n}
        for sh, n in shapes.most_common()
        if n > 1
    ]
    return {
        "by_code": dict(by_code),
        "by_class": dict(by_class),
        "duplicate_shapes": duplicates,
    }


def dbt_residual(residual: list[dict], dbt_project_rels: list[str]) -> dict[str, dict]:
    """Residual markers per dbt project. Keys are unit-relative project paths.

    A file belongs to the deepest project whose path is a prefix of it, so a
    nested project does not double count. Projects with no markers are omitted.
    """
    projects = sorted(
        {p.replace("\\", "/").strip("/") or "." for p in dbt_project_rels},
        key=lambda p: -len(p),
    )
    out: dict[str, dict] = {}
    for e in residual:
        rel = str(e.get("file", "")).replace("\\", "/")
        for proj in projects:
            if proj == "." or rel == proj or rel.startswith(proj + "/"):
                slot = out.setdefault(proj, {"markers": 0, "files": set(), "codes": Counter(), "classes": Counter()})
                slot["markers"] += 1
                slot["files"].add(rel)
                slot["codes"].update(e.get("codes") or [])
                slot["classes"][entry_class(e)] += 1
                break
    return {
        proj: {
            "markers": s["markers"],
            "files": sorted(s["files"]),
            "codes": dict(s["codes"]),
            "classes": dict(s["classes"]),
        }
        for proj, s in out.items()
    }
