"""Readiness section for the business use cases found in an assessment.

The static HTML report lists each use case and the gaps a reader can see
without the dashboard server. Lineage stays in the assessment report in the app.
"""

from __future__ import annotations

import html

BUSINESS_USE_CASES_CSS = """
        #business-use-cases-report h1 {
            font-size: 1.75rem;
            font-weight: 700;
            color: #102E46;
            margin: 0 0 8px;
        }
        .buc-lead { color: #5D6A85; margin: 0 0 12px; max-width: 68ch; line-height: 1.45; }
        .buc-notice {
            background: #F8FAFC;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            padding: 8px 14px;
            margin: 0 0 12px;
            color: #334155;
        }
        .buc-notice p { margin: 0; line-height: 1.5; }
        .buc-stats { display: flex; flex-wrap: wrap; gap: 12px; margin: 0 0 8px; }
        .buc-stat {
            min-width: 132px;
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            padding: 10px 14px;
            box-shadow: 0 2px 4px rgba(0, 0, 0, 0.04);
        }
        .buc-stat strong {
            display: block;
            font-size: 22px;
            font-weight: 800;
            color: #1E252F;
            line-height: 1.1;
        }
        .buc-stat span { color: #5D6A85; font-size: 14px; }
        .buc-aside { color: #5D6A85; margin: 8px 0 0; line-height: 1.4; font-size: 0.875rem; }
        .buc-card {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            margin: 10px 0 0;
            box-shadow: 0 2px 4px rgba(0, 0, 0, 0.04);
        }
        .buc-card-head { padding: 12px 16px 0; }
        .buc-title-row {
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 16px;
        }
        .buc-card h2 {
            margin: 0;
            font-size: 1rem;
            font-weight: 700;
            color: #102E46;
        }
        .buc-purpose {
            margin: 2px 0 0;
            color: #64748B;
            font-size: 0.8125rem;
            line-height: 1.4;
        }
        .buc-counts {
            display: flex;
            flex-wrap: wrap;
            align-items: baseline;
            gap: 2px 14px;
            margin: 8px 16px 0;
            padding: 7px 0 0;
            border-top: 1px solid #E2E8F0;
            background: transparent;
        }
        .buc-count {
            display: inline-flex;
            align-items: baseline;
            gap: 4px;
            min-width: 0;
            background: transparent;
            border: 0;
            padding: 0;
        }
        .buc-count strong {
            display: inline;
            font-size: 0.875rem;
            font-weight: 700;
            color: #1E252F;
            line-height: 1.2;
        }
        .buc-count span {
            color: #5D6A85;
            font-size: 0.72rem;
            font-weight: 500;
            letter-spacing: 0;
            text-transform: none;
        }
        .buc-panels {
            display: grid;
            gap: 8px;
            margin: 8px 0 0;
            padding: 8px 16px 12px;
            border-top: 1px solid #F1F5F9;
        }
        .buc-panel {
            background: transparent;
            border: 0;
            padding: 0;
            height: auto;
        }
        .buc-card h3 {
            margin: 0 0 3px;
            font-size: 0.72rem;
            font-weight: 600;
            letter-spacing: 0;
            text-transform: none;
            color: #5D6A85;
        }
        .buc-panel p { margin: 0; color: #1E252F; font-size: 0.8125rem; line-height: 1.4; }
        .buc-context {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            margin: 10px 0 0;
            padding: 12px 16px;
            box-shadow: 0 2px 4px rgba(0, 0, 0, 0.04);
        }
        .buc-context h2 {
            margin: 0; font-size: 1rem; font-weight: 700; color: #102E46;
        }
        .buc-context > p { margin: 2px 0 8px; color: #64748B; font-size: 0.8125rem; line-height: 1.4; }
        .buc-context ul { margin: 0; padding: 0; list-style: none; }
        .buc-context li { padding: 8px 0 0; border-top: 1px solid #F1F5F9; margin: 8px 0 0; }
        .buc-context li:first-child { border-top: 0; margin-top: 0; padding-top: 0; }
        .buc-context li p { margin: 2px 0 0; color: #334155; font-size: 0.8125rem; line-height: 1.4; }
        .buc-tag {
            display: inline-block;
            margin-left: 8px;
            padding: 1px 8px;
            border-radius: 999px;
            font-size: 0.7rem;
            font-weight: 600;
            vertical-align: middle;
        }
        .buc-tag-missing { background: #F1F5F9; color: #475569; }
        .buc-tag-provided { background: #DCFCE7; color: #166534; }
        .buc-warn {
            margin: 6px 0 0;
            padding: 6px 10px;
            border-radius: 8px;
            border-left: 4px solid #DC2626;
            background: #FEF2F2;
            color: #991B1B;
            font-size: 0.8125rem;
            line-height: 1.4;
        }
        .buc-caution {
            margin: 6px 0 0;
            padding: 6px 10px;
            border-radius: 8px;
            border-left: 4px solid #D97706;
            background: #FFFBEB;
            color: #92400E;
            font-size: 0.8125rem;
            line-height: 1.4;
        }
        .buc-ai {
            margin: 6px 0 0;
            padding: 6px 10px;
            border-radius: 8px;
            background: #EFF6FF;
            color: #1E3A8A;
            font-size: 0.8125rem;
            line-height: 1.4;
        }
"""

APP_NOTICE = (
    "These use cases are ready to review in the assessment report in the app. "
    "Lineage is there."
)

EMPTY_LEAD = "No business use cases were found."
EMPTY_NOTICE = (
    "When the assessment finds them, they are listed here and in the assessment report in the app."
)

# The optional inputs a customer can add to the source code, and what each one would add.
CONTEXT_KINDS = ("bi", "scheduler", "agentJobs", "usage")
CONTEXT_LABELS = {
    "bi": "BI layer (reports, dashboards)",
    "scheduler": "Scheduler export (Control-M, cron)",
    "agentJobs": "SQL Server Agent jobs",
    "usage": "Query logs (object usage)",
}
CONTEXT_WOULD_ADD = {
    "bi": (
        "Shows which reports and dashboards read the warehouse, so use cases are confirmed "
        "by who consumes them instead of proposed from structure."
    ),
    "scheduler": (
        "Shows which workflows actually run, how often and in which order, so live jobs are "
        "separated from dead ones and chains of jobs can be grouped into one outcome."
    ),
    "agentJobs": (
        "Shows which packages run, on what schedule and whether the job is enabled, so live "
        "packages are separated from dead ones."
    ),
    "usage": (
        "Shows which tables and views are still read, by how many users and when last, the "
        "strongest proof that a use case is real and still used."
    ),
}
CONTEXT_PROVIDED = "Read as evidence when the use cases were reviewed."
_CONTEXT_PANEL_TITLE = "What these use cases are based on"
_CONTEXT_PANEL_NOTE = (
    "The source code is always reviewed. An input marked Not provided would make this "
    "list more complete."
)


def render_business_use_cases_html(use_cases: dict) -> str:
    """Readiness HTML for the discovery's use cases (``discovery_use_cases.load_use_cases``)."""
    cases = [case for case in use_cases.get("useCases") or [] if isinstance(case, dict)]
    if not cases:
        return _page(EMPTY_LEAD, EMPTY_NOTICE, "")

    counted = len(cases)
    show_reports = any(_int((case.get("metrics") or {}).get("reportCount")) > 0 for case in cases)
    noun = "business use case" if counted == 1 else "business use cases"
    lead = (
        f"{counted} {noun} found. Each one can migrate on its own, "
        "with every object it needs."
    )
    body = (
        f'<div class="buc-stats">{_stat(counted, "Use cases")}</div>'
        + _context_panel(use_cases.get("ssis"), _provided_inputs(use_cases))
        + "".join(_card(case, show_reports) for case in cases)
    )
    notice = f"{APP_NOTICE} {coverage_note(counted, use_cases.get('candidates'))} {_ask_hint(cases)}"
    return _page(lead, notice, body)


def _provided_inputs(use_cases: dict) -> list[str]:
    """What the skill recorded, plus the BI layer when the project holds reports: staged reports are provided."""
    provided = list(use_cases.get("provided") or [])
    if use_cases.get("hasReports") and "bi" not in provided:
        provided.insert(0, "bi")
    return provided


def coverage_note(named: int, candidates: int | None) -> str:
    """Says the named use cases are a sample, how many candidates there are and how to ask for more.

    No review time is stated: it depends on the project.
    """
    sample = (
        "This is the business use case the assistant named first, to show you what one looks like."
        if named == 1
        else f"These are the {named} business use cases the assistant named first, to show you what they look like."
    )
    if isinstance(candidates, int) and not isinstance(candidates, bool) and candidates > named:
        return (
            f"{sample} There can be more: discovery found {candidates:,} candidates big enough to be one. "
            "Explore them: ask for the report, table or process you care about and the assistant looks at that one."
        )
    return f"{sample} There can be more: ask for one around a specific report, table or process."


def _ask_hint(cases: list[dict]) -> str:
    """What to ask the assistant next, with the first use case by name as the example."""
    names = sorted(str(case.get("name") or "").strip() for case in cases if str(case.get("name") or "").strip())
    example = f'"Tell me more about the business use case \u201c{names[0]}\u201d"' if names else ""
    return (
        "To know more about one, or to find one around a report, table or process, ask the assistant"
        + (f", for example: {example}." if example else ".")
    )


def _context_panel(ssis: bool | None, provided: list[str] | None = None) -> str:
    """The optional inputs: the ones the user provided, and what providing each missing one would add.

    SQL Server Agent jobs only matter for SSIS, so they are left out when the workload has none
    (`ssis` is False).
    """
    given = set(provided or [])
    kinds = [kind for kind in CONTEXT_KINDS if not (kind == "agentJobs" and ssis is False)]
    items = "".join(
        "<li>"
        f"<strong>{html.escape(CONTEXT_LABELS[kind])}</strong>"
        + (
            f'<span class="buc-tag buc-tag-provided">Provided</span><p>{html.escape(CONTEXT_PROVIDED)}</p>'
            if kind in given
            else f'<span class="buc-tag buc-tag-missing">Not provided</span><p>{html.escape(CONTEXT_WOULD_ADD[kind])}</p>'
        )
        + "</li>"
        for kind in kinds
    )
    return (
        '<section class="buc-context">'
        f"<h2>{html.escape(_CONTEXT_PANEL_TITLE)}</h2>"
        f"<p>{html.escape(_CONTEXT_PANEL_NOTE)}</p><ul>{items}</ul>"
        "</section>"
    )


def _page(lead: str, notice: str, body: str) -> str:
    return (
        '<div id="business-use-cases-report">'
        "<h1>Business use cases</h1>"
        f'<p class="buc-lead">{html.escape(lead)}</p>'
        f'<div class="buc-notice"><p>{html.escape(notice)}</p></div>'
        f"{body}</div>"
    )


def _stat(count: int, label: str) -> str:
    return (
        '<div class="buc-stat">'
        f"<strong>{count:,}</strong><span>{html.escape(label)}</span>"
        "</div>"
    )


_TYPE_NOUNS = {
    "TABLE": ("table", "tables"),
    "VIEW": ("view", "views"),
    "PROCEDURE": ("procedure", "procedures"),
    "FUNCTION": ("function", "functions"),
    "ETL": ("ETL package", "ETL packages"),
    "SCRIPT": ("script", "scripts"),
    "REPORT": ("report", "reports"),
}


def _type_noun(type_name: str, count: int) -> str:
    nouns = _TYPE_NOUNS.get(type_name.upper())
    if nouns:
        return nouns[0] if count == 1 else nouns[1]
    lower = type_name.lower().replace("_", " ")
    return lower if count == 1 else f"{lower}s"


def _and_list(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


def _flow_end_parts(seeds: list[dict]) -> list[str]:
    """The ends by kind, largest first, then the objects the project does not hold."""
    counts: dict[str, int] = {}
    missing = 0
    for seed in seeds:
        if seed.get("isMissing"):
            missing += 1
        else:
            kind = str(seed.get("type") or "").upper()
            counts[kind] = counts.get(kind, 0) + 1
    parts = [
        f"{count:,} {_type_noun(kind, count)}"
        for kind, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    if missing:
        parts.append(f"{missing:,} {'object' if missing == 1 else 'objects'} the project does not hold")
    return parts


def _flow_ends_note(case: dict) -> str:
    """Where the flow ends: what it ends in, and what the project does not hold."""
    seeds = [seed for seed in case.get("seeds") or [] if isinstance(seed, dict)]
    if not seeds:
        return ""
    parts = _flow_end_parts(seeds)
    if len(seeds) == 1:
        ends = f"It ends in {parts[0]}."
    else:
        ends = f"It ends in {len(seeds):,} objects: {_and_list(parts)}."
    sentences = [
        ends,
        "Each end is a last step: nothing else in the flow reads what it produces, so that is where its data leaves the flow.",
    ]
    if any(seed.get("isMissing") for seed in seeds):
        sentences.append(
            "The objects the project does not hold have no definition here, so what reads them cannot be seen."
        )
    return " ".join(sentences)


def _missing_note(case: dict) -> str:
    """That the use case needs objects the project does not hold; "" when none."""
    metrics = case.get("metrics") if isinstance(case.get("metrics"), dict) else {}
    count = _int(metrics.get("missingCount"))
    if count <= 0:
        return ""
    these = "1 object" if count == 1 else f"{count:,} objects"
    return (
        f"{these} this use case needs {'is' if count == 1 else 'are'} not in the project, so it cannot run in "
        f"Snowflake until {'it is' if count == 1 else 'they are'} provided, and its lineage stops there. "
        "If an object is source data from outside the project, provide the data or a mock; if the project's own "
        "code should have produced it, find the code that does."
    )


def _parameterized_note(case: dict) -> str:
    """That some objects are named by a parameter the ETL tool resolves at run time; "" when none."""
    metrics = case.get("metrics") if isinstance(case.get("metrics"), dict) else {}
    count = _int(metrics.get("parameterizedCount"))
    if count <= 0:
        return ""
    these = "1 object" if count == 1 else f"{count:,} objects"
    return (
        f"{these} in this use case {'is' if count == 1 else 'are'} named by a parameter or a templated schema "
        "(such as $$SCHEMA or #DBNAME), so the real name is only known when the job runs. "
        "They have to be resolved during migration."
    )


def _ambiguous_note(case: dict) -> str:
    """That some objects are referenced by name only and the CUR cannot tell which one is meant; "" when none.

    In an ETL use case the database and schema live in the ETL platform's connection configuration, which the
    project does not hold, so the note says why the code cannot resolve them.
    """
    metrics = case.get("metrics") if isinstance(case.get("metrics"), dict) else {}
    count = _int(metrics.get("ambiguousCount"))
    if count <= 0:
        return ""
    these = "1 object" if count == 1 else f"{count:,} objects"
    verb = "is" if count == 1 else "are"
    that = "that name" if count == 1 else "those names"
    if _int(metrics.get("etlCount")) > 0:
        return (
            f"{these} in this use case {verb} referenced by name only, with no schema or database. "
            "An ETL package takes them from the connection configuration of the ETL platform, which the project "
            "does not hold, so they cannot be resolved from the code. "
            f"The project holds objects with {that}, so the lineage may point at the wrong object."
        )
    return (
        f"{these} in this use case {verb} referenced by name only, with no schema or "
        f"database, and the project holds objects with {that}. "
        "The lineage cannot tell which one is meant, so it may point at the wrong object."
    )


def _flat_files_note(case: dict) -> str:
    """That the use case's ETL jobs read or write flat files the user has to plan for in Snowflake; "" when none."""
    metrics = case.get("metrics") if isinstance(case.get("metrics"), dict) else {}
    count = _int(metrics.get("flatFileCount"))
    if count <= 0:
        return ""
    these = "1 flat file" if count == 1 else f"{count:,} flat files"
    return (
        f"The ETL jobs in this use case read or write {these}. Snowflake cannot read a file from the source "
        "server or write one back to it, so you will need to define how "
        f"{'it is' if count == 1 else 'each one is'} handled in Snowflake, "
        "for example loaded from a stage or delivered to one."
    )


def _duplicates_note(case: dict) -> str:
    """That some mappings are copies of another mapping (a `_test` folder next to the real one); "" when none."""
    metrics = case.get("metrics") if isinstance(case.get("metrics"), dict) else {}
    count = _int(metrics.get("duplicateCount"))
    if count <= 0:
        return ""
    these = "1 mapping" if count == 1 else f"{count:,} mappings"
    return (
        f"{these} in this use case {'is a copy' if count == 1 else 'are copies'} of another mapping "
        "(same name and same targets in a sibling folder, such as a _test folder). "
        "Migrating the copy delivers nothing new."
    )


def _overlap_note(case: dict) -> str:
    """The use cases that hold most of this one's objects; "" when none."""
    shares = [
        (round(float(o["share"]) * 100), o["name"])
        for o in case.get("overlaps") or []
        if isinstance(o, dict) and o.get("name") and isinstance(o.get("share"), (int, float))
    ]
    if not shares:
        return ""
    parts = [f"{share}% of its objects with {name}" if index == 0 else f"{share}% with {name}" for index, (share, name) in enumerate(shares)]
    return f"It shares {_and_list(parts)}, so migrating one delivers much of the other."


def _card(case: dict, show_reports: bool = False) -> str:
    metrics = case.get("metrics") if isinstance(case.get("metrics"), dict) else {}
    name = str(case.get("name") or "Untitled").strip() or "Untitled"
    purpose = str(case.get("purpose") or "").strip()
    counts = [
        _count(metrics.get("objectCount"), "Objects"),
        _count(metrics.get("sqlObjectCount"), "SQL"),
        _count(metrics.get("etlCount"), "ETL"),
        *([_count(metrics.get("reportCount"), "Reports")] if show_reports else []),
        _count(metrics.get("schemaCount"), "Schemas"),
        _count(metrics.get("databaseCount"), "Databases"),
    ]
    purpose_html = f'<p class="buc-purpose">{html.escape(purpose)}</p>' if purpose else ""
    # What the user has to resolve is red, what they have to decide how to handle is yellow; copies and overlaps
    # are only worth knowing (blue).
    for note, css in (
        (_missing_note(case), "buc-warn"),
        (_parameterized_note(case), "buc-warn"),
        (_ambiguous_note(case), "buc-warn"),
        (_flat_files_note(case), "buc-caution"),
        (_duplicates_note(case), "buc-ai"),
        (_overlap_note(case), "buc-ai"),
    ):
        if note:
            purpose_html += f'<p class="{css}">{html.escape(note)}</p>'
    ends = _flow_ends_note(case)
    ends_html = (
        f'<section class="buc-panel"><h3>Where the flow ends</h3><p>{html.escape(ends)}</p></section>'
        if ends
        else ""
    )
    panels = f'<div class="buc-panels">{ends_html}</div>' if ends_html else ""
    return (
        '<article class="buc-card">'
        '<header class="buc-card-head">'
        '<div class="buc-title-row">'
        f"<h2>{html.escape(name)}</h2>"
        "</div>"
        f"{purpose_html}"
        "</header>"
        f'<div class="buc-counts">{"".join(counts)}</div>'
        f"{panels}"
        "</article>"
    )


def _count(value: object, label: str) -> str:
    return (
        '<div class="buc-count">'
        f"<strong>{_int(value):,}</strong><span>{html.escape(label)}</span>"
        "</div>"
    )


def _int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(value)
