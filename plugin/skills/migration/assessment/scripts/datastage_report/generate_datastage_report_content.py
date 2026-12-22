#!/usr/bin/env python3
# Copyright 2026 Snowflake Inc.
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""DataStage tab of the multi-tab assessment report.

Renders ``datastage_assessment_analysis_<ts>.json``, which ``scai assessment etl
generate`` writes for a DataStage project, in the four sections the SSIS and
Informatica tabs have:

  1. Summary
  2. Key Metrics
  3. Job Classification, one row per review entry: each sequence job, and each
     parallel job no sequence runs
  4. Stage Conversion Breakdown

Each entry gets a detail page under ``datastage_jobs/``, and each job a DAG page
under ``dags/`` drawn from ``datastage_dag_model_<ts>.json``, the DAG model
generate wrote next to the analysis JSON. The JSON owns every fact; this module
only renders it.
"""

from __future__ import annotations

import html
import json
import sys
from collections.abc import Iterable
from pathlib import Path

from informatica_report.generate_informatica_report_content import (
    AIM_ANALYSIS_NOTE,
    _ai_not_requested,
    _generate_css as _informatica_css,
    _generate_donut_chart_svg,
    _generate_donut_legend,
    _generate_mode_badge,
    _plural,
    _safe_filename,
)
from informatica_report.informatica_dag_service import InformaticaDagService
from pdf_print import ETL_TABLE_PRINT_PAGES, ETL_TABLE_PRINT_ROWS, print_note, print_omit_class

SEQUENCE_KIND = "sequence"
JOBS_DIR = "datastage_jobs"
ANALYSIS_PREFIX = "datastage_assessment_analysis_"
DAG_MODEL_PREFIX = "datastage_dag_model_"
STATUSES = ("Success", "Partial", "NotSupported")
UNCLASSIFIED = "Unclassified"
NO_COMPLEXITY = "\u2014"
MISSING_ANALYSIS = "AI analysis pending. Ask AIM to run AI analysis on this job."

CLASSIFICATION_COLORS = {
    "Ingestion": "#29B5E8",
    "Data Transformation": "#F59E0B",
    "Mixed: Ingestion + Transformation": "#8B5CF6",
    "Configuration & Control": "#10b981",
    UNCLASSIFIED: "#9ca3af",
}
COMPLEXITY_COLORS = {
    "Very Easy": "#22c55e",
    "Easy": "#4ade80",
    "Medium": "#facc15",
    "Complex": "#f97316",
    "Very Complex": "#ef4444",
    NO_COMPLEXITY: "#d1d5db",
}
CLASSIFICATION_TARGETS = {
    "Data Transformation": "dbt models + Snowflake Tasks",
    "Configuration & Control": "Snowflake Tasks orchestrating dbt runs",
    "Ingestion": "External stages, COPY INTO, Snowpipe",
    "Mixed: Ingestion + Transformation": "Ingestion layer + dbt models",
    UNCLASSIFIED: "Pending AI classification",
}


def generate_datastage_html_content(
    datastage_json_path: Path,
    output_html_path: Path | None = None,
) -> tuple[str, str, str]:
    """Render the DataStage tab.

    Args:
        datastage_json_path: The ``datastage_assessment_analysis_<ts>.json`` to render.
        output_html_path: The main report file. When given, the entry detail pages
            and the DAG pages are written next to it.

    Returns:
        The tab's HTML, JavaScript and CSS.
    """
    try:
        data = json.loads(Path(datastage_json_path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _error_html(f"DataStage JSON file not found: {datastage_json_path}"), "", ""
    except (OSError, ValueError) as exc:
        return _error_html(f"Error loading DataStage data: {exc}"), "", ""

    summary = data.get("summary", {})
    jobs = data.get("jobs", [])
    ai_not_requested = _ai_not_requested(summary)

    has_detail_pages = output_html_path is not None
    if output_html_path is not None:
        report_dir = Path(output_html_path).parent
        written_dags = _write_dag_pages(_load_dag_graphs(Path(datastage_json_path)), report_dir)
        _write_job_detail_pages(
            jobs, report_dir / JOBS_DIR, Path(output_html_path).name, written_dags, ai_not_requested
        )

    html_content = f"""
        <div id="datastage-report">
            <h1 style="font-size: 1.875rem; font-weight: 800; color: #102E46; margin-bottom: 0.5rem;">
                IBM DataStage Assessment {_generate_mode_badge(summary.get("conversion_mode", "dbt"))}
            </h1>
            <p style="color: #64748B; font-size: 1rem; margin-bottom: 2rem;">
                Comprehensive analysis of IBM DataStage sequence and parallel jobs
                identified for migration to dbt projects in Snowflake.
            </p>

            {_summary_section(summary, jobs)}
            {_metrics_section(summary, jobs)}
            {_job_classification_section(jobs, has_detail_pages, ai_not_requested)}
            {_stage_breakdown_section(jobs)}
        </div>
        """
    return html_content, _javascript(), _css()


def _error_html(message: str) -> str:
    return f"""
        <div id="datastage-report">
            <h2>IBM DataStage Assessment</h2>
            <div class="warning-box">
                <p style="color: #991B1B; margin: 0;"><strong>Error:</strong> {html.escape(message)}</p>
            </div>
        </div>
        """


# ---------------------------------------------------------------------------
# Facts read from the assessment JSON
# ---------------------------------------------------------------------------


def _is_sequence(job: dict) -> bool:
    return job.get("kind") == SEQUENCE_KIND


def _classification(job: dict) -> str:
    return ((job.get("ai_analysis") or {}).get("classification") or "").strip() or UNCLASSIFIED


def _analysis_text(job: dict) -> str:
    return ((job.get("ai_analysis") or {}).get("analysis") or "").strip()


def _complexity(job: dict, ai_not_requested: bool) -> str:
    """The entry's complexity, shown once it is classified or when AI analysis was not asked for."""
    if _classification(job) == UNCLASSIFIED and not ai_not_requested:
        return NO_COMPLEXITY
    return job.get("metrics", {}).get("job_complexity", {}).get("complexity") or NO_COMPLEXITY


def _own_components(job: dict) -> list[dict]:
    return [*job.get("activities", []), *job.get("stages", [])]


def _page_components(job: dict) -> list[dict]:
    """Every row the entry's page shows: its own activities or stages and the stages of the jobs it runs."""
    rows = _own_components(job)
    for parallel in job.get("parallel_jobs", []):
        rows.extend(parallel.get("stages", []))
    return rows


def _workload_components(jobs: list[dict]) -> Iterable[dict]:
    """Every component of the workload once: a parallel job run by several sequences counts in the first."""
    for job in jobs:
        yield from _own_components(job)
        for parallel in job.get("parallel_jobs", []):
            if parallel.get("count_stages", True) is not False:
                yield from parallel.get("stages", [])


def _status_counts(components: Iterable[dict]) -> dict[str, int]:
    counts = dict.fromkeys(STATUSES, 0)
    for component in components:
        status = component.get("status")
        if status in counts:
            counts[status] += 1
    return counts


def _success_rate(counts: dict[str, int]) -> float:
    total = sum(counts.values())
    return round(counts["Success"] / total * 100, 1) if total else 0.0


def _component_type(component: dict) -> str:
    return "Activity" if component.get("category") == "SequenceJob" else "Stage"


def _ordered(counts: dict[str, int], order: Iterable[str]) -> dict[str, int]:
    ordered = {key: counts[key] for key in order if counts.get(key)}
    ordered.update({key: value for key, value in counts.items() if key not in ordered and value})
    return ordered


def _detail_href(job: dict) -> str:
    return f"{JOBS_DIR}/job_{_safe_filename(job.get('path') or job.get('name', 'job'))}.html"


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------


def _summary_section(summary: dict, jobs: list[dict]) -> str:
    total_sequences = summary.get("total_sequence_jobs", 0)
    total_parallels = summary.get("total_parallel_jobs", 0)
    total_stages = summary.get("total_stages", 0)
    total_ewis = summary.get("total_ewis", 0)
    total_fdms = summary.get("total_fdms", 0)
    standalone = sum(1 for job in jobs if not _is_sequence(job))

    status_totals = summary.get("status_totals") or _status_counts(_workload_components(jobs))
    counts = {status: status_totals.get(status, 0) for status in STATUSES}
    success_rate = _success_rate(counts)
    total_status = sum(counts.values())

    classification_counts: dict[str, int] = {}
    complexity_counts: dict[str, int] = {}
    for job in jobs:
        classification = _classification(job)
        classification_counts[classification] = classification_counts.get(classification, 0) + 1
        complexity = job.get("metrics", {}).get("job_complexity", {}).get("complexity") or "Unknown"
        complexity_counts[complexity] = complexity_counts.get(complexity, 0) + 1

    not_supported_types: list[str] = []
    for component in _workload_components(jobs):
        if component.get("status") == "NotSupported" and component.get("subtype") not in not_supported_types:
            not_supported_types.append(component.get("subtype") or "Unknown")
    total_not_supported = counts["NotSupported"]
    custom_code_entries = sum(1 for job in jobs if job.get("flags", {}).get("has_custom_code"))
    exec_command_entries = sum(1 for job in jobs if job.get("flags", {}).get("has_exec_command"))

    largest = max(jobs, key=lambda job: len(_page_components(job)), default=None)
    largest_name = largest.get("name", "") if largest else ""
    largest_count = len(_page_components(largest)) if largest else 0

    complexity_desc = _complexity_description(complexity_counts, len(jobs))
    entries = f"{len(jobs):,} {'entry' if len(jobs) == 1 else 'entries'}"
    overview = f"""
  <div style="background: #f0f9ff; border-left: 4px solid #29B5E8; border-radius: 8px; padding: 1.25rem 1.5rem; margin-bottom: 1.5rem;">
    <h3 style="font-size: 1rem; font-weight: 600; color: #11567F; margin-bottom: 0.75rem;">Workload Overview</h3>
    <p style="font-size: 0.9rem; color: #334155; line-height: 1.7; margin: 0;">
      This IBM DataStage workload comprises <strong>{_plural(total_sequences, 'sequence job')}</strong> and <strong>{_plural(total_parallels, 'parallel job')}</strong> with <strong>{total_stages:,} stages and activities</strong>, reviewed as <strong>{entries}</strong>: each sequence job with the parallel jobs it runs, and {_plural(standalone, 'parallel job')} no sequence runs. Complexity distribution: {complexity_desc}. Conversion success rate: <strong>{success_rate}%</strong> ({counts['Success']:,} of {total_status:,} stages and activities).
    </p>
  </div>"""

    has_ai_classification = any(_classification(job) != UNCLASSIFIED for job in jobs)
    classification_table = _classification_table(classification_counts, len(jobs)) if has_ai_classification else ""

    ns_detail = ", ".join(not_supported_types) if not_supported_types else "None"
    drivers = _drivers_table([
        ("EWI Issues", str(total_ewis), "#fef2f2", "#dc2626", "Conversion warnings requiring manual review"),
        ("FDM Differences", str(total_fdms), "#fff7ed", "#c2410c",
         "Functional differences between DataStage and Snowflake behavior requiring UAT validation"),
        ("Not Supported Stages", str(total_not_supported), "#fef2f2", "#dc2626", f"{ns_detail} \u2014 requires manual rewrite"),
        ("Custom Code", str(custom_code_entries), "#fef2f2", "#dc2626",
         "Entries with Java, XML, BuildOp, wrapped or custom stages, or routine activities"),
        ("Execute Command", str(exec_command_entries), "#fff7ed", "#c2410c",
         "Entries whose sequences run shell commands, which have no Snowflake equivalent"),
        ("Conversion Success Rate", f"{success_rate}%", *_rate_colors(success_rate),
         f"{counts['Success']:,} of {total_status:,} stages and activities converted successfully"),
        ("Largest Entry", f"{largest_count} components", "#fff7ed", "#c2410c", largest_name),
    ])

    risks = _risk_cards(
        total_not_supported, ns_detail, custom_code_entries, exec_command_entries,
        total_fdms, total_ewis, success_rate,
    )

    return f"""
        <section id="datastage-executive-summary">
            <h2>Summary</h2>
            <section class="section">
  <p style="color: #64748b; font-size: 0.875rem; margin-bottom: 1.5rem;">High-level, decision-ready overview of the IBM DataStage workload for data engineers and solution architects preparing a migration to dbt projects in Snowflake.</p>
{overview}
{classification_table}
  <h3 style="font-size: 1rem; font-weight: 600; color: #11567F; margin-bottom: 0.75rem;">Complexity Drivers</h3>
{drivers}
{risks}
            </section>
        </section>
        """


def _complexity_description(complexity_counts: dict[str, int], total: int) -> str:
    if not total:
        return "not assessed"
    parts = []
    easy = complexity_counts.get("Very Easy", 0) + complexity_counts.get("Easy", 0)
    medium = complexity_counts.get("Medium", 0)
    complex_ = complexity_counts.get("Complex", 0)
    very_complex = complexity_counts.get("Very Complex", 0)
    for count, label in (
        (easy, "Easy/Very Easy"),
        (medium, "Medium"),
        (complex_, "Complex"),
        (very_complex, "Very Complex"),
    ):
        if count:
            parts.append(f"{round(count / total * 100)}% {label}")
    return ", ".join(parts) if parts else "not assessed"


def _rate_colors(rate: float) -> tuple[str, str]:
    """Background and text colors for a success rate."""
    if rate >= 95:
        return "#f0fdf4", "#16a34a"
    if rate >= 80:
        return "#fff7ed", "#c2410c"
    return "#fef2f2", "#dc2626"


def _classification_table(classification_counts: dict[str, int], total: int) -> str:
    rows = ""
    for index, (label, count) in enumerate(sorted(classification_counts.items(), key=lambda item: -item[1])):
        pct = round(count / total * 100, 1) if total else 0
        background = " background: #fafafa;" if index % 2 else ""
        rows += f"""
        <tr style="border-bottom: 1px solid #e2e8f0;{background}">
          <td style="padding: 10px 14px;"><span style="display: inline-block; width: 10px; height: 10px; background: {CLASSIFICATION_COLORS.get(label, '#9CA3AF')}; border-radius: 3px; margin-right: 8px;"></span>{html.escape(label)}</td>
          <td style="text-align: center; padding: 10px 14px; font-weight: 600;">{count}</td>
          <td style="text-align: center; padding: 10px 14px;">{pct}%</td>
          <td style="padding: 10px 14px; color: #475569;">{html.escape(CLASSIFICATION_TARGETS.get(label, CLASSIFICATION_TARGETS['Data Transformation']))}</td>
        </tr>"""
    header = "".join(
        f'<th style="text-align: {align}; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #29B5E8;">{title}</th>'
        for title, align in (("Classification", "left"), ("Entries", "center"), ("% of Total", "center"), ("Snowflake Target", "left"))
    )
    return f"""
  <h3 style="font-size: 1rem; font-weight: 600; color: #11567F; margin-bottom: 0.75rem;">Job Classification Breakdown</h3>
  <div style="overflow-x: auto; margin-bottom: 1.5rem;">
    <table style="width: 100%; border-collapse: collapse; font-size: 0.875rem;">
      <thead><tr style="background: #f1f5f9;">{header}</tr></thead>
      <tbody>{rows}
      </tbody>
    </table>
  </div>"""


def _drivers_table(rows: list[tuple[str, str, str, str, str]]) -> str:
    body = ""
    for index, (factor, impact, background, color, details) in enumerate(rows):
        stripe = " background: #fafafa;" if index % 2 else ""
        body += f"""
        <tr style="border-bottom: 1px solid #e2e8f0;{stripe}">
          <td style="padding: 10px 14px; font-weight: 500;">{html.escape(factor)}</td>
          <td style="text-align: center; padding: 10px 14px;"><span style="background: {background}; color: {color}; padding: 2px 10px; border-radius: 10px; font-weight: 600; font-size: 0.8rem;">{html.escape(impact)}</span></td>
          <td style="padding: 10px 14px; color: #475569;">{html.escape(details)}</td>
        </tr>"""
    header = "".join(
        f'<th style="text-align: {align}; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #FF9F36;">{title}</th>'
        for title, align in (("Complexity Factor", "left"), ("Impact", "center"), ("Details", "left"))
    )
    return f"""
  <div style="overflow-x: auto; margin-bottom: 1.5rem;">
    <table style="width: 100%; border-collapse: collapse; font-size: 0.875rem;">
      <thead><tr style="background: #f1f5f9;">{header}</tr></thead>
      <tbody>{body}
      </tbody>
    </table>
  </div>"""


def _risk_cards(
    total_not_supported: int,
    ns_detail: str,
    custom_code_entries: int,
    exec_command_entries: int,
    total_fdms: int,
    total_ewis: int,
    success_rate: float,
) -> str:
    cards: list[tuple[str, str, str]] = []
    if total_not_supported:
        cards.append(("red", "Not Supported Stages",
                      f"{total_not_supported:,} stage(s) and activities have no dbt equivalent ({ns_detail}). Requires manual rewrite."))
    if custom_code_entries:
        cards.append(("red", "Custom Code",
                      f"{custom_code_entries} entr{'y' if custom_code_entries == 1 else 'ies'} run Java, XML, BuildOp or routine code that must be rewritten as dbt models, Snowflake UDFs or stored procedures."))
    if exec_command_entries:
        cards.append(("amber", "Execute Command Activities",
                      f"{exec_command_entries} sequence entr{'y' if exec_command_entries == 1 else 'ies'} run shell commands, which move to Snowflake Tasks, external functions or an external scheduler."))
    if total_fdms > 50:
        cards.append(("amber", f"FDM Validation ({total_fdms:,} instances)",
                      "Functional Difference Markers indicate behavioral gaps between DataStage and Snowflake. Each one needs validation during UAT."))
    if total_ewis and len(cards) < 4:
        cards.append(("amber", f"EWI Conversion Issues ({total_ewis:,})",
                      f"{total_ewis:,} Early Warning Issues identified during conversion requiring manual review and resolution."))
    if success_rate >= 95 and len(cards) < 4:
        cards.append(("green", "High Conversion Confidence",
                      f"{success_rate}% of stages and activities convert to dbt models and Snowflake Tasks."))
    elif success_rate < 80 and len(cards) < 4:
        cards.append(("red", "Low Conversion Rate",
                      f"Only {success_rate}% conversion success rate indicates significant manual effort needed for migration."))

    styles = {
        "red": ("background: #fef2f2; border-left: 4px solid #ef4444;", "#991b1b", "#7f1d1d"),
        "amber": ("background: #fff7ed; border-left: 4px solid #f59e0b;", "#92400e", "#78350f"),
        "green": ("background: #f0fdf4; border-left: 4px solid #22c55e;", "#166534", "#14532d"),
    }
    cards_html = ""
    for severity, title, description in cards[:4]:
        style, title_color, description_color = styles[severity]
        cards_html += f"""
    <div style="{style} border-radius: 8px; padding: 1rem 1.25rem;">
      <div style="font-weight: 600; color: {title_color}; font-size: 0.9rem; margin-bottom: 0.4rem;">{html.escape(title)}</div>
      <div style="font-size: 0.825rem; color: {description_color}; line-height: 1.6;">{html.escape(description)}</div>
    </div>"""
    return f"""
  <h3 style="font-size: 1rem; font-weight: 600; color: #11567F; margin-bottom: 0.75rem;">Key Risks</h3>
  <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin-bottom: 0.5rem;">{cards_html}
  </div>"""


# ---------------------------------------------------------------------------
# Key Metrics
# ---------------------------------------------------------------------------


def _metrics_section(summary: dict, jobs: list[dict]) -> str:
    analyzed = sum(1 for job in jobs if (job.get("ai_analysis") or {}).get("status") == "DONE")
    status_totals = summary.get("status_totals") or _status_counts(_workload_components(jobs))
    success_rate = _success_rate({status: status_totals.get(status, 0) for status in STATUSES})
    cards = (
        ("Sequence Jobs", f"{summary.get('total_sequence_jobs', 0):,}", "Orchestration jobs"),
        ("Parallel Jobs", f"{summary.get('total_parallel_jobs', 0):,}", "Data flow jobs"),
        ("Review Entries", f"{len(jobs):,}", "Sequences and standalone parallel jobs"),
        ("AI Analyzed", f"{analyzed:,}", "Entries analyzed with AI"),
        ("Stages", f"{summary.get('total_stages', 0):,}", "Stages and activities"),
        ("Conversion Rate", f"{success_rate}%", "Successful conversions"),
        ("EWIs", f"{summary.get('total_ewis', 0):,}", "Conversion issues found"),
    )
    cards_html = "".join(
        f"""
            <div class="metric-card">
                <div class="metric-label">{label}</div>
                <div class="metric-value">{value}</div>
                <div class="metric-description">{description}</div>
            </div>"""
        for label, value, description in cards
    )
    return f"""
    <section id="datastage-metrics">
        <h2>Key Metrics</h2>
        <div class="metric-grid">{cards_html}
        </div>
    </section>
    """


# ---------------------------------------------------------------------------
# Job Classification
# ---------------------------------------------------------------------------


def _job_classification_section(jobs: list[dict], has_detail_pages: bool, ai_not_requested: bool) -> str:
    if not jobs:
        return """
        <section id="datastage-job-classification">
            <h2>Job Classification</h2>
            <div class="info-box">
                <p style="margin: 0; color: #64748B;">No DataStage jobs were detected in the assessment data.</p>
            </div>
        </section>
        """

    classification_counts: dict[str, int] = {}
    complexity_counts: dict[str, int] = {}
    analyzed = 0
    rows_html = ""
    for index, job in enumerate(jobs):
        classification = _classification(job)
        complexity = _complexity(job, ai_not_requested)
        analysis = _analysis_text(job)
        analyzed += bool(analysis)
        classification_counts[classification] = classification_counts.get(classification, 0) + 1
        complexity_counts[complexity] = complexity_counts.get(complexity, 0) + 1
        rows_html += _job_row(job, index, classification, complexity, analysis, has_detail_pages)

    total = len(jobs)
    noun = "entry" if total == 1 else "entries"
    if analyzed < total:
        status_html = f'<div class="warning-box">{analyzed} of {total} {noun} analyzed, {AIM_ANALYSIS_NOTE}</div>'
    else:
        status_html = f'<div class="info-box" style="background: #D1FAE5; border-left-color: #10b981;">All {analyzed} {noun} have been analyzed.</div>'

    guide_html = f"""
            <div class="info-box">
                <strong>Classification Guide:</strong>
                <ul style="margin: 0.5rem 0 0 1.25rem; line-height: 1.6;">
                    <li><strong>Ingestion:</strong> Jobs that extract data from external sources (flat files, APIs, external databases) into the data platform. Consider Snowflake Openflow, Snowpipe, or Fivetran as alternatives.</li>
                    <li><strong>Data Transformation:</strong> Jobs that transform data between internal layers. Their parallel jobs become dbt models, and their sequences Snowflake Tasks running dbt.</li>
                    <li><strong>Mixed: Ingestion + Transformation:</strong> Jobs combining external data ingestion with internal transformations. Decompose into separate Snowflake ingestion and dbt transformation layers.</li>
                    <li><strong>Configuration &amp; Control:</strong> Sequences focused on orchestration, notifications, routines or shell commands. Migrate to Snowflake Tasks and Snowflake Scripting.</li>
                    <li><strong>Unclassified:</strong> {AIM_ANALYSIS_NOTE}</li>
                </ul>
            </div>"""

    charts_html = _distribution_charts(classification_counts, complexity_counts, total)
    options = "".join(
        f'<option value="{html.escape(label)}">{html.escape(label)}</option>'
        for label in CLASSIFICATION_COLORS if label != UNCLASSIFIED
    )
    complexity_options = "".join(
        f'<option value="{label}">{label}</option>' for label in COMPLEXITY_COLORS if label != NO_COMPLEXITY
    )
    note = (
        print_note(
            f"The PDF lists about the first {ETL_TABLE_PRINT_PAGES} pages of the job table ({ETL_TABLE_PRINT_ROWS} rows). "
            "Stage Conversion Breakdown still prints in full."
        )
        if total > ETL_TABLE_PRINT_ROWS
        else ""
    )
    return f"""
    <section id="datastage-job-classification">
        <h2>Job Classification</h2>
        {status_html}
        {guide_html}
        {charts_html}

        <div style="margin: 1.5rem 0;">
            <input type="text" id="datastageJobSearch" placeholder="Search by job name..."
                   style="width: 100%; padding: 0.75rem; border: 1px solid #d1d5db; border-radius: 4px; margin-bottom: 0.75rem; font-size: 0.95rem;">
            <div style="display: flex; gap: 0.75rem; flex-wrap: wrap;">
                <select id="datastageKindFilter" style="padding: 0.75rem; border: 1px solid #d1d5db; border-radius: 4px; flex: 1; min-width: 160px;">
                    <option value="">All Job Kinds</option>
                    <option value="sequence">Sequence</option>
                    <option value="parallel">Parallel</option>
                </select>
                <select id="datastageClassificationFilter" style="padding: 0.75rem; border: 1px solid #d1d5db; border-radius: 4px; flex: 1; min-width: 200px;">
                    <option value="">All Classifications</option>{options}
                </select>
                <select id="datastageComplexityFilter" style="padding: 0.75rem; border: 1px solid #d1d5db; border-radius: 4px; flex: 1; min-width: 200px;">
                    <option value="">All Complexity Levels</option>{complexity_options}
                </select>
                <button onclick="resetDataStageFilters()" style="padding: 0.75rem 1.5rem; border: 1px solid #d1d5db; border-radius: 4px; background: white; cursor: pointer; font-weight: 600;">
                    Reset Filters
                </button>
            </div>
            <div id="datastageJobCount" style="margin-top: 0.75rem; color: #6b7280; font-size: 0.875rem;"></div>
        </div>
        {note}

        <table id="datastageJobTable">
            <thead>
                <tr>
                    <th style="width: 34%;">Job Name</th>
                    <th style="width: 10%; text-align: center;">Kind</th>
                    <th style="width: 24%;">Classification</th>
                    <th style="width: 14%; text-align: center;">Complexity</th>
                    <th style="width: 18%; text-align: center;">Indicators</th>
                </tr>
            </thead>
            <tbody>
                {rows_html}
            </tbody>
        </table>
    </section>
    """


def _job_row(job: dict, index: int, classification: str, complexity: str, analysis: str, has_detail_pages: bool) -> str:
    name = html.escape(job.get("name", "Unknown"))
    kind = job.get("kind", "")
    arrow = " \u2197" if has_detail_pages else ""
    chip = f'<span style="display: inline-block; background: #f3f4f6; padding: 0.25rem 0.5rem; border-radius: 4px; font-size: 0.85rem; font-weight: 500; color: #1f2937;">{name}{arrow}</span>'
    name_html = (
        f'<a href="{html.escape(_detail_href(job))}" target="_blank" style="text-decoration: none;">{chip}</a>'
        if has_detail_pages
        else chip
    )
    if analysis:
        text = html.escape(analysis if len(analysis) <= 500 else analysis[:497] + "...")
        tooltip = f'<div class="ai-tooltip"><div class="ai-tooltip-header">\U0001f916 AI Analysis</div><div class="ai-tooltip-content">{text}</div></div>'
    else:
        tooltip = f'<div class="ai-tooltip"><div class="ai-tooltip-pending">\u23F3 {MISSING_ANALYSIS}</div></div>'

    flags = job.get("flags", {})
    badges = "".join(
        f'<span style="display: inline-block; padding: 0.125rem 0.375rem; background: {background}; color: {color}; border-radius: 3px; font-size: 0.7rem; font-weight: 600; text-transform: uppercase; margin-right: 4px;">{label}</span>'
        for flag, label, background, color in (
            ("has_custom_code", "Custom Code", "#FEF2F2", "#DC2626"),
            ("has_exec_command", "Exec Command", "#FFFBEB", "#D97706"),
            ("has_unsupported_stages", "Unsupported", "#F3F4F6", "#6B7280"),
        )
        if flags.get(flag)
    )
    complexity_color = COMPLEXITY_COLORS.get(complexity, "#9ca3af")
    kind_label = "Sequence" if kind == SEQUENCE_KIND else "Parallel"
    return f"""
            <tr class="job-row{print_omit_class(index, ETL_TABLE_PRINT_ROWS)}" data-kind="{html.escape(kind)}" data-classification="{html.escape(classification)}" data-complexity="{html.escape(complexity)}" data-name="{html.escape(job.get('name', '').lower())}">
                <td style="position: relative;">{name_html}{tooltip}</td>
                <td style="text-align: center;"><span style="display: inline-block; background: {'#DBEAFE' if kind == SEQUENCE_KIND else '#EDE9FE'}; color: {'#1D4ED8' if kind == SEQUENCE_KIND else '#6D28D9'}; padding: 0.25rem 0.5rem; border-radius: 4px; font-size: 0.8rem; font-weight: 600;">{kind_label}</span></td>
                <td><span style="display: inline-block; background: #f3f4f6; padding: 0.25rem 0.5rem; border-radius: 4px; font-size: 0.85rem; font-weight: 500;">{html.escape(classification)}</span></td>
                <td style="text-align: center;"><span style="display: inline-block; background: #f3f4f6; color: {complexity_color}; padding: 0.25rem 0.5rem; border-radius: 4px; font-size: 0.85rem; font-weight: 600;">{html.escape(complexity)}</span></td>
                <td style="text-align: center;">{badges or '<span style="color: #d1d5db;">&mdash;</span>'}</td>
            </tr>
            """


def _safe_donut_legend(counts: dict[str, int], colors: dict[str, str], total: int) -> str:
    """The shared legend writes each label as markup, and a classification comes from the AI analysis JSON."""
    return _generate_donut_legend(
        {html.escape(label): count for label, count in counts.items()},
        {html.escape(label): color for label, color in colors.items()},
        total,
    )


def _distribution_charts(classification_counts: dict[str, int], complexity_counts: dict[str, int], total: int) -> str:
    classification = _ordered(classification_counts, CLASSIFICATION_COLORS)
    complexity = _ordered(complexity_counts, COMPLEXITY_COLORS)
    panels = "".join(
        f"""
                <div style="display: flex; flex-direction: column; align-items: center; flex: 1; min-width: 320px; max-width: 450px;">
                    <div style="font-size: 0.875rem; font-weight: 600; color: #475569; margin-bottom: 1rem; text-transform: uppercase; letter-spacing: 0.05em;">{title}</div>
                    <div style="display: flex; align-items: center; gap: 1.5rem;">
                        <div style="flex-shrink: 0;">{_generate_donut_chart_svg(counts, colors, size=150, center_label="entries")}</div>
                        <div style="flex: 1; min-width: 160px;">{_safe_donut_legend(counts, colors, total)}</div>
                    </div>
                </div>"""
        for title, counts, colors in (
            ("By Classification", classification, CLASSIFICATION_COLORS),
            ("By Complexity", complexity, COMPLEXITY_COLORS),
        )
    )
    return f"""
    <div style="margin: 1.5rem 0;">
        <h3 style="margin-bottom: 1rem; color: #1f2937;">Job Distribution</h3>
        <div class="chart-container" style="padding: 1.5rem 2rem;">
            <div style="display: flex; justify-content: space-evenly; align-items: stretch; flex-wrap: wrap; gap: 2rem;">{panels}
            </div>
        </div>
    </div>
    """


# ---------------------------------------------------------------------------
# Stage Conversion Breakdown
# ---------------------------------------------------------------------------


def _stage_breakdown_section(jobs: list[dict]) -> str:
    breakdown: dict[tuple[str, str], dict[str, int]] = {}
    for component in _workload_components(jobs):
        key = (component.get("subtype") or "Unknown", _component_type(component))
        counts = breakdown.setdefault(key, dict.fromkeys(STATUSES, 0))
        if component.get("status") in counts:
            counts[component["status"]] += 1

    if not any(sum(counts.values()) for counts in breakdown.values()):
        return """
        <section id="datastage-stage-breakdown">
            <h2>Stage Conversion Breakdown</h2>
            <div class="info-box">
                <p style="margin: 0; color: #64748B;">No stages with conversion status were found in the assessment data.</p>
            </div>
        </section>
        """

    rows_html = ""
    for (subtype, component_type), counts in sorted(breakdown.items(), key=lambda item: -sum(item[1].values())):
        total = sum(counts.values())
        if not total:
            continue
        success, partial, not_supported = (counts[status] / total * 100 for status in STATUSES)
        rows_html += f"""
            <tr class="component-row" data-component-name="{html.escape(subtype.lower())}" data-component-type="{component_type.lower()}">
                <td><code style="font-size: 0.85rem; background: #f3f4f6; padding: 0.25rem 0.5rem; border-radius: 4px;">{html.escape(subtype)}</code></td>
                <td style="text-align: center;"><span style="display: inline-block; background: #f3f4f6; font-weight: 500; font-size: 0.85rem; padding: 0.25rem 0.5rem; border-radius: 4px;">{component_type}</span></td>
                <td style="text-align: center; font-weight: 600;">{total}</td>
                <td style="text-align: center; color: #10b981; font-weight: 600;">{counts['Success']}</td>
                <td style="text-align: center; color: #f59e0b; font-weight: 600;">{counts['Partial']}</td>
                <td style="text-align: center; color: #ef4444; font-weight: 600;">{counts['NotSupported']}</td>
                <td>
                    <div style="display: flex; align-items: center; gap: 0.5rem;">
                        <div style="flex: 1; display: flex; height: 24px; border-radius: 4px; overflow: hidden; background: #f3f4f6;">
                            <div style="width: {success}%; background: #10b981;" title="Success: {success:.1f}%"></div>
                            <div style="width: {partial}%; background: #f59e0b;" title="Partial: {partial:.1f}%"></div>
                            <div style="width: {not_supported}%; background: #ef4444;" title="Not Supported: {not_supported:.1f}%"></div>
                        </div>
                        <span style="font-size: 0.75rem; color: #6b7280; min-width: 45px;">{success:.0f}%</span>
                    </div>
                </td>
            </tr>
            """

    totals = {status: sum(counts[status] for counts in breakdown.values()) for status in STATUSES}
    grand_total = sum(totals.values())
    success, partial, not_supported = (totals[status] / grand_total * 100 for status in STATUSES)
    return f"""
    <section id="datastage-stage-breakdown">
        <h2>Stage Conversion Breakdown</h2>
        <div class="info-box" style="background: linear-gradient(to right, #f0f9ff, #e0f2fe);">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 1rem;">
                <div>
                    <strong style="font-size: 1.1rem;">Overall Conversion Status</strong>
                    <p style="margin: 0.5rem 0 0 0; color: #475569;">Breakdown of all {grand_total:,} stages and activities by conversion readiness, each parallel job counted once</p>
                </div>
                <div style="display: flex; gap: 1.5rem;">
                    <div style="text-align: center;"><div style="font-size: 1.75rem; font-weight: bold; color: #10b981;">{success:.1f}%</div><div style="font-size: 0.75rem; color: #059669; text-transform: uppercase;">Success</div></div>
                    <div style="text-align: center;"><div style="font-size: 1.75rem; font-weight: bold; color: #f59e0b;">{partial:.1f}%</div><div style="font-size: 0.75rem; color: #d97706; text-transform: uppercase;">Partial</div></div>
                    <div style="text-align: center;"><div style="font-size: 1.75rem; font-weight: bold; color: #ef4444;">{not_supported:.1f}%</div><div style="font-size: 0.75rem; color: #dc2626; text-transform: uppercase;">Not Supported</div></div>
                </div>
            </div>
        </div>

        <div style="margin-top: 1.5rem;">
            <div style="display: flex; gap: 0.75rem; margin-bottom: 1rem;">
                <input type="text" id="datastageComponentSearch" placeholder="Search stages by type..."
                       style="flex: 1; padding: 0.75rem; border: 1px solid #d1d5db; border-radius: 4px; font-size: 0.95rem;">
                <select id="datastageTypeFilter" style="padding: 0.75rem; border: 1px solid #d1d5db; border-radius: 4px; font-size: 0.95rem; min-width: 180px;">
                    <option value="">All Types</option>
                    <option value="stage">Stage</option>
                    <option value="activity">Activity</option>
                </select>
            </div>
            <div id="datastageComponentCount" style="margin-bottom: 0.75rem; color: #6b7280; font-size: 0.875rem;"></div>
        </div>

        <table class="exclusion-table" id="datastageComponentTable">
            <thead>
                <tr>
                    <th style="width: 28%;">Stage Type</th>
                    <th style="width: 12%; text-align: center;">Type</th>
                    <th style="width: 8%; text-align: center;">Total</th>
                    <th style="width: 8%; text-align: center;">Success</th>
                    <th style="width: 8%; text-align: center;">Partial</th>
                    <th style="width: 10%; text-align: center;">Not Supported</th>
                    <th style="width: 26%;">Conversion Rate</th>
                </tr>
            </thead>
            <tbody>
                {rows_html}
            </tbody>
        </table>
    </section>
    """


# ---------------------------------------------------------------------------
# DAG pages
# ---------------------------------------------------------------------------


def _load_dag_graphs(analysis_path: Path) -> list[dict]:
    """The graphs of the DAG model generate wrote with the analysis JSON, or none when it is missing."""
    name = analysis_path.name
    if not name.startswith(ANALYSIS_PREFIX):
        return []
    model_path = analysis_path.with_name(DAG_MODEL_PREFIX + name[len(ANALYSIS_PREFIX):])
    try:
        return json.loads(model_path.read_text(encoding="utf-8")).get("graphs", [])
    except (OSError, ValueError) as exc:
        print(f"  DataStage DAG model not loaded ({model_path}): {exc}", file=sys.stderr)
        return []


def _known_status(status: object) -> str:
    """A node status the DAG page knows how to draw; anything else, from a tampered model, is Unknown."""
    return status if status in STATUSES else "Unknown"


def _write_dag_pages(graphs: list[dict], report_dir: Path) -> set[str]:
    """Writes one DAG page per job graph; returns the report-relative paths written."""
    written: set[str] = set()
    report_root = report_dir.resolve()
    for graph in graphs:
        output_file = graph.get("output_file")
        if not output_file or not graph.get("nodes"):
            continue
        nodes = [
            {
                "id": node["id"],
                "label": f"{node.get('label', node['id'])}\n[{node.get('subtype', 'Unknown')}]",
                "subtype": node.get("subtype", "Unknown"),
                "status": _known_status(node.get("status")),
                "color": InformaticaDagService.get_node_color(node.get("status", "")),
            }
            for node in graph["nodes"]
        ]
        is_sequence = graph.get("kind") == SEQUENCE_KIND
        page = InformaticaDagService.generate_dag_html(
            title=f"{'Sequence' if is_sequence else 'Parallel'} Job DAG - {graph.get('title', '')}",
            subtitle=graph.get("package_path", ""),
            nodes=nodes,
            edges=[{"from": edge["from"], "to": edge["to"]} for edge in graph.get("edges", [])],
            dag_type="control_flow" if is_sequence else "data_flow",
        )
        target = (report_dir / output_file).resolve()
        if not target.is_relative_to(report_root):
            print(f"  DataStage DAG page skipped, it is outside the report folder: {output_file}", file=sys.stderr)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page, encoding="utf-8")
        written.add(output_file)
    if written:
        print(f"  Generated {len(written)} DataStage DAG pages in: {report_dir / 'dags'}")
    return written


# ---------------------------------------------------------------------------
# Entry detail pages
# ---------------------------------------------------------------------------


def _write_job_detail_pages(
    jobs: list[dict], output_dir: Path, main_report_filename: str, written_dags: set[str], ai_not_requested: bool
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for job in jobs:
        page = _job_detail_html(job, main_report_filename, written_dags, ai_not_requested)
        (output_dir.parent / _detail_href(job)).write_text(page, encoding="utf-8")
    print(f"  Generated {len(jobs)} DataStage job detail pages in: {output_dir}")


def _dag_link(dag_file: str | None, written_dags: set[str], label: str) -> str:
    if not dag_file or dag_file not in written_dags:
        return ""
    return f"""<a href="../{html.escape(dag_file)}" target="_blank" class="dag-link">{html.escape(label)}</a>"""


def _job_detail_html(job: dict, main_report_filename: str, written_dags: set[str], ai_not_requested: bool) -> str:
    """One entry's standalone page: its AI analysis, the jobs it runs, its stages and its issues."""
    name = html.escape(job.get("name", "Unknown"))
    is_sequence = _is_sequence(job)
    classification = _classification(job)
    complexity = _complexity(job, ai_not_requested)
    analysis = _analysis_text(job)
    rows = _page_components(job)
    counts = _status_counts(rows)
    success_rate = _success_rate(counts)
    total = sum(counts.values())
    widths = {status: (counts[status] / total * 100 if total else 0) for status in STATUSES}

    analysis_html = (
        f'<div class="panel"><p style="margin: 0; white-space: pre-wrap;">{html.escape(analysis)}</p></div>'
        if analysis
        else f'<div class="panel" style="border-style: dashed; text-align: center; color: #94a3b8;">{MISSING_ANALYSIS}</div>'
    )

    not_supported = sorted({row.get("subtype") or "Unknown" for row in rows if row.get("status") == "NotSupported"})
    not_supported_html = (
        '<div style="display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 1rem;">'
        + "".join(f'<code class="chip">{html.escape(subtype)}</code>' for subtype in not_supported)
        + "</div>"
        if not_supported
        else ""
    )

    parallel_items = ""
    for parallel in job.get("parallel_jobs", []):
        metrics = parallel.get("metrics", {})
        rate = metrics.get("conversion_rates", {}).get("success_rate", 0)
        ewis = metrics.get("issue_counts", {}).get("total_ewis", 0)
        parallel_items += f"""
            <div class="list-item">
                <div style="flex: 1; min-width: 0;">
                    <div style="font-weight: 600;">{html.escape(parallel.get('name', ''))}</div>
                    <div class="muted">{metrics.get('total_stages', 0)} stages &middot; {rate:.0f}% success{f' &middot; <span style="color: #ef4444;">{ewis} EWIs</span>' if ewis else ''}</div>
                    <div class="muted"><code>{html.escape(parallel.get('converted_path') or 'no converted output recorded')}</code></div>
                </div>
                {_dag_link(parallel.get('dag_file'), written_dags, 'View DAG')}
            </div>"""
    parallel_html = parallel_items or '<div class="muted" style="text-align: center; padding: 1rem;">This entry runs no parallel jobs.</div>'

    child_html = "".join(
        f'<div class="list-item"><span style="font-weight: 600;">{html.escape(child.get("name", ""))}</span><code class="muted">{html.escape(child.get("path", ""))}</code></div>'
        for child in job.get("child_sequences", [])
    )

    component_rows = "".join(
        f"""<tr><td>{html.escape((component.get('full_name') or '').split('.')[-1])}</td><td><code>{html.escape(component.get('subtype', ''))}</code></td><td>{_component_type(component)}</td><td class="status-{html.escape(component.get('status', ''))}">{html.escape(component.get('status', ''))}</td><td style="text-align: center;">{component.get('issue_counts', {}).get('ewis', 0)}</td></tr>"""
        for component in _own_components(job)
    )

    issue_rows = "".join(
        f"""<tr><td><code>{html.escape(issue.get('code', ''))}</code></td><td>{html.escape(issue_type)}</td><td>{html.escape(issue.get('severity') or '')}</td><td>{html.escape(issue.get('description', ''))}</td></tr>"""
        for issue_type, issues in (job.get("issue_details") or {}).items()
        for issue in issues
    )

    flag_badges = "".join(
        f'<span class="flag">{label}</span>'
        for flag, label in (("has_custom_code", "Custom Code"), ("has_exec_command", "Exec Command"), ("has_unsupported_stages", "Unsupported Stages"))
        if job.get("flags", {}).get(flag)
    )
    rate_color = "#16a34a" if success_rate >= 90 else "#ca8a04" if success_rate >= 70 else "#dc2626"
    own_label = "Activities" if is_sequence else "Stages"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{name} - DataStage Job Detail</title>
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 0; background: #F8FAFC; color: #1E293B; line-height: 1.6; }}
        .content {{ max-width: 1100px; margin: 0 auto; padding: 2rem 2.5rem; }}
        .panel {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 1.25rem; color: #334155; }}
        .stats {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 0.75rem; margin: 1.5rem 0; }}
        .stat {{ background: white; border: 1px solid #e2e8f0; border-radius: 10px; padding: 1rem; text-align: center; }}
        .stat-value {{ font-size: 1.75rem; font-weight: 700; color: #0f172a; }}
        .stat-label {{ font-size: 0.75rem; color: #64748b; text-transform: uppercase; letter-spacing: 0.05em; }}
        .badge {{ display: inline-block; padding: 0.375rem 0.75rem; border-radius: 8px; font-weight: 600; font-size: 0.85rem; background: #f1f5f9; margin-right: 0.5rem; }}
        .flag {{ display: inline-block; padding: 0.25rem 0.5rem; border-radius: 6px; font-size: 0.75rem; font-weight: 600; color: #dc2626; background: #fef2f2; border: 1px solid #fecaca; margin-right: 0.375rem; text-transform: uppercase; }}
        .chip {{ padding: 0.375rem 0.75rem; background: #fef2f2; border: 1px solid #fecaca; border-radius: 6px; color: #991b1b; font-size: 0.8rem; }}
        .list-item {{ display: flex; align-items: center; justify-content: space-between; gap: 1rem; padding: 0.875rem 1rem; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 0.5rem; }}
        .muted {{ color: #64748b; font-size: 0.8rem; }}
        .dag-link {{ display: inline-block; padding: 0.5rem 0.875rem; background: linear-gradient(135deg, #8B5CF6, #7C3AED); color: white; text-decoration: none; border-radius: 6px; font-weight: 600; font-size: 0.8rem; white-space: nowrap; }}
        h2 {{ font-size: 1.125rem; margin: 2rem 0 1rem; }}
        table {{ width: 100%; border-collapse: collapse; background: white; border-radius: 8px; overflow: hidden; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }}
        thead {{ background: #29B5E8; color: white; }}
        th {{ padding: 0.75rem 1rem; text-align: left; font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.05em; }}
        td {{ padding: 0.625rem 1rem; border-bottom: 1px solid #e2e8f0; font-size: 0.85rem; }}
        .status-Success {{ color: #10b981; font-weight: 600; }}
        .status-Partial {{ color: #f59e0b; font-weight: 600; }}
        .status-NotSupported {{ color: #ef4444; font-weight: 600; }}
    </style>
</head>
<body>
    <div class="content">
        <a href="../{html.escape(main_report_filename)}" style="font-size: 0.875rem; color: #2563eb; text-decoration: none;">&larr; Back to Main Report</a>
        <section id="header" style="margin-top: 1rem; display: flex; justify-content: space-between; align-items: flex-start; gap: 2rem; flex-wrap: wrap;">
            <div>
                <h1 style="font-size: 1.75rem; margin: 0 0 0.5rem 0;">{name}</h1>
                <code style="background: #f1f5f9; padding: 0.375rem 0.75rem; border-radius: 6px; font-size: 0.8rem; color: #475569;">{html.escape(job.get('path', ''))}</code>
                <div style="margin-top: 0.75rem;">
                    <span class="badge">{'Sequence job' if is_sequence else 'Parallel job'}</span>
                    <span class="badge" style="color: {CLASSIFICATION_COLORS.get(classification, '#6b7280')};">{html.escape(classification)}</span>
                    <span class="badge" style="color: {COMPLEXITY_COLORS.get(complexity, '#6b7280')};">{html.escape(complexity)}</span>
                    {flag_badges}
                </div>
                <div class="muted" style="margin-top: 0.5rem;">Converted output: <code>{html.escape(job.get('converted_path') or 'none recorded')}</code></div>
            </div>
            {_dag_link(job.get('job_dag_file'), written_dags, 'View Job DAG')}
        </section>

        <section class="stats">
            <div class="stat"><div class="stat-value">{total}</div><div class="stat-label">Components</div></div>
            <div class="stat"><div class="stat-value">{len(_own_components(job))}</div><div class="stat-label">{own_label}</div></div>
            <div class="stat"><div class="stat-value">{len(job.get('parallel_jobs', []))}</div><div class="stat-label">Parallel Jobs</div></div>
            <div class="stat"><div class="stat-value">{len(job.get('child_sequences', []))}</div><div class="stat-label">Child Sequences</div></div>
            <div class="stat"><div class="stat-value" style="color: {rate_color};">{success_rate:.0f}%</div><div class="stat-label">Success Rate</div></div>
        </section>

        <section id="ai-analysis">
            <h2>AI Analysis</h2>
            {analysis_html}
            <div class="panel" style="margin-top: 1rem; background: white;">
                <div style="display: flex; justify-content: space-between; font-size: 0.8rem; margin-bottom: 0.5rem;">
                    <strong>Conversion Status</strong>
                    <span><span class="status-Success">{counts['Success']}</span> Success &middot; <span class="status-Partial">{counts['Partial']}</span> Partial &middot; <span class="status-NotSupported">{counts['NotSupported']}</span> Not Supported</span>
                </div>
                <div style="display: flex; height: 10px; border-radius: 5px; overflow: hidden; background: #f1f5f9;">
                    <div style="width: {widths['Success']}%; background: #22c55e;"></div>
                    <div style="width: {widths['Partial']}%; background: #f59e0b;"></div>
                    <div style="width: {widths['NotSupported']}%; background: #ef4444;"></div>
                </div>
                {not_supported_html}
            </div>
        </section>

        <section id="parallel-jobs">
            <h2>Parallel Jobs Run ({len(job.get('parallel_jobs', []))})</h2>
            {parallel_html}
        </section>

        {f'<section id="child-sequences"><h2>Child Sequences ({len(job.get("child_sequences", []))}), reviewed as their own entries</h2>{child_html}</section>' if child_html else ''}

        <section id="components">
            <h2>{own_label} ({len(_own_components(job))})</h2>
            <table>
                <thead><tr><th>Name</th><th>Type</th><th>Kind</th><th>Status</th><th style="text-align: center;">EWIs</th></tr></thead>
                <tbody>{component_rows or '<tr><td colspan="5" class="muted" style="text-align: center;">None</td></tr>'}</tbody>
            </table>
        </section>

        <section id="issues">
            <h2>Issues</h2>
            <table>
                <thead><tr><th>Code</th><th>Type</th><th>Severity</th><th>Description</th></tr></thead>
                <tbody>{issue_rows or '<tr><td colspan="4" class="muted" style="text-align: center;">None</td></tr>'}</tbody>
            </table>
        </section>
    </div>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Script and style
# ---------------------------------------------------------------------------


def _javascript() -> str:
    """Filters for the job and stage tables; every name is prefixed so the SSIS and Informatica tabs keep theirs."""
    return """
    (function() {
        function filterDataStageJobs() {
            const search = document.getElementById('datastageJobSearch')?.value.toLowerCase() || '';
            const kind = document.getElementById('datastageKindFilter')?.value || '';
            const classification = document.getElementById('datastageClassificationFilter')?.value || '';
            const complexity = document.getElementById('datastageComplexityFilter')?.value || '';
            const rows = document.querySelectorAll('#datastage-report .job-row');
            let visible = 0;
            rows.forEach(row => {
                const show = (row.getAttribute('data-name') || '').includes(search)
                    && (!kind || row.getAttribute('data-kind') === kind)
                    && (!classification || row.getAttribute('data-classification') === classification)
                    && (!complexity || row.getAttribute('data-complexity') === complexity);
                row.style.display = show ? '' : 'none';
                if (show) visible++;
            });
            const count = document.getElementById('datastageJobCount');
            if (count) count.textContent = `Showing ${visible} of ${rows.length} entries`;
        }

        function resetDataStageFilters() {
            ['datastageJobSearch', 'datastageKindFilter', 'datastageClassificationFilter', 'datastageComplexityFilter']
                .forEach(id => { const element = document.getElementById(id); if (element) element.value = ''; });
            filterDataStageJobs();
        }

        function filterDataStageComponents() {
            const search = document.getElementById('datastageComponentSearch')?.value.toLowerCase() || '';
            const type = document.getElementById('datastageTypeFilter')?.value || '';
            const rows = document.querySelectorAll('#datastage-report .component-row');
            let visible = 0;
            rows.forEach(row => {
                const show = (row.getAttribute('data-component-name') || '').includes(search)
                    && (!type || row.getAttribute('data-component-type') === type);
                row.style.display = show ? '' : 'none';
                if (show) visible++;
            });
            const count = document.getElementById('datastageComponentCount');
            if (count) count.textContent = `Showing ${visible} of ${rows.length} stage types`;
        }

        window.filterDataStageJobs = filterDataStageJobs;
        window.resetDataStageFilters = resetDataStageFilters;
        window.filterDataStageComponents = filterDataStageComponents;

        document.getElementById('datastageJobSearch')?.addEventListener('input', filterDataStageJobs);
        ['datastageKindFilter', 'datastageClassificationFilter', 'datastageComplexityFilter']
            .forEach(id => document.getElementById(id)?.addEventListener('change', filterDataStageJobs));
        document.getElementById('datastageComponentSearch')?.addEventListener('keyup', filterDataStageComponents);
        document.getElementById('datastageTypeFilter')?.addEventListener('change', filterDataStageComponents);

        window.addEventListener('load', function() {
            filterDataStageJobs();
            filterDataStageComponents();
        });
    })();
    """


def _css() -> str:
    """The Informatica tab's scoped styles, scoped to the DataStage tab and its job table."""
    return (
        _informatica_css()
        .replace("#informaticaWorkflowTable", "#datastageJobTable")
        .replace("#informatica-report", "#datastage-report")
        .replace(".workflow-row", ".job-row")
    )


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python generate_datastage_report_content.py <datastage_json_path>")
        sys.exit(1)

    content_html, js, css = generate_datastage_html_content(Path(sys.argv[1]))
    print("HTML Content Generated Successfully")
    print(f"HTML Length: {len(content_html)} characters")
    print(f"JS Length: {len(js)} characters")
    print(f"CSS Length: {len(css)} characters")
