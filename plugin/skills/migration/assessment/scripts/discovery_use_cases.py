"""The agentic discovery's use cases, in the shape the report already renders.

``candidates.json``, ``built.json`` (the use cases the agent defined; optional) and
``review.json`` (``artifacts/assessment/use-cases/``) become one ``{"useCases": [...]}`` dict, the shape ``business_use_cases_report``
renders. The Rust server does the same mapping for the dashboard
(``use_cases_view.rs``); keep the two in step.
"""

from __future__ import annotations

import json
from pathlib import Path

USE_CASES_DIR = Path("artifacts") / "assessment" / "use-cases"
CANDIDATES_FILE = "candidates.json"
BUILT_FILE = "built.json"
REVIEW_FILE = "review.json"
DEFINED = "defined"
SUPPORTED_SCHEMA = 1


def _read_object(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _usable(data: dict | None) -> bool:
    return bool(data) and data.get("schemaVersion") == SUPPORTED_SCHEMA


SUBSTANTIAL_ENDINGS = 5


def _substantial(candidate: dict) -> bool:
    """A report, or a candidate with 5 or more endings. Fewer is a table and its loader, not a use case."""
    if candidate.get("type") == DEFINED:
        return False
    counts = (candidate.get("features") or {}).get("counts") or {}
    return candidate.get("type") == "report" or _count(counts.get("endings")) >= SUBSTANTIAL_ENDINGS


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


REPORT_KIND = "custom"


def _report_count(candidate: dict, units: dict) -> int:
    """The BI reports a use case reads or ends in: its units the discovery marks as a report."""
    ids = set(candidate.get("definingUnitIds") or [])
    for key in ("memberIds", "processIds", "hubIds"):
        ids.update(candidate.get(key) or [])
    for stage in candidate.get("stages") or []:
        ids.update(stage.get("unitIds") or [] if isinstance(stage, dict) else [])
    return sum(1 for unit_id in ids if (units.get(unit_id) or {}).get("kind") == REPORT_KIND)


def _metrics(candidate: dict, units: dict) -> dict:
    features = candidate.get("features") or {}
    counts = features.get("counts") or {}
    etl = features.get("etl") or {}
    return {
        "objectCount": _count(counts.get("members")) + _count(counts.get("shared")),
        "sqlObjectCount": _count(counts.get("dataObjects")),
        # The ETL jobs it runs on any platform (mappings, SSIS packages); an older file has only the matched mappings.
        "etlCount": _count(counts.get("etlJobs")) or _count(etl.get("mappings")),
        "reportCount": _report_count(candidate, units),
        "schemaCount": len(features.get("schemas") or {}),
        "databaseCount": len(features.get("databases") or {}),
        "missingCount": _count(counts.get("missing")),
        "parameterizedCount": _count(counts.get("parameterized")),
        "ambiguousCount": _count((candidate.get("gaps") or {}).get("ambiguous")),
        "flatFileCount": _count((candidate.get("gaps") or {}).get("flatFiles")),
        "duplicateCount": _count(counts.get("duplicates")),
    }


def _seed(unit_id: str, units: dict) -> dict:
    unit = units.get(unit_id) or {}
    schema = unit.get("schema") or None
    name = str(unit.get("name") or unit_id)
    return {
        "id": unit_id,
        "name": f"{schema}.{name}" if schema else name,
        "type": str(unit.get("objectType") or unit.get("kind") or "").upper(),
        "isMissing": bool(unit.get("missing")),
    }


def _fallback_name(candidate: dict, units: dict) -> str:
    names = [
        str((units.get(unit_id) or {}).get("name") or "")
        for unit_id in candidate.get("definingUnitIds") or []
    ]
    return ", ".join(name for name in names if name)[:200]


def _sort_key(entry: tuple[dict, dict]) -> tuple:
    """Use cases added after the run come first, the newest first (a queue); the rest follow by name."""
    candidate, review = entry
    added = review.get("addedAt")
    added = added if isinstance(added, str) and added else None
    newest_first = tuple(-ord(char) for char in added) if added else ()
    return (added is None, newest_first, str(review.get("name") or ""), str(candidate.get("id")))


def _overlaps(candidate: dict, names: dict[str, str]) -> list[dict]:
    """The other use cases that hold much of this one's objects, most shared first."""
    return [
        {"id": other["id"], "name": names[other["id"]], "share": other.get("share")}
        for other in candidate.get("overlaps") or []
        if isinstance(other, dict) and other.get("id") in names
    ]


def _use_case(candidate: dict, review: dict, units: dict, names: dict[str, str]) -> dict:
    name = str(review.get("name") or "").strip() or _fallback_name(candidate, units)
    evidence = [
        str(item.get("note")) for item in review.get("evidence") or [] if isinstance(item, dict) and item.get("note")
    ]
    return {
        "id": candidate.get("id"),
        "name": name,
        "purpose": str(review.get("narrative") or ""),
        "status": str(review.get("status") or ""),
        "confidence": str(review.get("confidence") or ""),
        "metrics": _metrics(candidate, units),
        "evidence": evidence,
        "openQuestions": [str(q) for q in review.get("openQuestions") or []],
        "seeds": [_seed(str(unit_id), units) for unit_id in candidate.get("definingUnitIds") or []],
        "overlaps": _overlaps(candidate, names),
    }


def build_use_cases(candidates: dict, review: dict) -> dict:
    """The reviewed use cases: those added after the run first, newest first, then by name. They are not ranked."""
    units = candidates.get("units") or {}
    by_id = {c.get("id"): c for c in candidates.get("candidates") or [] if isinstance(c, dict)}
    seen: set[str] = set()
    entries = []
    for item in review.get("reviews") or []:
        if not isinstance(item, dict) or item.get("decision") != "useCase":
            continue
        candidate_id = item.get("candidateId")
        if candidate_id in seen or candidate_id not in by_id:
            continue
        seen.add(candidate_id)
        entries.append((by_id[candidate_id], item))
    entries.sort(key=_sort_key)
    names = {
        str(candidate.get("id")): str(item.get("name") or "").strip() or _fallback_name(candidate, units)
        for candidate, item in entries
    }
    return {
        "useCases": [_use_case(candidate, item, units, names) for candidate, item in entries],
        "ssis": _has_ssis(candidates.get("workload")),
        "candidates": sum(1 for candidate in by_id.values() if _substantial(candidate)),
        "hasReports": _has_reports(candidates.get("workload")),
    }


def _has_reports(workload: object) -> bool:
    """Whether the project holds BI reports, which makes the BI layer provided whether or not the skill recorded it."""
    found = workload.get("found") if isinstance(workload, dict) else None
    bi = found.get("bi") if isinstance(found, dict) else None
    return _count(bi.get("units") if isinstance(bi, dict) else None) > 0


def _has_ssis(workload: object) -> bool | None:
    """Whether the workload holds SSIS: True or False when the project says so, None when it cannot tell.

    The project config lists its ETL platforms. An empty list with ETL code found in the registry is
    not an answer (the config may just be unset), so the page keeps showing what SSIS users provide.
    The Rust server reads it the same way (``use_cases.rs``).
    """
    workload = workload if isinstance(workload, dict) else {}
    config = workload.get("config") if isinstance(workload.get("config"), dict) else {}
    platforms = config.get("etlPlatforms")
    platforms = [str(p).strip().lower() for p in platforms] if isinstance(platforms, list) else []
    if "ssis" in platforms:
        return True
    if platforms:
        return False
    cur = workload.get("cur") if isinstance(workload.get("cur"), dict) else {}
    by_kind = cur.get("byKind") if isinstance(cur.get("byKind"), dict) else {}
    return False if by_kind and not by_kind.get("etl") else None


def load_use_cases(use_cases_dir: Path) -> dict | None:
    """The report's use cases from a discovery directory; None until it has a usable review."""
    directory = Path(use_cases_dir)
    candidates = _read_object(directory / CANDIDATES_FILE)
    review = _read_object(directory / REVIEW_FILE)
    if not _usable(candidates) or not _usable(review):
        return None
    return build_use_cases(_with_built(candidates, _read_object(directory / BUILT_FILE)), review)


def _with_built(candidates: dict, built: dict | None) -> dict:
    """``candidates`` with the use cases the agent defined: their candidates and unit names join it."""
    if not _usable(built):
        return candidates
    return {
        **candidates,
        "units": {**(candidates.get("units") or {}), **(built.get("units") or {})},
        "candidates": [*(candidates.get("candidates") or []), *(built.get("candidates") or [])],
    }
