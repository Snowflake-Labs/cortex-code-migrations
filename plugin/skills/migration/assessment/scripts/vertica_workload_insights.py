# Copyright 2026 Snowflake Inc.
# SPDX-License-Identifier: Apache-2.0

"""Render Vertica v_monitor.query_requests workload-insights HTML.

Vertica records no application name and serves one database per cluster, so the
artifact's `apps` rows carry per-schema counts (the first user schema of each
request's `search_path`) and the shared `wi-chart-apps` series plots schemas for
this dialect. `query_requests` has no returned-row count, so the long-running
table omits that column.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from redshift_workload_insights import (
    _errors_section,
    _long_running_section,
    _schema_correlation_section,
    _summary,
    _users_section,
)
from teradata_workload_insights import (
    _duration_section,
    _timeline_section,
    teradata_workload_insights_css,
)
from workload_insights_common import (
    _classification_section,
    _esc,
    _kpis,
    render_empty_analysis_pane,
    render_extract_pane,
)

_VERTICA_EXTRACT_COMMAND = """vsql -h <host> -U <user> -d <database> \\
  -A -F ',' -P footer=off -o query_requests.csv -c "
SELECT
    session_id,
    request_id,
    user_name,
    request_type,
    success,
    '\\"' || REPLACE(search_path::VARCHAR(1000), '\\"', '\\"\\"') || '\\"' AS search_path,
    start_timestamp,
    end_timestamp,
    request_duration_ms
FROM v_monitor.query_requests
WHERE is_executing = FALSE;"
"""


def _header() -> str:
    return """
<header class="wi-header">
  <h1>Query Logs Analysis</h1>
  <p class="wi-notice"><strong>Disclaimer:</strong> This report uses metadata only;
  no SQL text or error messages are read, stored, or shown. The extract contains
  no request (statement text) and no error details.</p>
  <p class="wi-blurb">Insights from the Vertica query logs extract
  provided for this project.</p>
</header>"""


def _how_to() -> str:
    return f"""
<h2 class="wi-how-to-title">How to get a query logs extract</h2>
<div class="journey-grid wi-how-to">
  <div class="journey-card wi-step"><div class="journey-badge">1</div>
    <div class="journey-card-body"><h3>Export the query history</h3>
      <p>Run this with <code>vsql</code>. Vertica keeps
      <code>v_monitor.query_requests</code> in the Data Collector, which is
      bounded by size rather than by days, so one export covers whatever the
      collector still holds. For a longer window, export on a schedule and pass
      every file to the assessment.</p>
      <p class="wi-notice"><strong>Have a DBA review and run this.</strong>
      <code>query_requests</code> shows only the current user's requests unless
      the account is <code>dbadmin</code> or holds the
      <code>SYSMONITOR</code> role, so run by anyone else the export succeeds
      and silently covers one user.</p>
      <p>The nine columns below are the whole extract: no statement text, no
      error details. The search path is read only to find the first user schema.
      Restrict access to the user and schema names on disk, and delete the files
      after ingest.</p>
      <div class="wi-script-actions"><button type="button" class="wi-copy-btn"
        data-wi-copy="wi-vertica-extract-sql">Copy</button></div>
      <pre id="wi-vertica-extract-sql">{_esc(_VERTICA_EXTRACT_COMMAND)}</pre></div></div>
  <div class="journey-card wi-step"><div class="journey-badge">2</div>
    <div class="journey-card-body"><h3>Re-run the assessment, then regenerate this report</h3>
      <pre>scai assessment workload-insights --input /path/to/query_requests.csv</pre>
      <p>Repeat <code>--input</code> to merge split exports.</p></div></div>
</div>
<h2 class="wi-how-to-title">What an extract adds to this report</h2>
<ul class="wi-unlocks">
  <li>Window, schemas, execution counts, duration mix, statement types, users,
  long-runners, and failures</li>
</ul>"""


def render_vertica_workload_insights_extract_html() -> str:
    """Render Vertica extract instructions for the Extract Log tab."""
    return render_extract_pane(_how_to())


def render_vertica_workload_insights_tab_html(
    payload: Mapping[str, Any] | None,
) -> str:
    """Render inner Vertica Workload Insights HTML from artifact values."""
    if not payload or not payload.get("found"):
        return render_empty_analysis_pane(_header())
    return f"""<div id="workload-insights-report" class="wi-pane" v-pre>
{_header()}
{_summary(payload, database_label="Schema")}
{_kpis(payload)}
{_duration_section(payload)}
{_timeline_section(payload)}
{_classification_section(payload)}
{_users_section(payload, apps_title="Top schemas (search_path)", users_title="Top users (user_name)")}
{_long_running_section(payload, database_label="Schema", show_rows=False)}
{_schema_correlation_section(payload, title="Schemas seen per user (search_path)", column="Schemas used")}
{_errors_section(payload)}
</div>"""


def vertica_workload_insights_css() -> str:
    """Return shared Teradata-layout styles for Vertica."""
    return teradata_workload_insights_css()
