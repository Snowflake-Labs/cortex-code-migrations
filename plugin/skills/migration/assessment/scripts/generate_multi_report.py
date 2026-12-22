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

"""
Generate Multi-Tab HTML Report for Migration Assessment

Creates an interactive HTML report with 4 tabs:
1. Dependencies Report (dependency analysis and object inventory)
2. Exclusion Report (object exclusion detection analysis)
3. Dynamic SQL Report (dynamic SQL pattern analysis)
4. SSIS Report (ETL assessment analysis)

Uses Vue.js 3, Chart.js, and Tailwind CSS following Snowflake styling.
"""

import argparse
import base64
import csv
import html as html_escape_module
import json
import os
import re
import sys
import tempfile
import time
import traceback
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_scripts_dir = str(Path(__file__).resolve().parent)
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)

from dynamic_sql_ewi_details import (  # noqa: E402
    DETAILS_BY_CODE as DSQL_EWI_DETAILS,
    FALLBACK_RECOMMENDATION as DSQL_EWI_FALLBACK_REC,
    FALLBACK_WHY as DSQL_EWI_FALLBACK_WHY,
    KPI_TOOLTIPS as DSQL_KPI_TOOLTIPS,
    enrich_ewi_details,
)
from snowconvert_reports.console_utils import DONE  # noqa: E402
from snowconvert_reports.ewi_heatmap import EWI_HEATMAP_CSS  # noqa: E402
from snowconvert_reports.services.assessment_metadata import (  # noqa: E402
    read_provided_inputs,
    resolve_assessment_name,
)

# Waves-generator modules (optional)
try:
    _waves_scripts = str(Path(__file__).parent.parent / 'waves-generator' / 'scripts')
    if _waves_scripts not in sys.path:
        sys.path.insert(0, _waves_scripts)
    from load_data_html_report import (
        load_issues_estimation,
        load_toplevel_code_units,
        load_toplevel_objects_estimation,
        find_estimation_reports,
        load_estimation_grand_totals,
        estimate_hours_for_object,
        load_missing_refs,
    )
    from generate_html_report import generate_html_report as generate_full_waves_report
    from snowconvert_reports import load_registry_entries, load_exclusion_findings_from_registry
    from snowconvert_reports.loaders.waves_json import PARAMETER_REF_CATEGORY, WavesJsonAdapter
    from snowconvert_reports.loaders.waves_from_registry import (
        is_udf_helper,
        is_wave_plan_entry,
        wave_plan_object_type,
    )
    WAVES_SUPPORT = True
except ImportError as e:
    print(f"Warning: Waves generator modules not available: {e}", file=sys.stderr)
    WAVES_SUPPORT = False

# SSIS report generator (optional)
try:
    from ssis_report import generate_ssis_html_content
    SSIS_SUPPORT = True
except ImportError as e:
    print(f"Warning: SSIS report generator not available: {e}", file=sys.stderr)
    SSIS_SUPPORT = False

# Informatica report generator (optional)
try:
    from informatica_report import generate_informatica_html_content
    INFORMATICA_SUPPORT = True
except ImportError as e:
    print(f"Warning: Informatica report generator not available: {e}", file=sys.stderr)
    INFORMATICA_SUPPORT = False

# DataStage report generator (optional)
try:
    from datastage_report import generate_datastage_html_content
    DATASTAGE_SUPPORT = True
except ImportError as e:
    print(f"Warning: DataStage report generator not available: {e}", file=sys.stderr)
    DATASTAGE_SUPPORT = False

# Anti-Patterns report generator (optional)
try:
    from anti_patterns_report import generate_anti_patterns_html_content
    ANTI_PATTERNS_SUPPORT = True
except ImportError as e:
    print(f"Warning: Anti-patterns report generator not available: {e}", file=sys.stderr)
    ANTI_PATTERNS_SUPPORT = False

# Data Lineage report generator (optional)
try:
    from data_lineage_report import generate_data_lineage_html_content
    DATA_LINEAGE_SUPPORT = True
except ImportError as e:
    print(f"Warning: Data lineage report generator not available: {e}", file=sys.stderr)
    DATA_LINEAGE_SUPPORT = False

try:
    from business_use_cases_report import BUSINESS_USE_CASES_CSS, render_business_use_cases_html
    from discovery_use_cases import USE_CASES_DIR, load_use_cases
    BUSINESS_USE_CASES_SUPPORT = True
except ImportError as e:
    print(f"Warning: Business use cases report generator not available: {e}", file=sys.stderr)
    BUSINESS_USE_CASES_SUPPORT = False
    USE_CASES_DIR = Path("artifacts") / "assessment" / "use-cases"

from conversion_issues_report import (
    conversion_issues_css,
    conversion_issues_initial_panel,
    load_conversion_issues,
    render_conversion_issues_nav,
    render_conversion_issues_tab,
)

# Effort estimation artifact loader and renderers
try:
    from effort_estimation import (
        effort_overrides_js as build_effort_overrides_js,
        load_effort_assessment,
        load_effort_overrides,
        render_effort_tab_html,
        render_overview_section_b_html,
    )
    EFFORT_SUPPORT = True
except ImportError as e:
    print(f"Warning: Effort estimation module not available: {e}", file=sys.stderr)
    EFFORT_SUPPORT = False

# Workload Insights artifact loader and renderer
try:
    from workload_insights_common import (
        is_workload_insights_dialect,
        load_workload_insights,
        workload_insights_chart_js,
        workload_insights_css,
    )
    from redshift_workload_insights import (
        redshift_workload_insights_css,
        render_redshift_workload_insights_extract_html,
        render_redshift_workload_insights_tab_html,
    )
    from vertica_workload_insights import (
        render_vertica_workload_insights_extract_html,
        render_vertica_workload_insights_tab_html,
        vertica_workload_insights_css,
    )
    from sqlserver_workload_insights import (
        render_workload_insights_extract_html,
        render_workload_insights_tab_html,
    )
    from teradata_workload_insights import (
        render_teradata_workload_insights_extract_html,
        render_teradata_workload_insights_tab_html,
        teradata_workload_insights_css,
    )
    WORKLOAD_INSIGHTS_SUPPORT = True
except ImportError as e:
    print(f"Warning: Workload insights module not available: {e}", file=sys.stderr)
    WORKLOAD_INSIGHTS_SUPPORT = False

# Testing phase tab (optional)
try:
    from snowconvert_reports.testing_readiness import load_testing_readiness
    from testing_report import generate_testing_html_content
    TESTING_SUPPORT = True
except ImportError as e:
    print(f"Warning: Testing phase generator not available: {e}", file=sys.stderr)
    TESTING_SUPPORT = False

# Data Migration & Validation phase tab (optional)
try:
    from snowconvert_reports.data_migration_readiness import (
        load_data_migration_readiness,
    )
    from data_migration_report import generate_data_migration_html_content
    DATA_MIGRATION_SUPPORT = True
except ImportError as e:
    print(f"Warning: Data migration phase generator not available: {e}", file=sys.stderr)
    DATA_MIGRATION_SUPPORT = False

# The Virtualization phase is built but withheld from every report: its panel has
# no authored guidance yet, and a phase that only names itself is worse than one
# the reader never sees. Flip to True once the copy is reviewed — the Teradata
# gate behind it stays exercised by test_multi_report_nav.py meanwhile.
VIRTUALIZATION_ENABLED = False

# Flip to False to hide Workload Insights from every supported report.
WORKLOAD_INSIGHTS_ENABLED = True

from pdf_print import (  # noqa: E402
    EXCLUSION_PRINT_PAGES,
    EXCLUSION_PRINT_ROWS,
    PRINT_CLIP_INCHES_PER_PAGE,
    print_note,
)

# Kept for tests that still import the old name; PDF now caps the whole table (~3 pages).
EXCLUSION_PRINT_ROWS_PER_CLASSIFICATION = EXCLUSION_PRINT_ROWS

def generate_ai_summary(summary: Dict, temp_staging: List, deprecated: List, testing: List) -> str:
    """Generate AI summary of the exclusion analysis"""
    total = summary.get('total_objects_found', 0)
    temp_count = len(temp_staging)
    deprec_count = len(deprecated)
    testing_count = len(testing)
    
    temp_pct = (temp_count / total * 100) if total > 0 else 0
    deprec_pct = (deprec_count / total * 100) if total > 0 else 0
    testing_pct = (testing_count / total * 100) if total > 0 else 0
    
    return f"""
    <p><strong>Analysis Overview:</strong></p>
    <p>This analysis examined <strong>{summary.get('total_files_analyzed', 0)} SQL files</strong> containing <strong>{total} database objects</strong>. 
    The analysis identified three key categories of objects that may require special attention during migration planning.</p>
    
    <p><strong>Temporary/Staging Objects ({temp_count} objects, {temp_pct:.1f}%):</strong></p>
    <p>Found <strong>{temp_count} temporary or staging objects</strong> that may not require migration. 
    These objects should be reviewed to determine if they can be excluded from the migration scope, potentially reducing migration effort.</p>
    
    <p><strong>Deprecated/Legacy Objects ({deprec_count} objects, {deprec_pct:.1f}%):</strong></p>
    <p>Identified <strong>{deprec_count} deprecated or legacy objects</strong> that should be considered for removal rather than migration. 
    These objects represent technical debt and should be prioritized for deprecation planning.</p>
    
    <p><strong>Testing Objects ({testing_count} objects, {testing_pct:.1f}%):</strong></p>
    <p>Detected <strong>{testing_count} objects</strong> with testing-related naming patterns (test, fake, mock, demo, sample). 
    These objects require manual review to determine their purpose and whether they should be included in the migration.</p>
    
    <p><strong>Recommendations:</strong></p>
    <ul style="margin-left: 20px; margin-top: 10px;">
        <li>Review temporary/staging objects to confirm they can be excluded from migration</li>
        <li>Plan deprecation strategy for deprecated/legacy objects before migration</li>
        <li>Investigate testing objects to determine their purpose and migration necessity</li>
        <li>Consider consolidating or removing duplicate objects with version numbers</li>
    </ul>
    """


def generate_type_filter_options(temp_staging: List, deprecated: List, testing: List) -> str:
    """Generate options for the type filter dropdown"""
    all_types = set()
    
    for obj in temp_staging + deprecated + testing:
        obj_type = obj.get('type', 'Unknown')
        if obj_type:
            all_types.add(obj_type)
    
    sorted_types = sorted(all_types)
    options = []
    for t in sorted_types:
        escaped_type = html_escape_module.escape(str(t))
        options.append(f'<option value="{escaped_type}">{escaped_type}</option>')
    
    return ''.join(options)


def generate_reason_filter_options(temp_staging: List, deprecated: List, testing: List) -> str:
    """Generate options for the reason filter dropdown"""
    all_reasons = set()
    
    for obj in temp_staging + deprecated + testing:
        matched_patterns = obj.get('matched_patterns', [])
        if matched_patterns:
            # Use the friendly alias so the dropdown matches what's shown in
            # the Reason column (e.g. ``old suffix`` instead of ``_old$``).
            label = _friendly_pattern(matched_patterns[0])
            if label:
                all_reasons.add(label)
    
    # Add duplicate files as a reason
    all_reasons.add('duplicate files')
    
    sorted_reasons = sorted(all_reasons)
    options = []
    for r in sorted_reasons:
        escaped_reason = html_escape_module.escape(str(r))
        options.append(f'<option value="{escaped_reason}">{escaped_reason}</option>')
    
    return ''.join(options)


def generate_schema_filter_options(temp_staging: List, deprecated: List, testing: List) -> str:
    """Generate options for the schema filter dropdown"""
    all_schemas = set()
    
    for obj in temp_staging + deprecated + testing:
        schema = obj.get('schema', 'Unknown')
        if schema:
            all_schemas.add(schema)
    
    sorted_schemas = sorted(all_schemas)
    options = []
    for s in sorted_schemas:
        escaped_schema = html_escape_module.escape(str(s))
        options.append(f'<option value="{escaped_schema}">{escaped_schema}</option>')
    
    return ''.join(options)


def generate_exclusion_table_rows(temp_staging: List, deprecated: List, testing: List, version_analysis: Dict = None, duplicate_objects: List = None) -> str:
    """Generate table rows for exclusion objects"""
    
    # Build version lookup from SCAI's version_groups. Each group has:
    #   production_version: {full_name, source_file, ...}
    #   all_versions:       [..., production_version, ...]   (includes production)
    #   version_count:      int
    version_lookup = {}
    if version_analysis:
        for group in version_analysis.get('version_groups', []):
            prod = group.get('production_version') or {}
            prod_name = prod.get('full_name', '')
            prod_file = prod.get('source_file', '')
            all_versions = group.get('all_versions', []) or []
            total_versions = group.get('version_count', len(all_versions))
            deprecated_versions = [
                v for v in all_versions if isinstance(v, dict) and v.get('full_name') != prod_name
            ]

            version_lookup[prod_name] = {
                'is_production': True,
                'total_versions': total_versions,
                'production_file': prod_file,
                'deprecated_versions': deprecated_versions,
            }
            for dep_obj in deprecated_versions:
                version_lookup[dep_obj.get('full_name', '')] = {
                    'is_production': False,
                    'production_version': prod_name,
                    'production_file': prod_file,
                    'total_versions': total_versions,
                }
    
    # Deduplicate objects across categories and combine reasons
    objects_by_name = {}
    
    # Process temp/staging objects
    for obj in temp_staging:
        full_name = obj.get('full_name', 'Unknown')
        if full_name not in objects_by_name:
            objects_by_name[full_name] = {
                'full_name': full_name,
                'schema': obj.get('schema', 'Unknown'),
                'type': obj.get('type', 'Unknown'),
                'file': _exclusion_obj_file(obj),
                'classifications': [],
                'matched_patterns': [],
                'raw': obj
            }
        objects_by_name[full_name]['classifications'].append('temp')
        objects_by_name[full_name]['matched_patterns'].extend(obj.get('matched_patterns', []))
    
    # Process deprecated objects
    for obj in deprecated:
        full_name = obj.get('full_name', 'Unknown')
        if full_name not in objects_by_name:
            objects_by_name[full_name] = {
                'full_name': full_name,
                'schema': obj.get('schema', 'Unknown'),
                'type': obj.get('type', 'Unknown'),
                'file': _exclusion_obj_file(obj),
                'classifications': [],
                'matched_patterns': [],
                'raw': obj
            }
        objects_by_name[full_name]['classifications'].append('deprecated')
        objects_by_name[full_name]['matched_patterns'].extend(obj.get('matched_patterns', []))
        # Keep deprecated raw for version lookup
        if 'deprecated' in objects_by_name[full_name]['classifications']:
            objects_by_name[full_name]['raw'] = obj
    
    # Process testing objects
    for obj in testing:
        full_name = obj.get('full_name', 'Unknown')
        if full_name not in objects_by_name:
            objects_by_name[full_name] = {
                'full_name': full_name,
                'schema': obj.get('schema', 'Unknown'),
                'type': obj.get('type', 'Unknown'),
                'file': _exclusion_obj_file(obj),
                'classifications': [],
                'matched_patterns': [],
                'raw': obj
            }
        objects_by_name[full_name]['classifications'].append('testing')
        objects_by_name[full_name]['matched_patterns'].extend(obj.get('matched_patterns', []))
    
    # Build all_objects list from deduplicated data
    all_objects = []
    classification_labels = {'temp': 'Temp/Staging', 'deprecated': 'Deprecated', 'testing': 'Testing'}
    classification_priority = {'deprecated': 0, 'temp': 1, 'testing': 2}  # Priority for primary classification
    
    for full_name, data in objects_by_name.items():
        # Sort classifications by priority and pick primary
        sorted_classifications = sorted(data['classifications'], key=lambda c: classification_priority.get(c, 99))
        primary_classification = sorted_classifications[0]
        
        # Combine classification labels
        combined_labels = ', '.join([classification_labels[c] for c in sorted_classifications])
        
        # Deduplicate matched patterns while preserving order
        seen_patterns = set()
        unique_patterns = []
        for p in data['matched_patterns']:
            if p not in seen_patterns:
                seen_patterns.add(p)
                unique_patterns.append(p)
        
        all_objects.append({
            'full_name': full_name,
            'schema': data['schema'],
            'type': data['type'],
            'file': data['file'],
            'classification': primary_classification,
            'classifications': sorted_classifications,  # All classifications for filtering
            'classification_label': combined_labels,
            'matched_patterns': unique_patterns,
            'raw': data['raw']
        })
    
    # Add duplicate objects — one row per unique object.
    # SCAI shape: {full_name, primary: {<obj>}, duplicates: [<obj>, ...], total_files}.
    # Each <obj> carries duplicate_info.{primary_file, all_files, is_primary}.
    if duplicate_objects:
        for dup_entry in duplicate_objects:
            full_name = dup_entry.get('full_name', 'Unknown')
            primary = dup_entry.get('primary', {}) or {}
            other_copies = dup_entry.get('duplicates', []) or []
            all_copies = [primary] + other_copies

            dup_info = primary.get('duplicate_info', {}) or {}
            all_files = dup_info.get('all_files') or [c.get('source_file', '') for c in all_copies]
            primary_file = dup_info.get('primary_file', primary.get('source_file', ''))

            all_dependencies = set()
            all_dependents = set()
            for copy in all_copies:
                all_dependencies.update(_exclusion_obj_dependencies(copy))
                all_dependents.update(_exclusion_obj_dependents(copy))

            # `raw` is consumed downstream — it must expose the file lists and the
            # combined dependency sets at the keys the renderer reads.
            combined_obj = dict(primary)
            combined_obj['all_files_for_object'] = all_files
            combined_obj['primary_file'] = primary_file
            combined_obj['all_dependencies'] = list(all_dependencies)
            combined_obj['all_dependents'] = list(all_dependents)

            all_objects.append({
                'full_name': full_name,
                'schema': primary.get('schema', 'Unknown'),
                'type': primary.get('type', 'Unknown'),
                'file': f"{len(all_files)} files",
                'classification': 'duplicate',
                'classification_label': 'Duplicate',
                'raw': combined_obj,
            })
    
    # Sort by classification, then by name
    all_objects.sort(key=lambda x: (x['classification'], x['full_name'].lower()))
    
    rows = []
    row_id = 0
    printed_rows = 0
    
    for obj in all_objects:
        full_name = html_escape_module.escape(str(obj['full_name']))
        schema = html_escape_module.escape(str(obj['schema']))
        obj_type = html_escape_module.escape(str(obj['type']))
        file_name = html_escape_module.escape(str(obj['file']))
        classification = obj['classification']
        classification_label = obj['classification_label']
        raw = obj['raw']
        printed_rows += 1
        print_class = ' print-omit' if printed_rows > EXCLUSION_PRINT_ROWS else ''
        
        # Get reason from matched patterns (use combined patterns if available, else from raw).
        # Patterns come straight from SCAI as regex strings; translate them to
        # the friendly labels used by the legacy report so users see, e.g.,
        # ``old suffix, versioned`` instead of ``_old$, _v\d+$``.
        matched_patterns = obj.get('matched_patterns') or raw.get('matched_patterns', [])
        if classification == 'duplicate':
            reason = 'duplicate files'
        elif matched_patterns:
            reason = _friendly_reason(matched_patterns) or 'other'
        else:
            reason = 'other'
        reason_display = html_escape_module.escape(str(reason))
        
        # Classification badge colors
        badge_class = f'classification-{classification}'
        
        # Build details content
        details_items = []
        
        # Version suggestion (from version analysis) - only for deprecated objects
        if classification == 'deprecated':
            obj_full_name = raw.get('full_name', '')
            if obj_full_name in version_lookup:
                ver_info = version_lookup[obj_full_name]
                if not ver_info['is_production']:
                    prod_version = html_escape_module.escape(ver_info['production_version'])
                    prod_file = html_escape_module.escape(ver_info.get('production_file', ''))
                    version_html = '<div class="refs-list">'
                    version_html += f'<div class="refs-item"><code>{prod_version}</code></div>'
                    if prod_file:
                        version_html += f'<div class="refs-item" style="font-size: 0.8rem; color: #64748B;">File: {prod_file}</div>'
                    version_html += '</div>'
                    details_items.append(f'''<div class="detail-item">
                        <span class="detail-label">Suggested Version:</span>
                        {version_html}
                    </div>''')
        
        # Duplicate-specific information (Source Files)
        if classification == 'duplicate':
            # Use data already computed by analyze_duplicate_objects()
            all_files = raw.get('all_files_for_object', [])
            primary_file = raw.get('primary_file', '')
            
            # Show all files - simple list with recommended marked
            if all_files:
                files_html = '<div class="duplicate-files-list">'
                for file_path in all_files:
                    escaped_path = html_escape_module.escape(str(file_path))
                    is_recommended = (file_path == primary_file)
                    recommended_tag = '<span class="file-recommended-tag">✓ Recommended</span>' if is_recommended else ''
                    
                    files_html += f'''<div class="duplicate-file-item">
                        <code class="file-path">{escaped_path}</code>
                        {recommended_tag}
                    </div>'''
                
                files_html += '</div>'
                details_items.append(f'''<div class="detail-item">
                    <span class="detail-label">Source Files:</span>
                    {files_html}
                </div>''')
        
        # References info - what this object depends on (unified for all categories).
        # Duplicates use the pre-aggregated `all_dependencies`; single-classification
        # rows fall through to the SCAI-native `dependencies.depends_on`.
        deps = raw.get('all_dependencies') or _exclusion_obj_dependencies(raw)
        if deps:
            deps_html = '<div class="refs-list">'
            for dep_name in deps[:10]:  # Show up to 10 items
                escaped_dep = html_escape_module.escape(str(dep_name))
                deps_html += f'<div class="refs-item"><code>{escaped_dep}</code></div>'
            if len(deps) > 10:
                deps_html += f'<div class="refs-item refs-more">... and {len(deps) - 10} more</div>'
            deps_html += '</div>'
            details_items.append(f'''<div class="detail-item">
                <span class="detail-label">References:</span>
                {deps_html}
            </div>''')
        
        # Referenced by info - what depends on this object (unified for all categories).
        refs = raw.get('all_dependents') or _exclusion_obj_dependents(raw)
        if refs:
            refs_html = '<div class="refs-list">'
            for ref_name in refs[:10]:  # Show up to 10 items
                escaped_ref = html_escape_module.escape(str(ref_name))
                refs_html += f'<div class="refs-item"><code>{escaped_ref}</code></div>'
            if len(refs) > 10:
                refs_html += f'<div class="refs-item refs-more">... and {len(refs) - 10} more</div>'
            refs_html += '</div>'
            details_items.append(f'''<div class="detail-item">
                <span class="detail-label">Referenced By:</span>
                {refs_html}
            </div>''')
        
        # Only build details HTML if there are items to show
        has_details = len(details_items) > 0
        details_html = ''
        if has_details:
            details_content = ''.join(details_items)
            details_html = f'''
            <tr class="details-row{print_class}" id="details-{row_id}" style="display: none;" data-classification="{classification}" data-type="{obj_type}">
                <td colspan="5" class="details-cell">{details_content}</td>
            </tr>'''
        
        # Show expand icon only if there are details
        expand_icon = '<span class="expand-icon">+</span>' if has_details else ''
        row_class = ('expandable' if has_details else '') + print_class
        onclick_attr = f'onclick="toggleDetails({row_id}, this)"' if has_details else ''
        
        # Get all classifications for filtering (comma-separated)
        all_classifications = obj.get('classifications', [classification])
        classifications_attr = ','.join(all_classifications)
        
        rows.append(f'''
            <tr data-classification="{classifications_attr}" data-type="{obj_type}" data-schema="{schema}" data-reason="{reason_display}" class="{row_class}" {onclick_attr}>
                <td class="name-cell">
                    <div class="object-name"><code>{full_name}</code> {expand_icon}</div>
                    <div class="object-file">{file_name}</div>
                </td>
                <td>{schema}</td>
                <td>{obj_type}</td>
                <td>{reason_display}</td>
                <td><span class="classification-badge {badge_class}">{classification_label}</span></td>
            </tr>
            {details_html}
        ''')
        row_id += 1
    
    return ''.join(rows)


def load_json_data(json_file: Path) -> Dict:
    """Load and parse JSON file"""
    if not json_file.exists():
        raise FileNotFoundError(f"JSON file not found: {json_file}")
    
    with open(json_file, 'r', encoding='utf-8') as f:
        return json.load(f)


def _exclusion_obj_file(obj: Dict) -> str:
    """File path for an exclusion object entry (SCAI: ``source_file``)."""
    return obj.get('source_file', 'Unknown') if isinstance(obj, dict) else 'Unknown'


def _exclusion_obj_dependencies(obj: Dict) -> List:
    """``depends_on`` list for an exclusion object entry (nested under ``dependencies``)."""
    if not isinstance(obj, dict):
        return []
    return obj.get('dependencies', {}).get('depends_on', []) or []


def _exclusion_obj_dependents(obj: Dict) -> List:
    """``depended_by`` list for an exclusion object entry (nested under ``dependencies``)."""
    if not isinstance(obj, dict):
        return []
    return obj.get('dependencies', {}).get('depended_by', []) or []


# Friendly aliases for the regex patterns SCAI emits in ``matched_patterns``.
# Keys mirror the regex strings produced by ``scai assessment object-exclusion``
# (and previously by the deleted ``object_exclusion_shared.NamingConventionAnalyzer``).
# Anything not in this table falls through to a small heuristic in
# ``_friendly_pattern`` so unknown SCAI patterns still render readably.
_PATTERN_DISPLAY_NAMES = {
    r'^#': 'local temp',
    r'##': 'global temp',
    r'^tmp_': 'tmp prefix',
    r'^temp_': 'temp prefix',
    r'_tmp$': 'tmp suffix',
    r'_temp$': 'temp suffix',
    r'^staging_': 'staging prefix',
    r'^stg_': 'stg prefix',
    r'_staging$': 'staging suffix',
    r'_stg$': 'stg suffix',
    r'^work_': 'work prefix',
    r'^wrk_': 'wrk prefix',
    r'_work$': 'work suffix',
    r'_wrk$': 'wrk suffix',
    r'^t_': 't prefix',
    r'scratch': 'scratch',
    r'interim': 'interim',
    r'landing': 'landing',
    r'\bstg\b': 'stg',
    r'_deprecated$': 'deprecated',
    r'_obsolete$': 'obsolete',
    r'_bak_\d{6,8}$': 'dated backup',
    r'_backup_\d{6,8}$': 'dated backup',
    r'_old_\d{6,8}$': 'dated old',
    r'_old_\d{4}$': 'year old',
    r'_bak$': 'bak suffix',
    r'_backup$': 'backup suffix',
    r'_old$': 'old suffix',
    r'_archive$': 'archive',
    r'_archived$': 'archived',
    r'_copy\d+$': 'numbered copy',
    r'_copy$': 'copy',
    r'_v\d+$': 'versioned',
    r'_bak_': 'bak infix',
    r'original.*bak': 'original backup',
    r'original_slow': 'original slow',
    r'^deprecated_': 'deprecated prefix',
    r'^obsolete_': 'obsolete prefix',
    r'^old_': 'old prefix',
    r'^bak_': 'bak prefix',
    r'^backup_': 'backup prefix',
    r'^archive_': 'archive prefix',
    r'_test$': 'test',
    r'_test_': 'test',
    r'_fake$': 'fake',
    r'_fake_': 'fake',
    r'^test_': 'test',
    r'^fake_': 'fake',
    r'_demo$': 'demo',
    r'_demo_': 'demo',
    r'^demo_': 'demo',
    r'_sample$': 'sample',
    r'_sample_': 'sample',
    r'^sample_': 'sample',
    r'_dummy$': 'dummy',
    r'_dummy_': 'dummy',
    r'^dummy_': 'dummy',
    r'_mock$': 'mock',
    r'_mock_': 'mock',
    r'^mock_': 'mock',
}


def _friendly_pattern(pattern: str) -> str:
    """Translate a SCAI ``matched_patterns`` entry into a user-facing label.

    SCAI emits raw regex strings (``_old$``, ``^temp_``, ``_v\\d+$``) and a
    ``schema: <name>`` marker for schema-level matches. The deleted Python
    analyzer used to translate these via ``PATTERN_DISPLAY_NAMES`` before
    storing them; the renderer now does that translation at display time so
    the table shows ``old suffix`` / ``versioned`` / ``scratch`` instead of
    leaking the regex syntax.
    """
    if not isinstance(pattern, str) or not pattern:
        return ''
    if pattern in _PATTERN_DISPLAY_NAMES:
        return _PATTERN_DISPLAY_NAMES[pattern]
    if pattern.startswith('schema: '):
        # ``schema: scratch`` -> ``scratch`` (matches the legacy display where
        # the schema name itself was the friendly label).
        return pattern[len('schema: '):].strip() or 'staging schema'
    return pattern


def _friendly_reason(matched_patterns: List[str]) -> str:
    """Join ``matched_patterns`` into a deduplicated, user-facing reason string."""
    seen = set()
    labels = []
    for pat in matched_patterns or []:
        label = _friendly_pattern(pat)
        if label and label not in seen:
            seen.add(label)
            labels.append(label)
    return ', '.join(labels)


def flatten_dynamic_sql_json(data: Dict) -> List[Dict]:
    """Flatten ``scai assessment sql-dynamic`` JSON into per-occurrence rows.

    SCAI emits a camelCase shape verified against the live CLI:

    ``{ metadata: {...}, codeUnits: { <id>: { codeUnitId, procedureName,
    fileName, codeUnitStartLine, linesOfCode, procedure,
    occurrences: [{id, line, issueCode, status, category, complexity, notes,
    generatedSql, sqlClassification}] } } }``

    Code-unit metadata fields live at the top of each code-unit entry (not
    nested under ``metadata`` like the legacy Python helper produced).
    The renderer expects snake_case keys, so we translate at flatten time.
    """
    flattened = []
    metadata = data.get('metadata') if isinstance(data.get('metadata'), dict) else {}
    catalog = metadata.get('ewiCatalog')
    code_units = data.get('codeUnits', {}) or {}

    for code_unit_id, cu_data in code_units.items():
        if not isinstance(cu_data, dict):
            continue
        procedure_source = cu_data.get('procedure', '') or ''
        procedure_name = cu_data.get('procedureName', '') or ''
        filename = cu_data.get('fileName', '') or ''
        code_unit_start_line = cu_data.get('codeUnitStartLine', 0) or 0
        lines_of_code = cu_data.get('linesOfCode', 0) or 0

        for occ in cu_data.get('occurrences', []) or []:
            # ``category`` is normally a list (SCAI stores pipe-separated input
            # as a list); accept a raw string for resilience.
            category_data = occ.get('category', [])
            if isinstance(category_data, str):
                category = [c.strip() for c in category_data.split('|') if c.strip()] if category_data else []
            elif isinstance(category_data, list):
                category = [str(c).strip() for c in category_data if str(c).strip()]
            else:
                category = []

            flattened.append({
                'id': occ.get('id'),
                'name': procedure_name,
                'filename': filename,
                'line': occ.get('line'),
                'procedure_name': procedure_name,
                'procedure_source': procedure_source,
                'code_unit_id': code_unit_id,
                'code_unit_start_line': code_unit_start_line,
                'lines_of_code': lines_of_code,
                'status': occ.get('status', 'PENDING'),
                'issue_code': occ.get('issueCode', '') or '',
                'category': category,
                'complexity': dynamic_sql_complexity_from_ewi(
                    occ.get('issueCode', '') or '',
                    catalog,
                ),
                'notes': occ.get('notes', '') or '',
                'generated_sql': occ.get('generatedSql', '') or '',
                'sql_classification': occ.get('sqlClassification', '') or '',
            })

    return flattened


def dynamic_sql_complexity_from_ewi(issue_code: Any, ewi_catalog: Optional[Dict]) -> str:
    """Map an occurrence's issue code to the engine catalog severity.

    Catalog severities are Critical, High, Medium, or Low. The report uses
    those tokens as complexity so code-unit max and filters stay the same.
    """
    catalog = ewi_catalog if isinstance(ewi_catalog, dict) else {}
    code = str(issue_code or '').strip()
    entry = catalog.get(code) if code else None
    if not isinstance(entry, dict):
        return ''
    severity = str(entry.get('severity') or '').strip().lower()
    if severity in ('critical', 'high', 'medium', 'low'):
        return severity
    return ''


def _is_pending_dynamic_sql_status(status: Any) -> bool:
    normalized = str(status or '').strip().upper()
    return normalized == '' or normalized == 'PENDING'


def dynamic_sql_pattern_chart_steps(
    flattened: List[Dict],
    ewi_catalog: Optional[Dict] = None,
) -> List[Dict]:
    """Bar-chart steps for unresolved-occurrence categories (engine EWIs).

    Same rows as the table: every occurrence, including PENDING, labelled with
    the catalog title (or the issue code when the title is missing).
    """
    return [
        {
            'label': row['title'],
            'count': row['count'],
            'code_unit_count': row['code_unit_count'],
            'percentage': row['percentage'],
        }
        for row in dynamic_sql_ewi_table_rows(flattened, ewi_catalog)
    ]


def dynamic_sql_ewi_table_rows(
    flattened: List[Dict],
    ewi_catalog: Optional[Dict],
) -> List[Dict]:
    """Count every occurrence by issue code and join engine catalog fields.

    Includes PENDING rows so generate-only reports are not empty.
    """
    catalog = ewi_catalog if isinstance(ewi_catalog, dict) else {}
    totals: Dict[str, int] = {}
    units: Dict[str, set] = {}
    for row in flattened or []:
        if not isinstance(row, dict):
            continue
        code = str(row.get('issue_code') or '').strip() or 'UNKNOWN'
        totals[code] = totals.get(code, 0) + 1
        units.setdefault(code, set()).add(str(row.get('code_unit_id') or 'unknown'))

    total = sum(totals.values())
    rows = []
    for code, count in totals.items():
        entry = catalog.get(code)
        if not isinstance(entry, dict):
            entry = {}
        details = enrich_ewi_details(code, entry)
        rows.append({
            'code': code,
            'title': str(entry.get('title') or code),
            'severity': str(entry.get('severity') or 'Unknown'),
            'description': str(entry.get('description') or ''),
            'what_it_is': details['what_it_is'],
            'why_flagged': details['why_flagged'],
            'snowflake_recommendation': details['snowflake_recommendation'],
            'doc_url': details['doc_url'],
            'count': count,
            'code_unit_count': len(units.get(code, set())),
            'percentage': round((count / total) * 1000) / 10 if total else 0.0,
        })
    rows.sort(key=lambda row: (-row['count'], row['code']))
    return rows


def load_waves_data(
    waves_json: Path,
    reports_dir: Path = None,
    registry_dir: Path = None,
):
    """Load dependency analysis data and generate HTML content for the Dependencies tab."""
    if not WAVES_SUPPORT:
        return None

    try:
        with tempfile.NamedTemporaryFile(mode='w', suffix='.html', encoding='utf-8', delete=False) as tmp:
            tmp_path = Path(tmp.name)

        # Determine the correct reports_dir to pass (should include SnowConvert if it exists)
        reports_dir_to_use = reports_dir
        if reports_dir:
            snowconvert_dir = Path(reports_dir) / 'SnowConvert'
            if snowconvert_dir.exists():
                reports_dir_to_use = snowconvert_dir

        # Generate the full waves report
        print(f"Generating waves HTML content...")
        report_path = generate_full_waves_report(
            waves_json=str(waves_json),
            output_path=str(tmp_path),
            reports_dir=str(reports_dir_to_use) if reports_dir_to_use else None,
            registry_dir=str(registry_dir) if registry_dir else None,
        )
        
        if not report_path or not Path(report_path).exists():
            print(f"Error: Failed to generate waves report")
            return None
        
        # Read the generated HTML and extract the main content
        with open(report_path, 'r', encoding='utf-8') as f:
            full_html = f.read()
        
        # Extract content: everything from container div to its closing tag (before final script tags)
        # Pattern: <div class="container">...(everything)...</div> (before the last <script>)
        match = re.search(r'<div class="container">(.*)</div>\s*<script>', full_html, re.DOTALL)
        if match:
            waves_html_content = match.group(1)  # Get everything inside container
        else:
            # Fallback: try to find container without requiring script after
            match = re.search(r'<div class="container">(.*)</div>', full_html, re.DOTALL)
            if match:
                waves_html_content = match.group(1)
            else:
                waves_html_content = "<p>Error: Could not extract waves content</p>"

        # Remove all <script> tags from HTML content (JavaScript will be added separately)
        waves_html_content = re.sub(r'<script>.*?</script>', '', waves_html_content, flags=re.DOTALL)

        # Extract sidebar navigation for in-page links
        sidebar_match = re.search(r'<nav class="side-nav"[^>]*>(.*?)</nav>', full_html, re.DOTALL)
        waves_sidebar_html = sidebar_match.group(1) if sidebar_match else ""
        
        # Extract ALL JavaScript sections for interactivity (there are multiple script blocks)
        js_matches = re.findall(r'<script>(.*?)</script>', full_html, re.DOTALL)
        raw_waves_js = '\n\n'.join(js_matches) if js_matches else ""
        
        # Add null checks for DOM element access to prevent errors in tabbed context
        # Replace getElementById and addEventListener calls with safe versions
        waves_js = raw_waves_js
        
        # Add safe getElementById wrapper
        waves_js = """
        // Safe DOM access helpers for tabbed context
        const safeGetElementById = (id) => {
            const el = document.getElementById(id);
            if (!el) console.warn(`Element with id '${id}' not found`);
            return el;
        };
        const safeAddEventListener = (elementId, event, handler) => {
            const el = document.getElementById(elementId);
            if (el) {
                el.addEventListener(event, handler);
            } else {
                console.warn(`Cannot add ${event} listener: element '${elementId}' not found`);
            }
        };
        
        """ + raw_waves_js
        
        try:
            tmp_path.unlink()
        except OSError:
            pass
        
        return {
            'html_content': waves_html_content,
            'sidebar_html': waves_sidebar_html,
            'javascript': waves_js,
            'has_content': True
        }
    
    except Exception as e:
        print(f"Error loading waves data: {e}", file=sys.stderr)
        traceback.print_exc()
        return None


def generate_waves_html_content(waves_info: Dict) -> tuple:
    """Generate HTML content, sidebar, and JavaScript for waves report tab.

    Returns: (html_content, sidebar_html, javascript)
    """
    if not waves_info or not waves_info.get('has_content'):
        return ("", "", "")

    return (waves_info['html_content'], waves_info.get('sidebar_html', ''), waves_info['javascript'])


MISSING_REASON_NO_DEPENDENTS = "No recorded dependents"
MISSING_REASON_DEPENDENTS_OUT_OF_SCOPE = "No in-scope dependents"


def _shared_refs_to_overview(shared_result: Dict) -> Dict:
    """Convert the shared missing-refs loader contract into the Overview UI contract."""
    missing_set = shared_result.get('missing_objects', set()) or set()
    dependents_map = shared_result.get('dependents', {}) or {}
    without_callers = shared_result.get('missing_without_callers', {}) or {}
    details = shared_result.get('details', []) or []
    data_source = shared_result.get('data_source', 'none')
    warning_msg = shared_result.get('warning') or ''

    if not missing_set and not details:
        return {
            'missing_objects': [],
            'summary': {},
            'error': warning_msg or None,
            'source': data_source,
        }

    missing_objects = []
    for missing_name in sorted(missing_set, key=lambda x: str(x).lower()):
        dependent_rows = dependents_map.get(missing_name, [])
        callers = sorted({
            str(item.get('caller', '')).strip()
            for item in dependent_rows
            if str(item.get('caller', '')).strip()
        })
        row = {
            'referenced': missing_name,
            'callers': callers,
            'dependants_count': len(callers),
            'reference_count': len(dependent_rows),
        }
        if missing_name in without_callers:
            row['reason'] = (
                MISSING_REASON_DEPENDENTS_OUT_OF_SCOPE
                if without_callers[missing_name]
                else MISSING_REASON_NO_DEPENDENTS
            )
        missing_objects.append(row)

    return {
        'missing_objects': missing_objects,
        'summary': {
            'total_missing': len(missing_objects),
            'total_references': len(details),
        },
        'source': data_source,
    }


def load_missing_objects_for_overview(
    waves_json: Path = None,
    snowconvert_reports_dir: Path = None,
    registry_dir: Path = None,
) -> Dict:
    """Load missing objects for the Overview tab.

    Delegates to :func:`load_missing_refs` (registry-first, CSV fallback)
    and converts the result into the Overview UI contract.
    """
    shared_result = load_missing_refs(
        registry_dir=registry_dir,
        reports_dir=snowconvert_reports_dir,
    )
    overview = _shared_refs_to_overview(shared_result)

    data_source = overview.get('source', 'none')
    count = len(overview.get('missing_objects', []))
    if count:
        print(f"  Found {count} missing objects (source={data_source})")
    elif overview.get('error'):
        print(f"Warning: {overview['error']}", file=sys.stderr)

    return overview


# What each object total counts. The steps read the registry with different
# rules, so every total names its own rule instead of a bare "objects".
WAVE_PLAN_TOTAL_SCOPE = "Every object in the wave plan, missing references included"
EXCLUSION_TOTAL_SCOPE = "Every registered object of a known type, in scope or not"

# The Workload Inventory table's rows, in display order: (key, label). The
# dashboard renders the same rows (``INVENTORY_ROWS`` in overview.rs).
WORKLOAD_INVENTORY_ROWS = (
    ("database", "Database"),
    ("schema", "Schema"),
    ("table", "Table"),
    ("view", "View"),
    ("function", "Function"),
    ("procedure", "Stored Procedure"),
    ("etl", "ETL"),
    ("other", "Other"),
)
OTHER_ROW_TOOLTIP = (
    "Objects that don't fall into the other types. This includes objects your code "
    "references that were not in the files provided (missing references), and "
    "objects of an unrecognised type."
)
FULLY_CONVERTED_TOOLTIP = "The conversion was done using AIM deterministic engine."

# Keyed by the name without case, spaces or underscores, so a registry
# ``externalTable``, a waves ``EXTERNALTABLE`` and an effort ``External Table``
# land in the same row.
_INVENTORY_ROW_OF_TYPE = {
    "database": "database",
    "schema": "schema",
    "table": "table",
    "externaltable": "table",
    "temporaltable": "table",
    "view": "view",
    "materializedview": "view",
    "dynamicview": "view",
    "function": "function",
    "procedure": "procedure",
    "etl": "etl",
    # The effort artifact's ETL types.
    "ssispackage": "etl",
    "informaticapowercentermapping": "etl",
}


def _inventory_row_of_type(object_type: str) -> str:
    """The inventory row a waves ``category`` or an effort ``ddl_summary`` type
    counts under. Missing references, parameter references, scripts and any
    type without a row of its own are ``other``."""
    key = (object_type or "").lower().replace(" ", "").replace("_", "")
    return _INVENTORY_ROW_OF_TYPE.get(key, "other")


# Effort categories the C# calculator drops (EffortEstimateCalculator.SkipCategories
# and the Informatica workflows RegistryEffortInventory.CategoryFor leaves out).
_EFFORT_SKIPPED_TYPES = frozenset({"index", "joinindex", "flowcontrol", "outofscope", "sessionbatchcontrol"})


def _inventory_row_of_entry(entry: dict) -> Optional[str]:
    """The inventory row a wave-plan registry entry counts under, as its waves
    category does (missing references and scripts are Other), or ``None`` for a
    parameter reference: the inventory has no such row and leaves them out."""
    kind = entry.get("kind")
    if kind == "parameterizedReference":
        return None
    if entry.get("isMissing"):
        return "other"
    if kind == "etl":
        return "etl"
    if kind == "script":
        return "other"
    return _inventory_row_of_type(wave_plan_object_type(entry))


def _effort_row_of_entry(entry: dict) -> Optional[str]:
    """The inventory row the effort artifact counts *entry* under, or ``None``
    when it prices no such object: RegistryEffortInventory.Project (in scope, not
    missing) and CategoryFor (SSIS packages and Informatica mappings are ETL,
    BTEQ scripts Other, else the target's object type before the source's)."""
    if not entry.get("inScope") or entry.get("isMissing"):
        return None
    source = entry.get("source") or {}
    target = entry.get("target") or {}
    platform = (source.get("platform") or "").lower()
    source_type = (source.get("objectType") or "").lower()
    if entry.get("kind") == "etl":
        if platform == "ssis" or (platform == "informatica" and source_type == "mapping"):
            return "etl"
        if platform == "informatica" and source_type == "workflow":
            return None
    if entry.get("kind") == "script" and (source.get("format") or "").lower() == "bteq":
        return "other"
    object_type = target.get("objectType") or source.get("objectType")
    if not object_type:
        return None
    key = object_type.lower().replace(" ", "").replace("_", "")
    if key in _EFFORT_SKIPPED_TYPES:
        return None
    return _inventory_row_of_type(object_type)


def inventory_membership(entries: list[dict]) -> dict[str, tuple[frozenset, frozenset, int]]:
    """Per inventory row, the registry ids the row counts, the other ids the
    effort artifact counts under it, and how many generated helper functions it
    prices there. A row's Fully Converted is the artifact's only when the first
    two are the same objects (equal sizes alone can pair different members);
    helpers are the one difference allowed, as the wave plan leaves them out."""
    counted: dict[str, set] = {key: set() for key, _ in WORKLOAD_INVENTORY_ROWS}
    priced: dict[str, set] = {key: set() for key, _ in WORKLOAD_INVENTORY_ROWS}
    helpers: dict[str, int] = {key: 0 for key, _ in WORKLOAD_INVENTORY_ROWS}
    for entry in entries:
        unit_id = entry.get("id")
        if not unit_id:
            continue
        row = _inventory_row_of_entry(entry) if is_wave_plan_entry(entry) else None
        if row is not None:
            counted[row].add(unit_id)
        effort_row = _effort_row_of_entry(entry)
        if effort_row is None:
            continue
        if is_udf_helper(entry):
            helpers[effort_row] += 1
        else:
            priced[effort_row].add(unit_id)
    return {
        key: (frozenset(counted[key]), frozenset(priced[key]), helpers[key]) for key, _ in WORKLOAD_INVENTORY_ROWS
    }


def _effort_by_row(effort_summary: dict | None) -> dict[str, tuple[int, int, int, bool]] | None:
    """``(objects, priced, fully_converted, leaves_out_helpers)`` per inventory
    row, summed from the effort artifact's ``ddl_summary``. Objects counts every
    object it holds, generated helpers and pending ones included. Priced and
    fully converted are its source pair (C#'s ``source_total`` and
    ``source_fully_converted``), which leaves the generated helpers out; an
    artifact written before that pair gives ``total`` and ``fully_converted``,
    helpers included, and ``leaves_out_helpers`` is ``False``. ``None`` without
    an artifact, or for one written before ``fully_converted`` (its shares
    counted converted objects)."""
    ddl = (effort_summary or {}).get("ddl_summary")
    if not isinstance(ddl, dict) or not all("fully_converted" in st for st in ddl.values()):
        return None
    has_source = all("source_total" in st and "source_fully_converted" in st for st in ddl.values())
    priced_key, converted_key = ("source_total", "source_fully_converted") if has_source else ("total", "fully_converted")
    rows: dict[str, tuple[int, int, int, bool]] = {}
    for object_type, stats in ddl.items():
        key = _inventory_row_of_type(object_type)
        objects, priced, converted, _ = rows.get(key, (0, 0, 0, has_source))
        rows[key] = (
            objects + int(stats.get("total") or 0) + int(stats.get("pending_count") or 0),
            priced + int(stats.get(priced_key) or 0),
            converted + int(stats.get(converted_key) or 0),
            has_source,
        )
    return rows


def workload_inventory_rows(
    inventory_categories: dict[str, int],
    effort_summary: dict | None,
    membership: dict[str, tuple[frozenset, frozenset, int]] | None = None,
) -> list[dict]:
    """The Workload Inventory rows: the wave plan's objects per row (missing
    references under Other, from ``WavesJsonAdapter.inventory_categories``), and
    the effort artifact's fully converted share of that row's priced source
    objects (``source_fully_converted / source_total`` over the row's types,
    from :func:`_effort_by_row`), as a fraction of one. Parameter references have no row.

    Fully Converted is ``None`` when nothing in the row is priced yet, when an
    artifact written before the source fields priced helpers under the row
    (its share counts them), or unless the registry shows
    the artifact counted exactly the row's objects (``membership``, from
    :func:`inventory_membership`) and the artifact's own count of them agrees:
    a share of other objects would not belong to the row. Generated helper
    functions are the one difference allowed in the count, and the source
    pair leaves them out of the share, as the row's count leaves them out.
    """
    counts: dict[str, int] = {}
    for category, count in (inventory_categories or {}).items():
        if category == PARAMETER_REF_CATEGORY:
            continue
        key = _inventory_row_of_type(category)
        counts[key] = counts.get(key, 0) + count
    effort = _effort_by_row(effort_summary)
    rows = []
    for key, label in WORKLOAD_INVENTORY_ROWS:
        count = counts.get(key, 0)
        fully_converted_pct = None
        helpers = 0
        if effort is not None and membership is not None:
            counted, priced_ids, helpers = membership.get(key, (frozenset(), frozenset(), 0))
            objects, priced, converted, leaves_out_helpers = effort.get(key, (0, 0, 0, True))
            same_objects = counted == priced_ids and len(counted) == count and objects == count + helpers
            # An artifact without the source pair counts the helpers in its share.
            if same_objects and (leaves_out_helpers or helpers == 0) and priced > 0:
                fully_converted_pct = converted / priced
        rows.append({"type": key, "label": label, "count": count, "fully_converted_pct": fully_converted_pct})
    return rows


def _format_share(fraction: float) -> str:
    """A fraction of one as "83.8%": half up on the exact binary value, as the
    page's JavaScript toFixed(1) rounds the same share on the dashboard."""
    return f"{Decimal(fraction * 100).quantize(Decimal('0.1'), ROUND_HALF_UP)}%"


def _inventory_chip_parts(total_objects: int, effort_summary: dict | None) -> tuple[str, str]:
    """The banner's two values: Total Objects ("1,260") and the fully converted
    share ("83.8%"), the artifact's ``ddl_auto_pct``, or an em dash without one."""
    share = "\u2014"
    if _effort_by_row(effort_summary) is not None and effort_summary.get("ddl_auto_pct") is not None:
        share = _format_share(effort_summary["ddl_auto_pct"])
    return f"{total_objects:,}", share


def _render_inventory_table(rows: list[dict]) -> str:
    esc = html_escape_module.escape
    body = ""
    for row in rows:
        label = esc(row["label"])
        if row["type"] == "other":
            label = f'<span class="inventory-tip" data-tooltip="{esc(OTHER_ROW_TOOLTIP, quote=True)}">{label}</span>'
        pct = row["fully_converted_pct"]
        converted = "\u2014" if pct is None else _format_share(pct)
        body += f"""
                        <tr data-inventory-row="{row['type']}">
                            <td>{label}</td>
                            <td class="ctr">{row['count']:,}</td>
                            <td class="ctr">{converted}</td>
                        </tr>"""
    return f"""
                <div class="effort-table-wrap">
                    <table class="effort-table">
                        <thead>
                            <tr>
                                <th>Object Type</th>
                                <th class="ctr">Count</th>
                                <th class="ctr">Fully Converted</th>
                            </tr>
                        </thead>
                        <tbody>{body}
                        </tbody>
                    </table>
                </div>"""


def _render_workload_inventory(
    overview_stats: dict, total_objects: int, effort_summary: dict | None = None
) -> str:
    """The Workload Inventory: an info banner with Total Objects and the fully
    converted share, then the fixed rows as two side-by-side tables. Without a waves JSON
    the total is the exclusion count; with one, the rows' sum, so parameter
    references are out of it as they are out of the rows."""
    overview_stats = overview_stats or {}
    rows = workload_inventory_rows(
        overview_stats.get('inventory_categories', {}),
        effort_summary,
        overview_stats.get('inventory_membership'),
    )
    if overview_stats.get('inventory_categories'):
        total = sum(row["count"] for row in rows)
    else:
        total = overview_stats.get('total_objects', total_objects)
    half = (len(rows) + 1) // 2
    total_value, share_value = _inventory_chip_parts(total, effort_summary)
    esc = html_escape_module.escape
    return f"""
            <div class="workload-inventory">
                <div class="inventory-chip">
                    <span><strong>Total Objects:</strong> {esc(total_value)}</span>
                    <span aria-hidden="true">·</span>
                    <span><strong>Fully converted</strong><span class="info-icon" tabindex="0" role="img" aria-label="{esc(FULLY_CONVERTED_TOOLTIP, quote=True)}">i<span class="tooltip">{esc(FULLY_CONVERTED_TOOLTIP)}</span></span>: {esc(share_value)}</span>
                </div>
                <div class="inventory-tables">{_render_inventory_table(rows[:half])}{_render_inventory_table(rows[half:])}
                </div>
            </div>"""


def load_overview_stats(
    waves_json: Path,
    snowconvert_reports_dir: Path = None,
    registry_dir: Path = None,
) -> Dict:
    """Load overview statistics from waves analysis.

    Returns dict with object counts by type, total waves, external tables count, source dialect, etc.
    """
    stats = {
        'total_objects': 0,
        'total_waves': 0,
        'objects_by_type': {},
        'inventory_categories': {},
        'conversion_stats': {'Success': 0, 'Partial': 0, 'NotSupported': 0},
        'external_tables_count': 0,
        'source_dialect': ''
    }

    if not waves_json:
        return stats

    try:
        adapter = WavesJsonAdapter(Path(waves_json))
    except (FileNotFoundError, ValueError) as exc:
        print(f"Warning: Could not load waves JSON: {exc}", file=sys.stderr)
        return stats

    counts = adapter.conversion_status_counts()
    stats["total_objects"] = adapter.total_objects()
    stats["total_waves"] = adapter.total_waves()
    stats["objects_by_type"] = adapter.objects_by_type()
    stats["inventory_categories"] = adapter.inventory_categories()
    stats["conversion_stats"] = {
        "Success":      counts.get("Success", 0),
        "Partial":      counts.get("Requires Attention", 0),
        "NotSupported": counts.get("Not Supported", 0),
    }
    stats["temporal_tables_count"] = adapter.temporal_tables_count()
    stats["temporal_table_names"] = adapter.temporal_table_names()

    # The inventory's registry membership and the external tables count, when there is a registry.
    if registry_dir:
        try:
            _entries = load_registry_entries(Path(registry_dir))
            stats['inventory_membership'] = inventory_membership(_entries)
            external_count = sum(
                1 for e in _entries
                if e.get("inScope", False)
                and not e.get("isMissing", False)
                and e.get("source", {}).get("objectType", "").upper() == "EXTERNAL TABLE"
            )
            stats['external_tables_count'] = external_count
            if external_count > 0:
                print(f"  - External tables: {external_count} found (from registry)")
        except Exception as e:
            print(f"Warning: Could not load external tables from registry: {e}", file=sys.stderr)

    # Always read source dialect (and external tables if not from registry)
    # from TopLevelCodeUnits CSV — it contains SourceLanguage which the
    # registry does not provide.
    if snowconvert_reports_dir:
        toplevel_csv = _find_toplevel_code_units_csv(snowconvert_reports_dir)
        if toplevel_csv:
            try:
                csv_external_count = 0
                dialect = ''
                with open(toplevel_csv, 'r', encoding='utf-8-sig') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        category = row.get('Category', '').strip()
                        if category == 'EXTERNAL TABLE':
                            csv_external_count += 1
                        if not dialect:
                            dialect = row.get('SourceLanguage', '').strip()
                if not registry_dir:
                    stats['external_tables_count'] = csv_external_count
                stats['source_dialect'] = dialect
                if dialect:
                    print(f"  - Source dialect: {dialect}")
            except Exception as e:
                print(f"Warning: Could not load TopLevelCodeUnits: {e}", file=sys.stderr)

    return stats


def _find_toplevel_code_units_csv(snowconvert_reports_dir: Path) -> Path:
    """Find the TopLevelCodeUnits CSV in the SnowConvert reports directory."""
    reports_dir = Path(snowconvert_reports_dir)
    dirs_to_try = [reports_dir]
    snowconvert_subdir = reports_dir / 'SnowConvert'
    if snowconvert_subdir.exists():
        dirs_to_try.append(snowconvert_subdir)

    for search_dir in dirs_to_try:
        for pattern in ['TopLevelCodeUnits.NA.csv', 'TopLevelCodeUnits.*.csv']:
            matches = list(search_dir.glob(pattern))
            if matches:
                return matches[0]
    return None


def _conversion_issues_artifact(project_dir: Path = None, conversion_issues_json: Path = None) -> Dict:
    """Load the stable artifact. A missing file is an empty tab, not a failure."""
    path = conversion_issues_json
    if path is None and project_dir is not None:
        path = Path(project_dir) / "artifacts" / "assessment" / "conversion-issues.json"
    return load_conversion_issues(path)


def _planning_tab(tab_id: str, body: str) -> str:
    return (
        f'<div class="tab-content" :class="{{active: activeTab === \'{tab_id}\'}}">'
        + body
        + "</div>"
    )


APP_VERSION_ENV = "AIM_APP_VERSION"


def build_version_label(plugin_version: Optional[str] = None) -> str:
    """Which build produced this report, for the journey hero: ``AIM App version {v}`` or ``AIM Plugin version {v}``.

    ``AIM_APP_VERSION`` is set on the process AIM runs (``aim serve``, and the
    ``scai`` it starts), so it names the installed app build. Without it, the
    plugin version ``scai`` was given names the build. Neither gives ``""``,
    and the hero shows no pill. Nothing on the machine is looked up: the HTML
    keeps what the generating process knew.
    """
    app_version = os.environ.get(APP_VERSION_ENV, "").strip()
    if app_version:
        return f"AIM App version {app_version}"
    plugin_version = (plugin_version or "").strip()
    if plugin_version:
        return f"AIM Plugin version {plugin_version}"
    return ""


def generated_at_label(when: Optional[datetime] = None) -> str:
    """When this HTML was written, for the journey hero beside the build pill."""
    stamp = when or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    else:
        stamp = stamp.astimezone(timezone.utc)
    return f"Generated {stamp.strftime('%Y-%m-%d %H:%M')} UTC"


def generate_multi_report(
    output_file: Path,
    exclusion_json: Path = None,
    dynamic_sql_json: Path = None,
    waves_json: Path = None,
    snowconvert_reports_dir: Path = None,
    registry_dir: Path = None,
    ssis_json: Path = None,
    anti_patterns_json: Path = None,
    informatica_json: Path = None,
    informatica_source_dir: Path = None,
    datastage_json: Path = None,
    effort_estimates_json: Path = None,
    workload_insights_json: Path = None,
    data_lineage_json: Path = None,
    use_cases_dir: Path = None,
    project_dir: Path = None,
    conversion_issues_json: Path = None,
    plugin_version: Optional[str] = None,
) -> None:
    """Generate multi-tab HTML report"""
    started = time.perf_counter()

    # Load data
    exclusion_data = None
    dynamic_sql_data = None
    waves_info = None
    default_tab = 'exclusion'
    initial_active_tab = 'journey'
    initial_discovery_tab = 'lineage'

    if exclusion_json:
        print(f"Loading exclusion data from {exclusion_json}...")
        exclusion_data = load_json_data(exclusion_json)
        default_tab = 'exclusion'

    if dynamic_sql_json:
        print(f"Loading dynamic SQL data from {dynamic_sql_json}...")
        dynamic_sql_data = load_json_data(dynamic_sql_json)
        if not exclusion_json:
            default_tab = 'dynamic-sql'

    output_file = Path(output_file)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    if waves_json:
        print(f"Loading waves data from {waves_json}...")
        waves_info = load_waves_data(
            waves_json,
            snowconvert_reports_dir,
            registry_dir=registry_dir,
        )
        if waves_info:
            if not exclusion_json and not dynamic_sql_json:
                default_tab = 'waves'
        else:
            print(f"ERROR: Waves data failed to load from {waves_json}. The Waves tab will be missing from the report.", file=sys.stderr)
            # If waves was the only requested data source, this is a hard failure
            if not exclusion_json and not dynamic_sql_json and not ssis_json and not informatica_json and not datastage_json and not anti_patterns_json and not workload_insights_json:
                raise ValueError(f"Failed to load waves data and no other data sources were provided")
    
    # Load SSIS data
    ssis_data = None
    has_ssis = False
    if ssis_json and SSIS_SUPPORT:
        print(f"Loading SSIS data from {ssis_json}...")
        try:
            ssis_data = load_json_data(ssis_json)
            has_ssis = True
            if not exclusion_json and not dynamic_sql_json and not waves_info:
                default_tab = 'etl'
        except Exception as e:
            print(f"Warning: Could not load SSIS data: {e}", file=sys.stderr)

    # The Overview counts ETL units from the waves JSON (registry); hand the
    # SSIS ones to the ETL Report so it counts and lists the same packages.
    ssis_registry_packages = None
    if has_ssis and waves_json and WAVES_SUPPORT:
        try:
            ssis_registry_packages = WavesJsonAdapter(Path(waves_json)).ssis_packages()
        except (FileNotFoundError, ValueError) as exc:
            print(f"Warning: Could not read SSIS packages from waves JSON: {exc}", file=sys.stderr)

    # Load Informatica data
    informatica_data = None
    has_informatica = False
    if informatica_json and INFORMATICA_SUPPORT:
        print(f"Loading Informatica data from {informatica_json}...")
        try:
            informatica_data = load_json_data(informatica_json)
            has_informatica = True
            if not exclusion_json and not dynamic_sql_json and not waves_info and not ssis_data:
                default_tab = 'etl'
        except Exception as e:
            print(f"Warning: Could not load Informatica data: {e}", file=sys.stderr)

    # Load DataStage data
    datastage_data = None
    has_datastage = False
    if datastage_json and DATASTAGE_SUPPORT:
        print(f"Loading DataStage data from {datastage_json}...")
        try:
            datastage_data = load_json_data(datastage_json)
            has_datastage = True
            if not exclusion_json and not dynamic_sql_json and not waves_info and not ssis_data and not informatica_data:
                default_tab = 'etl'
        except Exception as e:
            print(f"Warning: Could not load DataStage data: {e}", file=sys.stderr)

    # Load Anti-Patterns data
    has_anti_patterns = False
    if anti_patterns_json and ANTI_PATTERNS_SUPPORT:
        print(f"Loading anti-patterns data from {anti_patterns_json}...")
        try:
            has_anti_patterns = Path(anti_patterns_json).is_file()
            if has_anti_patterns and not exclusion_json and not dynamic_sql_json and not waves_info and not ssis_data and not informatica_data and not datastage_data:
                default_tab = 'overview'
                initial_active_tab = 'discovery'
                initial_discovery_tab = 'optimization'
        except Exception as e:
            print(f"Warning: Could not load anti-patterns data: {e}", file=sys.stderr)
            has_anti_patterns = False

    # Data Lineage: counts as a first-class data source (an explicit or
    # discovered artifact that exists is enough), but the tab itself always
    # renders regardless -- a missing or malformed artifact renders the
    # module's own empty state rather than omitting the tab. See the
    # unconditional generate_data_lineage_html_content() call below.
    has_data_lineage = False
    if data_lineage_json and DATA_LINEAGE_SUPPORT:
        has_data_lineage = Path(data_lineage_json).is_file()
        if (
            has_data_lineage
            and not exclusion_json
            and not dynamic_sql_json
            and not waves_info
            and not ssis_data
            and not informatica_data
            and not datastage_data
            and not has_anti_patterns
        ):
            default_tab = 'overview'

    effort_assessment = None
    if effort_estimates_json and EFFORT_SUPPORT:
        print(f"Loading effort estimates data from {effort_estimates_json}...")
        effort_assessment = load_effort_assessment(effort_estimates_json)
        if effort_assessment:
            print(
                f"  - Effort estimates: {effort_assessment['summary']['total_estimated_hours']:,.1f} "
                f"hours ({effort_assessment['source_dialect']})"
            )

    workload_insights_payload = None
    if workload_insights_json and WORKLOAD_INSIGHTS_SUPPORT:
        print(f"Loading workload insights data from {workload_insights_json}...")
        workload_insights_payload = load_workload_insights(workload_insights_json)

    effort_overrides = {}
    effort_artifact_name = ""
    if effort_assessment:
        effort_artifact_name = Path(effort_estimates_json).name
        overrides_path = Path(effort_estimates_json).parent / "effort-overrides.json"
        effort_overrides = load_effort_overrides(overrides_path)
        override_count = len(effort_overrides.get("band_rates") or {}) + len(
            effort_overrides.get("flat_hours") or {}
        )
        if override_count:
            print(f"  - Effort overrides: {override_count} from {overrides_path.name}")

    business_use_cases_html = ""
    has_business_use_cases = False
    if BUSINESS_USE_CASES_SUPPORT:
        use_cases_artifact = None
        if use_cases_dir:
            print(f"Loading business use cases from {use_cases_dir}...")
            use_cases_artifact = load_use_cases(use_cases_dir)
            if use_cases_artifact is not None:
                use_cases_artifact["provided"] = read_provided_inputs(project_dir)
            if use_cases_artifact is None:
                print(
                    f"Warning: {use_cases_dir} has no usable candidates.json and review.json; "
                    "the business use cases report omits them.",
                    file=sys.stderr,
                )
        has_business_use_cases = use_cases_artifact is not None
        business_use_cases_html = _planning_tab(
            "business-use-cases",
            render_business_use_cases_html(use_cases_artifact or {"useCases": []}),
        )

    if not exclusion_data and not dynamic_sql_data and not waves_info and not ssis_data and not informatica_data and not datastage_data and not has_anti_patterns and not effort_estimates_json and not workload_insights_json and not has_data_lineage and not has_business_use_cases:
        raise ValueError("At least one data source (exclusion, dynamic SQL, waves, SSIS, Informatica, DataStage, anti-patterns, effort estimates, workload insights, data lineage, or business use cases) must be provided")

    # Process exclusion data — schema produced by `scai assessment object-exclusion`
    # is the single source of truth; field names below match that schema directly.
    exclusion_summary = exclusion_data.get('summary', {}) if exclusion_data else {}
    # Once the registry write-back fully succeeds, `scai assessment object-exclusion`
    # omits the per-category arrays below and sets detail_location: "registry" — the
    # registry (not this JSON) is now the source of truth for that detail. Absent key
    # means an older/pre-change JSON, which always carried full detail.
    detail_location = exclusion_data.get('detail_location', 'json') if exclusion_data else 'json'

    if exclusion_data and detail_location == 'registry' and registry_dir and WAVES_SUPPORT:
        findings = load_exclusion_findings_from_registry(registry_dir)
        temp_staging = findings['temp_staging']
        deprecated = findings['deprecated']
        testing = findings['testing']
        duplicate_objects = findings['duplicates']
        version_analysis = findings['version_analysis']
    elif exclusion_data and detail_location == 'registry':
        print(
            "Warning: exclusion JSON indicates detail lives in the registry, but no "
            "--registry-dir/--project-dir was provided (or registry loaders are "
            "unavailable). Overview counts will still be correct (read from summary); "
            "the Flagged Objects table will be empty.",
            file=sys.stderr,
        )
        temp_staging, deprecated, testing, duplicate_objects, version_analysis = ([], [], [], [], {})
    else:
        temp_staging = exclusion_data.get('temp_staging_objects', []) if exclusion_data else []
        deprecated = exclusion_data.get('deprecated_legacy_objects', []) if exclusion_data else []
        testing = exclusion_data.get('testing_objects', []) if exclusion_data else []
        duplicate_objects = exclusion_data.get('duplicates', []) if exclusion_data else []
        version_analysis = exclusion_data.get('version_analysis', {}) if exclusion_data else {}

    # Adaptive mode flag
    is_adaptive = bool(exclusion_data and ('discovered_patterns' in exclusion_data or 'analysis_mode' in exclusion_data))

    total_objects_excl = exclusion_summary.get('total_objects_found', 0)
    # Prefer summary's pre-computed counts over len() so Overview cards stay correct
    # even in the degraded (registry detail_location, no registry_dir) fallback above.
    temp_count = exclusion_summary.get('temp_staging_objects_count', len(temp_staging))
    deprec_count = exclusion_summary.get('deprecated_legacy_objects_count', len(deprecated))
    testing_count = exclusion_summary.get('testing_objects_count', len(testing))
    
    # Use pre-computed unique count from summary (number of unique objects with duplicates)
    duplicate_count = exclusion_summary.get('unique_duplicate_objects_count', 0)
    
    flagged_count = temp_count + deprec_count + testing_count + duplicate_count
    
    temp_pct = (temp_count / flagged_count * 100) if flagged_count > 0 else 0
    deprec_pct = (deprec_count / flagged_count * 100) if flagged_count > 0 else 0
    testing_pct = (testing_count / flagged_count * 100) if flagged_count > 0 else 0
    duplicate_pct = (duplicate_count / flagged_count * 100) if flagged_count > 0 else 0
    
    ai_summary = generate_ai_summary(exclusion_summary, temp_staging, deprecated, testing) if exclusion_data else ""
    
    # Prepare exclusion export data (tag each object with its category)
    def tag_objects_for_export(objects: List, category: str) -> List:
        """Tag objects with category for CSV export"""
        result = []
        for obj in objects:
            obj_copy = obj.copy()
            obj_copy['category'] = category
            if 'customer_decision' not in obj_copy:
                obj_copy['customer_decision'] = 'Pending Review'
            result.append(obj_copy)
        return result
    
    all_objects_for_export = (
        tag_objects_for_export(temp_staging, 'Temporary/Staging') +
        tag_objects_for_export(deprecated, 'Deprecated/Legacy') +
        tag_objects_for_export(testing, 'Testing') +
        tag_objects_for_export(duplicate_objects, 'Duplicate')
    )
    
    # Process dynamic SQL data
    flattened_dynamic_sql = flatten_dynamic_sql_json(dynamic_sql_data) if dynamic_sql_data else []
    dynamic_sql_meta = dynamic_sql_data.get('metadata', {}) if dynamic_sql_data else {}
    # Load overview and missing objects data
    overview_stats = None
    missing_objects_data = None
    if waves_json:
        print(f"Loading overview statistics from {waves_json}...")
        overview_stats = load_overview_stats(
            waves_json,
            snowconvert_reports_dir=snowconvert_reports_dir,
            registry_dir=registry_dir,
        )

    # Load missing objects from SnowConvert reports or waves analysis
    if waves_json or snowconvert_reports_dir or registry_dir:
        print(f"Loading missing objects data...")
        missing_objects_data = load_missing_objects_for_overview(
            waves_json,
            snowconvert_reports_dir,
            registry_dir=registry_dir,
        )
        print(f"  - Missing objects: {len(missing_objects_data.get('missing_objects', []))} references found")

    if overview_stats:
        print(f"  - Overview: {overview_stats.get('total_objects', 0)} objects in {overview_stats.get('total_waves', 0)} waves")

    # If overview lacks source_dialect, fall back to the dialect SCAI records on
    # the dynamic SQL artifact (``sourceLanguage`` in the camelCase schema).
    if overview_stats and not overview_stats.get('source_dialect'):
        scai_lang = dynamic_sql_meta.get('sourceLanguage') or dynamic_sql_meta.get('source_language')
        if scai_lang:
            overview_stats['source_dialect'] = scai_lang
            print(f"  - Using source dialect from SQL Dynamic: {scai_lang}")

    # Set default tab to overview if available
    if waves_json:
        default_tab = 'overview'

    # Testing readiness must be derived here, not in the template: the template
    # is render-only and cannot reach the filesystem.
    testing_readiness = None
    if TESTING_SUPPORT:
        testing_readiness = load_testing_readiness(
            registry_dir,
            (overview_stats or {}).get('source_dialect', ''),
        )

    # Same rule for the data migration phase, which additionally reads the DDL
    # the registry points at.
    data_migration_readiness = None
    if DATA_MIGRATION_SUPPORT:
        data_migration_readiness = load_data_migration_readiness(
            registry_dir,
            (overview_stats or {}).get('source_dialect', ''),
        )
    
    print(f"Processed data:")
    if exclusion_data:
        print(f"  - Exclusion: {len(all_objects_for_export)} objects from {len(exclusion_data.get('summary', {}).get('objects_by_schema', []))} schemas")
    if dynamic_sql_data:
        print(f"  - Dynamic SQL: {len(flattened_dynamic_sql)} occurrences from {len(dynamic_sql_data.get('codeUnits', {}))} code units")
    if waves_info:
        print(f"  - Waves: HTML content generated successfully")
    
    # Generate HTML
    json_data_dynamic_str = json.dumps(flattened_dynamic_sql, ensure_ascii=False)
    json_data_exclusion_str = json.dumps(all_objects_for_export, ensure_ascii=False)
    
    html_content = generate_html_template(
        default_tab=default_tab,
        has_exclusion=exclusion_data is not None,
        has_dynamic_sql=dynamic_sql_data is not None,
        has_waves=waves_info is not None,
        waves_info=waves_info,
        has_ssis=has_ssis,
        ssis_json=ssis_json if has_ssis else None,
        ssis_registry_packages=ssis_registry_packages,
        has_anti_patterns=has_anti_patterns,
        anti_patterns_json=anti_patterns_json if has_anti_patterns else None,
        data_lineage_json=data_lineage_json,
        has_informatica=has_informatica,
        informatica_json=informatica_json if has_informatica else None,
        informatica_source_dir=informatica_source_dir,
        informatica_registry_dir=registry_dir,
        has_datastage=has_datastage,
        datastage_json=datastage_json if has_datastage else None,
        output_file=output_file,
        dynamic_sql_meta=dynamic_sql_meta,
        exclusion_summary=exclusion_summary,
        is_adaptive=is_adaptive,
        temp_count=temp_count,
        deprec_count=deprec_count,
        testing_count=testing_count,
        duplicate_count=duplicate_count,
        flagged_count=flagged_count,
        temp_pct=temp_pct,
        deprec_pct=deprec_pct,
        testing_pct=testing_pct,
        duplicate_pct=duplicate_pct,
        total_objects_excl=total_objects_excl,
        version_analysis=version_analysis,
        temp_staging=temp_staging,
        deprecated=deprecated,
        testing=testing,
        duplicate_objects=duplicate_objects,
        json_data_exclusion=json_data_exclusion_str,
        json_data_dynamic=json_data_dynamic_str,
        overview_stats=overview_stats,
        missing_objects_data=missing_objects_data,
        effort_assessment=effort_assessment,
        workload_insights_payload=workload_insights_payload,
        effort_overrides=effort_overrides,
        effort_artifact_name=effort_artifact_name,
        testing_readiness=testing_readiness,
        data_migration_readiness=data_migration_readiness,
        assessment_name=resolve_assessment_name(project_dir),
        build_version=build_version_label(plugin_version),
        generated_at=generated_at_label(),
        initial_active_tab=initial_active_tab,
        initial_discovery_tab=initial_discovery_tab,
        project_dir=project_dir,
        conversion_issues_artifact=_conversion_issues_artifact(project_dir, conversion_issues_json),
        business_use_cases_html=business_use_cases_html,
        business_use_cases_css=BUSINESS_USE_CASES_CSS if BUSINESS_USE_CASES_SUPPORT else "",
    )
    
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(html_content)

    archive_dir = None
    zip_path = None
    try:
        _waves_scripts = str(Path(__file__).parent.parent / "waves-generator" / "scripts")
        if _waves_scripts not in sys.path:
            sys.path.insert(0, _waves_scripts)
        from report_pages import publish_shareable_report

        archive_dir, zip_path = publish_shareable_report(
            output_file.parent,
            extra_files={output_file.name},
        )
    except Exception as exc:
        print(f"Warning: could not archive/zip the report folder: {exc}", file=sys.stderr)
    
    print(f"\n{DONE} Multi-tab HTML report generated successfully!")
    print(f"  Output: {output_file}")
    print(f"  Size: {output_file.stat().st_size:,} bytes")
    for sidecar in (
        output_file.parent / "discovery.html",
        output_file.parent / "overview.html",
        output_file.parent / "dependencies.html",
        output_file.parent / "exclusion.html",
        output_file.parent / "conversion-issues.html",
        output_file.parent / "dynamic-sql.html",
        output_file.parent / "etl.html",
        output_file.parent / "effort-estimates.html",
        output_file.parent / "data-migration.html",
        output_file.parent / "testing.html",
        output_file.parent / "print.html",
    ):
        if sidecar.is_file():
            print(f"  {sidecar.name}: {sidecar.stat().st_size:,} bytes")
    if archive_dir:
        print(f"  Snapshot: {archive_dir}")
    if zip_path:
        print(f"  Zip: {zip_path}")
    print(f"  Elapsed: {time.perf_counter() - started:.1f}s")
    print(f"\nOpen the report in your browser:")
    print(f"  open {output_file}")


def _empty_tab(tab_id: str, extra_class: str = "") -> str:
    cls = f"tab-content {extra_class}".strip()
    return (
        f'            <div class="{cls}" '
        f":class=\"{{active: activeTab === '{tab_id}'}}\"></div>\n"
    )


def _section_href(tab: str, home: str) -> str:
    if tab == "journey":
        return home
    from report_pages import SECTION_FILES

    return SECTION_FILES[tab]


def generate_html_template(
    default_tab: str,
    has_exclusion: bool,
    has_dynamic_sql: bool,
    has_waves: bool,
    waves_info: Dict,
    has_ssis: bool,
    ssis_json: Path,
    has_informatica: bool,
    informatica_json: Path,
    informatica_source_dir: Path,
    informatica_registry_dir: Path,
    output_file: Path,
    dynamic_sql_meta: Dict,
    exclusion_summary: Dict,
    is_adaptive: bool,
    temp_count: int,
    deprec_count: int,
    testing_count: int,
    duplicate_count: int,
    flagged_count: int,
    temp_pct: float,
    deprec_pct: float,
    testing_pct: float,
    duplicate_pct: float,
    total_objects_excl: int,
    version_analysis: Dict,
    temp_staging: List,
    deprecated: List,
    testing: List,
    duplicate_objects: List,
    json_data_exclusion: str,
    json_data_dynamic: str,
    overview_stats: Dict = None,
    missing_objects_data: Dict = None,
    has_anti_patterns: bool = False,
    anti_patterns_json: Path = None,
    has_datastage: bool = False,
    datastage_json: Path = None,
    data_lineage_json: Path = None,
    effort_assessment: Dict = None,
    workload_insights_payload: Dict = None,
    effort_overrides: Dict = None,
    effort_artifact_name: str = "",
    testing_readiness: Any = None,
    data_migration_readiness: Any = None,
    assessment_name: str = "",
    build_version: str = "",
    generated_at: str = "",
    ssis_registry_packages: Optional[List[Dict[str, str]]] = None,

    initial_active_tab: str = "journey",
    initial_discovery_tab: str = "lineage",
    project_dir: Path = None,
    conversion_issues_artifact: Dict = None,
    business_use_cases_html: str = "",
    business_use_cases_css: str = "",
) -> str:
    """Generate the complete HTML template"""
    home_href = Path(output_file).name if output_file else "index.html"
    dynamic_sql_meta_json = json.dumps(dynamic_sql_meta or {}, ensure_ascii=False)
    
    logo_base64 = ""
    resources_dir = Path(__file__).parent.parent / "resources"
    logo_name = "snowflake_logo_sidebar"
    # Search order: SVG preferred, PNG fallback
    logo_candidates = [
        (resources_dir / "svg" / f"{logo_name}.svg", "image/svg+xml"),
        (resources_dir / "images" / f"{logo_name}.png", "image/png"),
    ]
    for logo_path, mime_type in logo_candidates:
        if logo_path.exists():
            try:
                with open(logo_path, 'rb') as f:
                    logo_base64 = f"data:{mime_type};base64,{base64.b64encode(f.read()).decode()}"
                break
            except Exception as e:
                pass

    # Load SVG logos as text
    snowflake_logo_svg = ""

    snowflake_logo_path = resources_dir / "svg" / "snowflake-logo.svg"

    try:
        if snowflake_logo_path.exists():
            with open(snowflake_logo_path, 'r', encoding='utf-8') as f:
                snowflake_logo_svg = f.read()
    except Exception as e:
        print(f"Warning: Could not load snowflake-logo.svg: {e}", file=sys.stderr)
    
    # Default overview stats if not provided
    if overview_stats is None:
        overview_stats = {
            'total_objects': total_objects_excl,
            'total_waves': 0,
            'objects_by_type': {},
            'conversion_stats': {}
        }
    
    if missing_objects_data is None:
        missing_objects_data = {'missing_objects': [], 'summary': {}}
    
    # Serialize missing objects for JavaScript
    missing_objects_json = json.dumps(missing_objects_data.get('missing_objects', [])[:5000], ensure_ascii=False)  # Limit to 5000 for performance
    missing_objects_count = len(missing_objects_data.get('missing_objects', []))
    missing_objects_error = missing_objects_data.get('error', '')

    # Prepare top missing references table (Overview Section C)
    missing_objects_list = missing_objects_data.get('missing_objects', []) if isinstance(missing_objects_data, dict) else []

    def _callers_count(item: Dict[str, Any]) -> int:
        return int(item.get('dependants_count') or len(item.get('callers') or []))

    top_missing_objects = sorted(
        missing_objects_list,
        key=lambda item: (-_callers_count(item), str(item.get('referenced', '')).lower())
    )[:10]

    missing_top10_rows = []
    if top_missing_objects:
        for item in top_missing_objects:
            referenced = html_escape_module.escape(str(item.get('referenced', '')))
            reason_html = (
                f'<div style="color: #6B7280; font-size: 0.8em; font-style: italic;">{html_escape_module.escape(str(item["reason"]))}</div>'
                if item.get('reason') else ''
            )
            dependants_count = int(item.get('dependants_count') or len(item.get('callers') or []))
            reference_count = int(item.get('reference_count') or dependants_count)
            missing_top10_rows.append(f'''
                            <tr>
                                <td><span class="copyable-top-object" data-tooltip="{referenced}" style="display: block; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 1em; color: #111827; font-family: inherit; cursor: copy;">{referenced}</span>{reason_html}</td>
                                <td style="text-align: center;"><strong>{reference_count}</strong></td>
                                <td style="text-align: center;"><strong>{dependants_count}</strong></td>
                            </tr>
''')
    else:
        missing_top10_rows.append('''
                            <tr>
                                <td colspan="3" style="text-align: center; color: #999; font-style: italic;">No missing object references found</td>
                            </tr>
''')

    missing_top10_rows_html = ''.join(missing_top10_rows)

    if missing_objects_error:
        missing_objects_section_html = f'''
            <div style="background: linear-gradient(135deg, #FEE2E2 0%, #FECACA 100%); border: 1px solid #EF4444; border-radius: 12px; padding: 24px; margin-bottom: 24px;">
                <div style="display: flex; align-items: center; gap: 16px;">
                    <div style="font-size: 2.5rem;">❌</div>
                    <div>
                        <h3 style="margin: 0; color: #991B1B; font-size: 1.25rem;">Missing Objects Data Not Available</h3>
                        <p style="margin: 4px 0 0 0; color: #B91C1C; font-size: 0.9rem;">{html_escape_module.escape(str(missing_objects_error))}</p>
                    </div>
                </div>
            </div>
        '''
    elif missing_objects_count > 0:
        missing_objects_section_html = f'''
            <div style="background: linear-gradient(135deg, #FEF3C7 0%, #FDE68A 100%); border: 1px solid #F59E0B; border-radius: 12px; padding: 18px 20px; margin-bottom: 16px;">
                <div style="display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap;">
                    <div style="display: flex; align-items: center; gap: 14px;">
                        <div style="font-size: 1.9rem;">⚠️</div>
                        <div>
                            <h3 style="margin: 0; color: #92400E; font-size: 1.1rem;">{missing_objects_count:,} Missing Object References Found</h3>
                            <p style="margin: 4px 0 0 0; color: #B45309; font-size: 0.86rem;">
                                These objects are not defined in the source workload.
                            </p>
                        </div>
                    </div>
                    <div style="position: relative; display: inline-block;">
                        <button onclick="toggleMissingExportMenu()" id="missingExportBtn" style="padding: 6px 12px; background-color: rgb(5, 150, 105); color: white; border: none; border-radius: 4px; font-size: 0.8125em; cursor: pointer; transition: background-color 0.2s; display: flex; align-items: center; gap: 6px;">
                            Export Missing Objects
                            <span style="font-size: 0.7em;">▼</span>
                        </button>
                        <div id="missingExportMenu" style="display: none; position: absolute; top: 100%; right: 0; margin-top: 4px; background: white; border: 1px solid #D1D5DB; border-radius: 4px; box-shadow: 0 4px 6px rgba(0,0,0,0.1); z-index: 1000; min-width: 190px;">
                            <button onclick="downloadMissingObjectsCSV()" style="width: 100%; padding: 8px 12px; background: none; border: none; text-align: left; font-size: 0.8125em; cursor: pointer; color: #374151;">Export CSV</button>
                            <button onclick="downloadMissingObjectsExcel()" style="width: 100%; padding: 8px 12px; background: none; border: none; text-align: left; font-size: 0.8125em; cursor: pointer; color: #374151; border-top: 1px solid #E5E7EB;">Export Excel</button>
                        </div>
                    </div>
                </div>
            </div>
            <div style="margin: 0 0 12px 0; background: #F8FBFC; border: 1px solid #B6D5F3; border-left: 4px solid #29B5E8; border-radius: 8px; padding: 10px 12px; color: #2A3342; font-size: 0.85rem; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;">
                <div>
                    To fully <strong>analyze and download all missing objects</strong>, open
                    <a href="dependencies.html#all-objects" style="color: #005C8F; font-weight: 700; text-decoration: underline;">Dependencies Report (All Objects)</a>
                    and filter by <strong>Status = Missing</strong>.
                </div>
            </div>
            <div style="background: white; border: 1px solid #B6D5F3; border-radius: 8px; padding: 12px;">
                <h3 style="font-size: 1rem; font-weight: 700; color: #102E46; margin: 0 0 10px 0;">Top 10 Missing Object References</h3>
                <table style="font-size: 1.05em; width: 100%; table-layout: fixed;">
                    <thead style="background: rgb(16, 46, 70); color: #FFFFFF;">
                        <tr>
                            <th style="width: 52%; background: rgb(16, 46, 70); color: #FFFFFF;">Missing Object</th>
                            <th style="width: 14%; text-align: center; background: rgb(16, 46, 70); color: #FFFFFF;">Count</th>
                            <th style="width: 14%; text-align: center; background: rgb(16, 46, 70); color: #FFFFFF;">Dependants</th>
                        </tr>
                    </thead>
                    <tbody>
                        {missing_top10_rows_html}
                    </tbody>
                </table>
            </div>
        '''
    else:
        # No missing dependencies found - show success banner
        missing_objects_section_html = f'''
            <div style="background: linear-gradient(135deg, #DCFCE7 0%, #BBF7D0 100%); border: 1px solid #10B981; border-radius: 12px; padding: 18px 20px; margin-bottom: 16px;">
                <div style="display: flex; align-items: center; gap: 14px;">
                    <div style="font-size: 1.9rem;">✅</div>
                    <div>
                        <h3 style="margin: 0; color: #065F46; font-size: 1.1rem;">No Missing Dependencies Found</h3>
                        <p style="margin: 4px 0 0 0; color: #047857; font-size: 0.86rem;">
                            All referenced objects are defined in the source workload. Your dependencies report and waves are ready to review.
                        </p>
                    </div>
                </div>
            </div>
            <div style="margin: 0 0 12px 0; background: #F8FBFC; border: 1px solid #B6D5F3; border-left: 4px solid #29B5E8; border-radius: 8px; padding: 10px 12px; color: #2A3342; font-size: 0.85rem;">
                <div>
                    To view the complete dependencies analysis, open
                    <a href="#all-objects" onclick="document.querySelector('.nav-link[data-tab=\\'waves\\']').click(); setTimeout(function(){{ window.location.hash = 'all-objects'; }}, 0);" style="color: #005C8F; font-weight: 700; text-decoration: underline;">Dependencies Report (All Objects)</a>.
                </div>
            </div>
        '''

    source_dialect = (overview_stats.get('source_dialect', '') if overview_stats else '') or ''
    source_dialect_json = json.dumps(source_dialect)
    source_dialect_display = 'SQL Server' if source_dialect == 'Transact' else source_dialect
    safe_source_dialect = html_escape_module.escape(str(source_dialect_display)) if source_dialect_display else 'Unknown'
    # The sidebar sits inside the Vue mount, so v-pre is required or a name
    # containing {{ }} would be compiled as an expression.
    safe_assessment_name = html_escape_module.escape(assessment_name) if assessment_name else ''
    # v-pre for the same reason as the sidebar name: the hero is inside the Vue mount.
    build_version_pill_html = (
        f'<span class="journey-pill" v-pre>{html_escape_module.escape(build_version)}</span>'
        if build_version
        else ''
    )
    generated_at_pill_html = (
        f'<span class="journey-pill" v-pre>{html_escape_module.escape(generated_at)}</span>'
        if generated_at
        else ''
    )
    assessment_title_prefix = f'{safe_assessment_name} — ' if safe_assessment_name else ''
    assessment_name_html = (
        f'<span class="status-badge-neutral" v-pre>{safe_assessment_name}</span>'
        if safe_assessment_name else ''
    )
    # An unresolved dialect must hide the phase, so this stays a positive check.
    show_virtualization = VIRTUALIZATION_ENABLED and source_dialect == 'Teradata'
    show_query_logs = (
        WORKLOAD_INSIGHTS_ENABLED
        and WORKLOAD_INSIGHTS_SUPPORT
        and is_workload_insights_dialect(source_dialect)
    )
    # The artifact names the engine its rows came from, so it outranks the
    # registry dialect when picking a renderer.
    workload_insights_dialect = str(
        (workload_insights_payload or {}).get('source_dialect') or ''
    ).strip().lower()
    registry_dialect = source_dialect.strip().lower()
    renders_teradata_workload = workload_insights_dialect == 'teradata' or (
        not workload_insights_dialect and registry_dialect == 'teradata'
    )
    renders_redshift_workload = workload_insights_dialect == 'redshift' or (
        not workload_insights_dialect and registry_dialect == 'redshift'
    )
    renders_vertica_workload = workload_insights_dialect == 'vertica' or (
        not workload_insights_dialect and registry_dialect == 'vertica'
    )
    discovery_nav_html = f"""
                <a href="{_section_href('discovery', home_href)}" class="nav-section" data-tab="discovery" :class="{{active: activeTab === 'discovery'}}">
                    <span>Discovery</span>
                </a>
    """
    workload_insights_content = ""
    workload_insights_extract_content = ""
    workload_insights_javascript = ""
    workload_insights_styles = ""
    if show_query_logs:
        if renders_teradata_workload:
            workload_insights_content = render_teradata_workload_insights_tab_html(
                workload_insights_payload
            )
            workload_insights_extract_content = (
                render_teradata_workload_insights_extract_html()
            )
        elif renders_redshift_workload:
            workload_insights_content = render_redshift_workload_insights_tab_html(
                workload_insights_payload
            )
            workload_insights_extract_content = (
                render_redshift_workload_insights_extract_html()
            )
        elif renders_vertica_workload:
            workload_insights_content = render_vertica_workload_insights_tab_html(
                workload_insights_payload
            )
            workload_insights_extract_content = (
                render_vertica_workload_insights_extract_html()
            )
        else:
            workload_insights_content = render_workload_insights_tab_html(
                workload_insights_payload
            )
            workload_insights_extract_content = render_workload_insights_extract_html()
        workload_insights_javascript = workload_insights_chart_js(
            workload_insights_payload
        )
        workload_insights_styles = (
            teradata_workload_insights_css()
            if renders_teradata_workload
            else (
                redshift_workload_insights_css()
                if renders_redshift_workload
                else (
                    vertica_workload_insights_css()
                    if renders_vertica_workload
                    else workload_insights_css()
                )
            )
        )

    has_effort_tab = bool(effort_assessment)
    effort_section_b_html = (
        render_overview_section_b_html(effort_assessment) if effort_assessment else ""
    )
    effort_tab_html = render_effort_tab_html(effort_assessment) if effort_assessment else ""
    effort_overrides_js = (
        build_effort_overrides_js(effort_assessment, effort_overrides, effort_artifact_name)
        if effort_assessment
        else ""
    )
    how_to_use_section_label = "Section C" if effort_assessment else "Section B"
    missing_objects_section_label = "Section D" if effort_assessment else "Section C"
    effort_nav_overview_sublink = ""
    effort_nav_link = ""
    effort_nav_sublist = ""
    if has_effort_tab:
        effort_nav_overview_sublink = (
            '<a href="overview.html#effort-estimates" '
            'class="nav-sublink">Estimated Effort to Migrate</a>'
        )
        effort_nav_link = (
            f'<a href="{_section_href("effort-estimates", home_href)}" class="nav-link" '
            'data-tab="effort-estimates" :class="{active: activeTab === \'effort-estimates\'}">'
            'Effort Estimates</a>'
        )
        effort_nav_sublist = (
            '<div v-if="activeTab === \'effort-estimates\'" class="nav-sublist">'
            '<a href="effort-estimates.html#effort-calculator" class="nav-sublink">Calculator</a>'
            '</div>'
        )

    # `scrollToSection` silently no-ops on a missing target, so a sublist whose
    # anchors live in optional pane content has to be gated on that same content.
    waves_nav_sublist = (
        '<div v-if="activeTab === \'waves\'" class="nav-sublist">'
        '<a href="dependencies.html#overview" class="nav-sublink">Overview</a>'
        '<a href="dependencies.html#all-objects" class="nav-sublink">All Objects</a>'
        '</div>'
        if has_waves and waves_info
        else ""
    )
    etl_nav_sublist = build_etl_nav_sublist(
        has_ssis=has_ssis,
        has_informatica=has_informatica,
        has_datastage=has_datastage,
    )
    exclusion_nav_link = (
        f'<a href="{_section_href("exclusion", home_href)}" class="nav-link" '
        'data-tab="exclusion" :class="{active: activeTab === \'exclusion\'}">'
        "Exclusion Report</a>"
        if has_exclusion
        else ""
    )

    # Overview tab HTML
    overview_html = f"""
        <!-- Overview Tab -->
        <div class="tab-content" :class="{{active: activeTab === 'overview'}}">
            <div style="margin-bottom: 32px;">
                <h1 style="font-size: 1.875rem; font-weight: 800; color: #102E46; margin-bottom: 12px;">
                    Migration Assessment Overview
                </h1>
                <p style="color: #64748B; font-size: 1.1rem;">
                    This assessment analyzes the workload for migration to Snowflake. It breaks down the code inventory, 
                    estimates conversion effort, and identifies dependencies for a wave-based deployment.
                </p>
                <div style="margin-top: 12px; background: #F3F4F6; border: 1px solid #D1D5DB; border-left: 4px solid #9CA3AF; border-radius: 6px; padding: 10px 12px;">
                    <p style="margin: 0; color: #374151; font-size: 0.78rem; line-height: 1.45;">
                        <strong>Disclaimer:</strong> Parts of this report were AI-generated. Please use your discretion while using the results.
                    </p>
                </div>
            </div>

            <h2 id="workload-inventory" style="font-size: 1.5rem; font-weight: 700; color: #102E46; margin-bottom: 20px; display: flex; align-items: center; gap: 10px;">
                <span style="background: #E0F2FE; color: #0284C7; padding: 4px 10px; border-radius: 6px; font-size: 0.9rem;">Section A</span>
                Workload Inventory
            </h2>
            
            {_render_workload_inventory(overview_stats, total_objects_excl, (effort_assessment or {}).get('summary'))}

            {effort_section_b_html}

            <h2 id="how-to-use" style="font-size: 1.5rem; font-weight: 700; color: #102E46; margin-bottom: 20px; display: flex; align-items: center; gap: 10px;">
                <span style="background: #E0F2FE; color: #0284C7; padding: 4px 10px; border-radius: 6px; font-size: 0.9rem;">{how_to_use_section_label}</span>
                How to Use This Report
            </h2>

            <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 24px; margin-bottom: 40px;">
                
                <div style="background: white; padding: 24px; border-radius: 12px; border: 1px solid #E2E8F0; transition: transform 0.2s; cursor: pointer;" 
                     onclick="document.querySelector('.nav-link[data-tab=\\'waves\\']').click()"
                     onmouseover="this.style.borderColor='#29B5E8'; this.style.transform='translateY(-2px)'" 
                     onmouseout="this.style.borderColor='#E2E8F0'; this.style.transform='translateY(0)'">
                    <div style="width: 40px; height: 40px; background: #F0F9FF; border-radius: 8px; display: flex; align-items: center; justify-content: center; margin-bottom: 16px; font-size: 1.25rem;">
                        1
                    </div>
                    <h3 style="margin: 0 0 8px 0; color: #102E46; font-size: 1.1rem;">Dependencies Report</h3>
                    <p style="color: #64748B; font-size: 0.9rem; line-height: 1.5; margin-bottom: 16px;">
                        <strong>Goal:</strong> Understand dependencies and plan deployment. <br>
                        View comprehensive object inventory, dependency statistics, and migration wave planning.
                    </p>
                    <div style="background: #F8FAFC; padding: 10px; border-radius: 6px; font-size: 0.85rem; color: #475569;">
                        <strong>Key Insight:</strong> {overview_stats.get('total_waves', 'N/A')} waves identified for deployment.
                    </div>
                </div>

                <div style="background: white; padding: 24px; border-radius: 12px; border: 1px solid #E2E8F0; transition: transform 0.2s; cursor: pointer;" 
                     onclick="document.querySelector('.nav-link[data-tab=\\'exclusion\\']').click()"
                     onmouseover="this.style.borderColor='#29B5E8'; this.style.transform='translateY(-2px)'" 
                     onmouseout="this.style.borderColor='#E2E8F0'; this.style.transform='translateY(0)'">
                    <div style="width: 40px; height: 40px; background: #F0F9FF; border-radius: 8px; display: flex; align-items: center; justify-content: center; margin-bottom: 16px; font-size: 1.25rem;">
                        2
                    </div>
                    <h3 style="margin: 0 0 8px 0; color: #102E46; font-size: 1.1rem;">Exclusion Report</h3>
                    <p style="color: #64748B; font-size: 0.9rem; line-height: 1.5; margin-bottom: 16px;">
                        <strong>Goal:</strong> Reduce scope. <br>
                        Identify objects that may not need to be migrated, such as temporary, deprecated, testing, and duplicate objects.
                    </p>
                    <div style="background: #F8FAFC; padding: 10px; border-radius: 6px; font-size: 0.85rem; color: #475569;">
                        <strong>Key Insight:</strong> {temp_count} objects ({temp_pct:.1f}%) are marked as Temporary/Staging.
                    </div>
                </div>

                <div style="background: white; padding: 24px; border-radius: 12px; border: 1px solid #E2E8F0; transition: transform 0.2s; cursor: pointer;" 
                     onclick="document.querySelector('.nav-link[data-tab=\\'dynamic-sql\\']').click()"
                     onmouseover="this.style.borderColor='#29B5E8'; this.style.transform='translateY(-2px)'" 
                     onmouseout="this.style.borderColor='#E2E8F0'; this.style.transform='translateY(0)'">
                    <div style="width: 40px; height: 40px; background: #F0F9FF; border-radius: 8px; display: flex; align-items: center; justify-content: center; margin-bottom: 16px; font-size: 1.25rem;">
                        3
                    </div>
                    <h3 style="margin: 0 0 8px 0; color: #102E46; font-size: 1.1rem;">Dynamic SQL Report</h3>
                    <p style="color: #64748B; font-size: 0.9rem; line-height: 1.5; margin-bottom: 16px;">
                        <strong>Goal:</strong> Fix runtime issues. <br>
                        Deep dive into complex code patterns (Dynamic SQL, Linked Servers) that can't be statically analyzed.
                    </p>
                    <div style="background: #F8FAFC; padding: 10px; border-radius: 6px; font-size: 0.85rem; color: #475569;">
                        <strong>Key Insight:</strong> Review dynamic SQL patterns that require manual attention.
                    </div>
                </div>

                <div style="background: white; padding: 24px; border-radius: 12px; border: 1px solid #E2E8F0; transition: transform 0.2s; cursor: pointer;"
                     onclick="document.querySelector('.nav-link[data-tab=\\'etl\\']').click()"
                     onmouseover="this.style.borderColor='#29B5E8'; this.style.transform='translateY(-2px)'"
                     onmouseout="this.style.borderColor='#E2E8F0'; this.style.transform='translateY(0)'">
                    <div style="width: 40px; height: 40px; background: #F0F9FF; border-radius: 8px; display: flex; align-items: center; justify-content: center; margin-bottom: 16px; font-size: 1.25rem;">
                        4
                    </div>
                    <h3 style="margin: 0 0 8px 0; color: #102E46; font-size: 1.1rem;">ETL Report</h3>
                    <p style="color: #64748B; font-size: 0.9rem; line-height: 1.5; margin-bottom: 16px;">
                        <strong>Goal:</strong> Assess ETL pipelines. <br>
                        Analyze ETL packages (SSIS / Informatica PowerCenter / IBM DataStage) for migration complexity, conversion readiness, and transformation patterns.
                    </p>
                    <div style="background: #F8FAFC; padding: 10px; border-radius: 6px; font-size: 0.85rem; color: #475569;">
                        <strong>Key Insight:</strong> Review ETL workflows and packages for migration readiness.
                    </div>
                </div>

            </div>

            <!-- Missing Objects Section -->
            <h2 id="missing-objects" style="font-size: 1.5rem; font-weight: 700; color: #102E46; margin-bottom: 20px; display: flex; align-items: center; gap: 10px;">
                <span style="background: #FEF3C7; color: #D97706; padding: 4px 10px; border-radius: 6px; font-size: 0.9rem;">{missing_objects_section_label}</span>
                Missing Objects Analysis
            </h2>
            
            {missing_objects_section_html}
        </div>
    """

    journey_steps = [
        ('business-use-cases', 'Wave Planning',
         'Review the business use cases found in the workload, and the objects none of them include. Each use case can migrate on its own. Lineage and the deployment plan are in the assessment report in the app.'),
        ('overview', 'Code/ETL Conversion',
         'Convert your database code and ETL pipelines to Snowflake. Review conversion readiness, dependencies, object exclusions, and dynamic SQL.'),
        ('data-migration', 'Data Migration &amp; Validation',
         'Move your data into Snowflake and validate it row-for-row against the source, so nothing is lost in translation.'),
        ('testing', 'Testing',
         'Confirm converted objects behave exactly like the source. Providing your real workloads yields far more reliable results than synthetic data.'),
        ('virtualization', 'Virtualization',
         'For Teradata workloads, plan query virtualization and find help designing your Snowflake target.'),
    ]
    if show_query_logs:
        capture_name = (
            'Teradata DBQL extract'
            if renders_teradata_workload
            else (
                'Redshift query logs extract'
                if renders_redshift_workload
                else (
                    'Vertica query logs extract'
                    if renders_vertica_workload
                    else 'SQL Server Extended Events capture'
                )
            )
        )
        workload_dimensions = (
            'users, long-running executions, and errors'
            if renders_redshift_workload or renders_vertica_workload
            else 'applications, users, long-running executions, and errors'
        )
        journey_steps.insert(
            0,
            (
                'discovery',
                'Discovery',
                f'Explore data lineage and insights from the {capture_name}: execution volume, duration, statement mix, {workload_dimensions}. It also lists optimization opportunities that need review before migration.',
            ),
        )
    else:
        journey_steps.insert(
            0,
            (
                'discovery',
                'Discovery',
                'Explore data lineage and optimization opportunities to understand the workload.',
            ),
        )
    if not show_virtualization:
        journey_steps = [step for step in journey_steps if step[0] != 'virtualization']
    journey_cards_html = "".join(
        f"""
                <a href="{_section_href(tab, home_href)}" class="journey-card">
                    <div class="journey-badge">{step}</div>
                    <div class="journey-card-body">
                        <h3>{title}{' <span class="nav-preview-badge">Preview</span>' if tab == 'business-use-cases' else ''}</h3>
                        <p>{desc}</p>
                    </div>
                    <span class="journey-cta">
                        <svg width="18" height="18" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
                            <path d="M6 3l5 5-5 5" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/>
                        </svg>
                    </span>
                </a>
        """
        for step, (tab, title, desc) in enumerate(journey_steps, start=1)
    )
    # Naming a phase the reader has no card or nav item for reads as a missing tab.
    journey_phases_copy = (
        'planning the migration, converting code and ETL, moving and validating data, testing, and virtualization'
        if show_virtualization
        else 'planning the migration, converting code and ETL, moving and validating data, and testing'
    )
    journey_download_html = ""
    if project_dir:
        # An absolute file URL, not one relative to the report: AIM's "Save to Downloads" and the
        # dashboard's download copy only the HTML, and a relative link from that copy points at a
        # zip that is not there.
        archive_path = (project_dir / ".scai" / "reports" / "conversion-reports.zip").resolve()
        safe_archive_href = html_escape_module.escape(archive_path.as_uri(), quote=True)
        journey_download_html = f"""
            <div class="journey-footer">
                <a class="journey-download" href="{safe_archive_href}" download="conversion-reports.zip">
                    Download conversion reports
                </a>
            </div>
        """
    journey_overview_html = f"""
        <!-- Migration Journey Overview (entry point) -->
        <div class="tab-content" :class="{{active: activeTab === 'journey'}}">
            <div class="journey-hero">
                <h1>Your Migration Journey to Snowflake</h1>
                <p>
                    This report guides you through every phase of migrating your workload to Snowflake &mdash;
                    {journey_phases_copy}. Choose any phase below to see what it involves and what to expect.
                </p>
                <div class="journey-actions">
                    <span class="journey-pill">Source platform: {safe_source_dialect}</span>
                    {build_version_pill_html}
                    {generated_at_pill_html}
                </div>
            </div>
            <div class="journey-grid">
                {journey_cards_html}
            </div>
            {journey_download_html}
        </div>
    """

    # Generate waves HTML content
    waves_html = ""
    waves_js = ""
    if has_waves and waves_info:
        waves_content, _, waves_js = generate_waves_html_content(waves_info)
        waves_html = f"""
            <!-- Dependencies Report Tab -->
            <div class=\"tab-content dependencies-tab\" :class=\"{{active: activeTab === 'waves'}}\">
                <!-- Main Content -->
                <div style="padding: 20px; min-width: 0;">
                    {waves_content}
                </div>
            </div>
        """
    else:
        waves_html = """
            <!-- Dependencies Report Tab -->
            <div class=\"tab-content dependencies-tab\" :class=\"{active: activeTab === 'waves'}\">
                <div class=\"empty-state\">
                    <h3>No Data Available</h3>
                    <p>Waves/dependency analysis data was not provided. Please ask to the agent to include it.</p>
                    <p>Try a prompt like "Please include the waves/dependency analysis data in the report."</p>
                </div>
            </div>
        """
    
    # Generate SSIS HTML content
    ssis_html = ""
    ssis_js = ""
    ssis_css = ""
    if has_ssis and SSIS_SUPPORT and ssis_json:
        # Pass output_file so package pages can be generated in packages/ folder alongside it
        ssis_content, ssis_js, ssis_css = generate_ssis_html_content(
            ssis_json,
            output_html_path=output_file,
            registry_packages=ssis_registry_packages,
        )
        ssis_html = ssis_content
    else:
        ssis_html = ""

    # Generate Informatica HTML content
    informatica_html = ""
    informatica_js = ""
    informatica_css = ""
    if has_informatica and INFORMATICA_SUPPORT and informatica_json:
        informatica_content, informatica_js, informatica_css = generate_informatica_html_content(informatica_json, output_html_path=output_file, source_dir=informatica_source_dir, registry_dir=informatica_registry_dir)
        informatica_html = informatica_content
    else:
        informatica_html = ""

    # Generate DataStage HTML content
    datastage_html = ""
    datastage_js = ""
    datastage_css = ""
    if has_datastage and DATASTAGE_SUPPORT and datastage_json:
        datastage_html, datastage_js, datastage_css = generate_datastage_html_content(
            datastage_json, output_html_path=output_file
        )

    # Combine into single ETL tab
    etl_tab_content = ""
    if ssis_html or informatica_html or datastage_html:
        etl_tab_content = f"""
            <!-- ETL Report Tab -->
            <div class="tab-content" :class="{{active: activeTab === 'etl'}}">
                {ssis_html}
                {informatica_html}
                {datastage_html}
            </div>
        """
    else:
        etl_tab_content = """
            <div class="tab-content print-compact" :class="{active: activeTab === 'etl'}">
                <div style="margin-bottom: 32px;">
                    <h1 style="font-size: 1.875rem; font-weight: 800; color: #102E46; margin-bottom: 12px;">
                        ETL Assessment Report
                    </h1>
                    <p style="color: #64748B; font-size: 1.1rem;">
                        Comprehensive analysis of ETL packages (SSIS / Informatica / DataStage) identified for migration.
                    </p>
                </div>
                <div class="empty-state">
                    <h3>No Data Available</h3>
                    <p>ETL assessment data was not provided. Please provide SSIS (--ssis-json), Informatica (--informatica-json) or DataStage (--datastage-json) data.</p>
                </div>
            </div>
        """


    # Generate Anti-Patterns HTML content
    anti_patterns_html = ""
    anti_patterns_js = ""
    anti_patterns_css = ""
    if has_anti_patterns and ANTI_PATTERNS_SUPPORT and anti_patterns_json:
        ap_content, anti_patterns_js, anti_patterns_css = generate_anti_patterns_html_content(anti_patterns_json)
        anti_patterns_html = f"""
            <div v-show="discoveryTab === 'optimization'" class="discovery-panel"
                 role="tabpanel" aria-label="Optimization Opportunities">
                {ap_content}
            </div>
        """
    else:
        anti_patterns_html = """
            <div v-show="discoveryTab === 'optimization'" class="discovery-panel"
                 role="tabpanel" aria-label="Optimization Opportunities">
                <div style="margin-bottom: 32px;">
                    <h1 style="font-size: 1.875rem; font-weight: 800; color: #102E46; margin-bottom: 12px;">
                        Optimization Opportunities
                    </h1>
                    <p style="color: #64748B; font-size: 1.1rem;">
                        Identifies migration optimization opportunities (performance, architecture &amp; security, and behavior &amp; semantic) that require manual review before migration.
                    </p>
                </div>
                <div class="empty-state">
                    <h3>No Data Available</h3>
                    <p>Optimization Opportunities assessment data was not provided. Please provide the JSON file using --anti-patterns-json parameter.</p>
                </div>
            </div>
        """

    # Generate Data Lineage HTML content. Unlike the other optional tabs
    # above, this call is unconditional: the renderer itself produces the
    # tab's empty state for a missing (including None) or malformed
    # artifact, so the Data Lineage tab is always present whenever the
    # multi-tab report is generated at all -- only a missing
    # data_lineage_report module (import failure) falls back to a plain
    # notice here instead.
    data_lineage_content = ""
    data_lineage_js = ""
    data_lineage_css = ""
    # SQL-only / missing-artifact estates default to Object Lineage so the
    # reader lands on the view that holds procedure, view, and table edges.
    initial_lineage_view = "data"
    if DATA_LINEAGE_SUPPORT:
        dl_content, data_lineage_js, data_lineage_css = generate_data_lineage_html_content(data_lineage_json)
        # Empty states are authored copy plus a Vue @click to Object Lineage —
        # leave them outside v-pre. Populated maps stay v-pre'd so artifact
        # strings with "{{ }}" cannot break the report compiler.
        if "data-lineage-empty" in dl_content:
            data_lineage_content = dl_content
            initial_lineage_view = "object"
        else:
            data_lineage_content = f"""
            <div v-pre>
            <div class="print-clip print-clip-1-page">
                {dl_content}
            </div>
            </div>
        """
    else:
        initial_lineage_view = "object"
        data_lineage_content = """
            <div class="data-lineage-empty" id="data-lineage-report">
            <div class="dl-page-header" style="margin-bottom: 24px;">
                <p style="color: #64748B; font-size: 1rem; line-height: 1.6; margin-bottom: 0;">
                    Follow how data moves from sources through pipelines to targets and reports.
                </p>
            </div>
            <div class="empty-state">
                <h3>No Data Available</h3>
                <p>Data Lineage maps ETL pipelines and reporting files such as Power BI (.pbit or .pbix). Procedure, view, and table relationships are on Object Lineage.</p>
                <p>Data lineage assessment data is not available. Run <code>scai assessment data-lineage</code> to generate it.</p>
                <p><button type="button" class="prompt-copy" @click="lineageView = 'object'">Open Object Lineage</button></p>
            </div>
            </div>
        """

    query_logs_tab_html = ""
    query_logs_panel_html = ""
    if show_query_logs:
        query_logs_tab_html = """
            <button type="button" role="tab" data-discovery-tab="query-logs"
                    :aria-selected="discoveryTab === 'query-logs'"
                    :class="{active: discoveryTab === 'query-logs'}"
                    @click="selectDiscoveryTab('query-logs')">
                Query Logs Analysis
            </button>
        """
        query_logs_panel_html = f"""
            <div v-show="discoveryTab === 'query-logs'" class="discovery-panel"
                 role="tabpanel" aria-label="Query Logs Analysis">
                <div class="lineage-segment print-omit" role="group" aria-label="Query log views">
                    <button type="button" data-query-logs-view="analysis"
                            :aria-pressed="queryLogsView === 'analysis'" aria-controls="query-logs-analysis-panel"
                            :class="{{active: queryLogsView === 'analysis'}}" @click="queryLogsView = 'analysis'">
                        Analysis
                    </button>
                    <button type="button" data-query-logs-view="extract"
                            :aria-pressed="queryLogsView === 'extract'" aria-controls="query-logs-extract-panel"
                            :class="{{active: queryLogsView === 'extract'}}" @click="queryLogsView = 'extract'">
                        Extract Log
                    </button>
                </div>
                <div v-show="queryLogsView === 'analysis'" id="query-logs-analysis-panel"
                     role="region" aria-label="Analysis">
                    {workload_insights_content}
                </div>
                <div v-show="queryLogsView === 'extract'" id="query-logs-extract-panel" class="print-omit"
                     role="region" aria-label="Extract Log">
                    {workload_insights_extract_content}
                </div>
            </div>
        """

    discovery_html = f"""
        <div class="tab-content" :class="{{active: activeTab === 'discovery'}}">
            <h1 class="discovery-title">Discovery</h1>
            <div class="discovery-tabs" role="tablist" aria-label="Discovery reports">
                <button type="button" role="tab" data-discovery-tab="lineage"
                        :aria-selected="discoveryTab === 'lineage'"
                        :class="{{active: discoveryTab === 'lineage'}}"
                        @click="selectDiscoveryTab('lineage')">
                    Lineage
                </button>
                {query_logs_tab_html}
                <button type="button" role="tab" data-discovery-tab="optimization"
                        :aria-selected="discoveryTab === 'optimization'"
                        :class="{{active: discoveryTab === 'optimization'}}"
                        @click="selectDiscoveryTab('optimization')">
                    Optimization Opportunities
                </button>
            </div>
            <div v-show="discoveryTab === 'lineage'" class="discovery-panel"
                 role="tabpanel" aria-label="Lineage">
                <div class="lineage-segment print-omit" role="group" aria-label="Lineage views">
                    <button type="button" data-lineage-view="data"
                            :aria-pressed="lineageView === 'data'" aria-controls="data-lineage-panel"
                            :class="{{active: lineageView === 'data'}}" @click="lineageView = 'data'">
                        Data Lineage
                    </button>
                    <button type="button" data-lineage-view="object"
                            :aria-pressed="lineageView === 'object'" aria-controls="object-lineage-panel"
                            :class="{{active: lineageView === 'object'}}" @click="lineageView = 'object'">
                        Object Lineage
                    </button>
                </div>
                <div v-show="lineageView === 'data'" id="data-lineage-panel"
                     role="region" aria-label="Data Lineage">
                    {data_lineage_content}
                    {print_note("The PDF shows only the first page of Data Lineage.")}
                </div>
                <div v-show="lineageView === 'object'" id="object-lineage-panel"
                     class="empty-state object-lineage-notice print-omit" role="region" aria-labelledby="object-lineage-title">
                    <h3 id="object-lineage-title">Object Lineage</h3>
                    <p>Object Lineage is available only in the interactive Migration Dashboard.</p>
                    <div class="prompt-head">
                        <span>Ask CoCo (Cortex Code Agent):</span>
                        <button type="button" class="prompt-copy"
                                :class="{{copied: objectLineagePromptCopied}}"
                                :aria-label="objectLineagePromptCopied ? 'Prompt copied' : 'Copy prompt'"
                                v-text="objectLineagePromptCopied ? 'Copied' : 'Copy'"
                                @click="copyObjectLineagePrompt"></button>
                    </div>
                    <pre id="object-lineage-prompt" tabindex="0" aria-label="Example prompt for CoCo"><code>Open the Migration Dashboard for my current migration project at http://127.0.0.1:XXXX/assessment/discovery?lineage=object</code></pre>
                </div>
            </div>
            {query_logs_panel_html}
            {anti_patterns_html}
        </div>
    """

    exclusion_html = ""
    if has_exclusion:
        exclusion_html = f"""
            <!-- Exclusion Report Tab -->
            <div class="tab-content" :class="{{active: activeTab === 'exclusion'}}">
                <!-- Executive Summary -->
                <section id="exclusion-executive-summary" style="margin-bottom: 48px;">
                    <div style="margin-bottom: 32px;">
                        <h1 style="font-size: 1.875rem; font-weight: 800; color: #102E46; margin-bottom: 12px;">
                            Object Exclusion Analysis
                        </h1>
                        <p style="color: #64748B; font-size: 1.1rem;">
                            Identify objects that do not need to be migrated, such as temporary tables, backups, or deprecated code.
                        </p>
                    </div>
                
                    <h2 style="font-size: 1.25rem; font-weight: 600; color: #102E46; margin-top: 28px; margin-bottom: 16px;">Overview Statistics</h2>
                    <div class="metric-grid">
                        <div class="metric-card" style="cursor: pointer;" onclick="navigateToCategory('all')">
                            <div class="metric-label">Total in Database</div>
                            <div class="metric-value">{total_objects_excl}</div>
                            <div class="metric-description">{EXCLUSION_TOTAL_SCOPE}</div>
                        </div>
                        <div class="metric-card" style="cursor: pointer;" onclick="navigateToCategory('all')">
                            <div class="metric-label">Total Flagged</div>
                            <div class="metric-value">{flagged_count}</div>
                            <div class="metric-description">Objects to review</div>
                        </div>
                        <div class="metric-card" style="cursor: pointer;" onclick="navigateToCategory('temp')">
                            <div class="metric-label">Temporary/Staging</div>
                            <div class="metric-value">{temp_count}</div>
                            <div class="metric-description">{temp_pct:.1f}% of flagged objects</div>
                        </div>
                        <div class="metric-card" style="cursor: pointer;" onclick="navigateToCategory('deprecated')">
                            <div class="metric-label">Deprecated/Legacy</div>
                            <div class="metric-value">{deprec_count}</div>
                            <div class="metric-description">{deprec_pct:.1f}% of flagged objects</div>
                        </div>
                        <div class="metric-card" style="cursor: pointer;" onclick="navigateToCategory('testing')">
                            <div class="metric-label">Testing Objects</div>
                            <div class="metric-value">{testing_count}</div>
                            <div class="metric-description">{testing_pct:.1f}% of flagged objects</div>
                        </div>
                        <div class="metric-card" style="cursor: pointer;" onclick="navigateToCategory('duplicate')">
                            <div class="metric-label">Duplicate Objects</div>
                            <div class="metric-value">{duplicate_count}</div>
                            <div class="metric-description">{duplicate_pct:.1f}% of flagged objects</div>
                        </div>
                    </div>
                </section>

                <section id="exclusion-categories" style="margin-bottom:40px;">
                    <div style="background:white;border-radius:12px;border:1px solid #E2E8F0;padding:24px;">
                        <div style="display:flex;gap:8px;margin-bottom:14px;flex-wrap:wrap;">
                            <button type="button" id="excl-cat-obj" onclick="toggleExclCategoryView('objects')"
                                    style="padding:4px 12px;border-radius:6px;border:1px solid #29B5E8;
                                           background:#29B5E8;color:white;font-size:0.82rem;cursor:pointer;">
                                Object Count
                            </button>
                            <button type="button" id="excl-cat-pct" onclick="toggleExclCategoryView('percent')"
                                    style="padding:4px 12px;border-radius:6px;border:1px solid #E2E8F0;
                                           background:white;color:#64748B;font-size:0.82rem;cursor:pointer;">
                                Percentage
                            </button>
                        </div>
                        <div style="position:relative;height:240px;">
                            <canvas id="exclusionCategoryChart" aria-label="Exclusion categories"></canvas>
                        </div>
                    </div>
                </section>
                
                <!-- Flagged Objects Section -->
                <section id="objects" style="margin-bottom: 48px;">
                    <h2 style="font-size: 1.25rem; font-weight: 600; color: #102E46; margin-bottom: 16px;">
                        Flagged Objects for Review
                    </h2>
                    <p style="color: #64748B; margin-bottom: 1rem;">Showing {flagged_count} objects that match naming patterns for temporary, deprecated, testing, or duplicate categories. These objects require review before migration.</p>
                    {print_note(f"The PDF shows about the first {EXCLUSION_PRINT_PAGES} pages of flagged objects. All {flagged_count} flagged objects stay in the HTML.") if flagged_count > EXCLUSION_PRINT_ROWS else ""}
                    <div class="export-buttons print-omit" style="margin-bottom: 1.5rem;">
                        <button class="export-btn-compact" onclick="downloadCSV('all')">Download All (CSV)</button>
                        <button class="export-btn-compact" onclick="downloadExcel('all')">Download All (Excel)</button>
                        <button class="export-btn-compact" onclick="downloadCSV('temp')">Temporary/Staging (CSV)</button>
                        <button class="export-btn-compact" onclick="downloadCSV('deprecated')">Deprecated (CSV)</button>
                        <button class="export-btn-compact" onclick="downloadCSV('testing')">Testing (CSV)</button>
                        <button class="export-btn-compact" onclick="downloadCSV('duplicate')">Duplicate (CSV)</button>
                    </div>
                    
                    <!-- Search and Count -->
                    <div class="print-omit" style="display: flex; gap: 1rem; margin-bottom: 1rem; align-items: center; flex-wrap: wrap;">
                        <div style="display: flex; align-items: center; gap: 0.5rem;">
                            <input type="text" id="search-objects" placeholder="Search by name, schema, file..." onkeyup="filterExclusionTable()" style="padding: 0.5rem 1rem; border: 1px solid #E2E8F0; border-radius: 6px; font-size: 0.875rem; width: 280px;">
                        </div>
                        <span id="table-count" style="font-size: 0.875rem; color: #64748B;"></span>
                        <button onclick="clearExclusionFilters()" class="export-btn-compact" style="margin-left: auto;">Clear Filters</button>
                    </div>
                    
                    <!-- Objects Table -->
                    <div class="print-clip print-clip-3-page">
                        <table class="exclusion-table" id="exclusion-objects-table">
                            <thead>
                                <tr>
                                    <th class="col-name">Object Name</th>
                                    <th class="col-schema">
                                        <div class="th-content">
                                            <span>Schema</span>
                                            <select id="schema-filter" onchange="filterExclusionTable()" class="column-filter print-omit">
                                                <option value="all">All</option>
                                                {generate_schema_filter_options(temp_staging, deprecated, testing)}
                                            </select>
                                        </div>
                                    </th>
                                    <th class="col-type">
                                        <div class="th-content">
                                            <span>Type</span>
                                            <select id="type-filter" onchange="filterExclusionTable()" class="column-filter print-omit">
                                                <option value="all">All</option>
                                                {generate_type_filter_options(temp_staging, deprecated, testing)}
                                            </select>
                                        </div>
                                    </th>
                                    <th class="col-reason">
                                        <div class="th-content">
                                            <span>Reason</span>
                                            <select id="reason-filter" onchange="filterExclusionTable()" class="column-filter print-omit">
                                                <option value="all">All</option>
                                                {generate_reason_filter_options(temp_staging, deprecated, testing)}
                                            </select>
                                        </div>
                                    </th>
                                    <th class="col-classification">
                                        <div class="th-content">
                                            <span>Classification</span>
                                            <select id="classification-filter" onchange="filterExclusionTable()" class="column-filter print-omit">
                                                <option value="all">All</option>
                                                <option value="temp">Temp/Staging</option>
                                                <option value="deprecated">Deprecated</option>
                                                <option value="testing">Testing</option>
                                                <option value="duplicate">Duplicate</option>
                                            </select>
                                        </div>
                                    </th>
                                </tr>
                            </thead>
                            <tbody>
                                {generate_exclusion_table_rows(temp_staging, deprecated, testing, version_analysis, duplicate_objects)}
                            </tbody>
                        </table>
                    </div>
                </section>
            </div>
        """
    else:
        exclusion_html = """
            <div class="tab-content print-compact" :class="{active: activeTab === 'exclusion'}">
                <h2 class="text-3xl font-bold text-sf-dark-blue mb-6 border-b-2 border-sf-blue pb-2">
                    Exclusion Report
                </h2>
                <div class="empty-state">
                    <h3>No Data Available</h3>
                    <p>Exclusion report data was not provided.</p>
                </div>
            </div>
        """

    # Vue drops <script> tags inside the mounted template, so the chart boots
    # from a script block after the app mounts.
    exclusion_category_js = ""
    if has_exclusion:
        exclusion_category_js = f"""
                    (function() {{
                        var steps = [
                            {{ label: 'Temp/Staging', count: {temp_count}, color: '#5B98FF', category: 'temp' }},
                            {{ label: 'Deprecated', count: {deprec_count}, color: '#F4BE5D', category: 'deprecated' }},
                            {{ label: 'Testing', count: {testing_count}, color: '#E95240', category: 'testing' }},
                            {{ label: 'Duplicates', count: {duplicate_count}, color: '#6FD8B7', category: 'duplicate' }}
                        ];
                        var flagged = steps.reduce(function(sum, step) {{ return sum + step.count; }}, 0);
                        var labels = steps.map(function(s) {{ return s.label; }});
                        var colors = steps.map(function(s) {{ return s.color; }});
                        var mode = 'objects';
                        var inst = null;

                        function values(asPercent) {{
                            return steps.map(function(step) {{
                                if (!asPercent) return step.count;
                                return flagged ? (step.count / flagged) * 100 : 0;
                            }});
                        }}
                        function formatValue(n) {{
                            return mode === 'percent' ? n.toFixed(1) + '%' : Math.round(n).toLocaleString();
                        }}

                        window.toggleExclCategoryView = function(m) {{
                            mode = m;
                            ['excl-cat-obj', 'excl-cat-pct'].forEach(function(id) {{
                                var btn = document.getElementById(id);
                                if (!btn) return;
                                var active = (id === 'excl-cat-obj') ? (m === 'objects') : (m === 'percent');
                                btn.style.background = active ? '#29B5E8' : 'white';
                                btn.style.color = active ? 'white' : '#64748B';
                                btn.style.borderColor = active ? '#29B5E8' : '#E2E8F0';
                            }});
                            if (inst) {{
                                inst.data.datasets[0].data = values(m === 'percent');
                                inst.update();
                            }}
                        }};

                        function init() {{
                            if (typeof Chart === 'undefined') {{ setTimeout(init, 200); return; }}
                            var canvas = document.getElementById('exclusionCategoryChart');
                            if (!canvas || inst || Chart.getChart(canvas)) return;
                            if (canvas.offsetParent === null) {{
                                var observer = new ResizeObserver(function() {{
                                    if (canvas.offsetParent === null) return;
                                    observer.disconnect();
                                    init();
                                }});
                                observer.observe(canvas.parentElement || canvas);
                                return;
                            }}
                            inst = new Chart(canvas, {{
                                type: 'bar',
                                plugins: typeof ChartDataLabels !== 'undefined' ? [ChartDataLabels] : [],
                                data: {{
                                    labels: labels,
                                    datasets: [{{
                                        data: values(false),
                                        backgroundColor: colors,
                                        borderRadius: 4,
                                        barPercentage: 0.72
                                    }}]
                                }},
                                options: {{
                                    responsive: true,
                                    maintainAspectRatio: false,
                                    layout: {{ padding: {{ top: 22 }} }},
                                    plugins: {{
                                        legend: {{ display: false }},
                                        tooltip: {{ callbacks: {{ label: function(c) {{
                                            var text = formatValue(Number(c.raw) || 0);
                                            return mode === 'percent' ? text : text + ' objects';
                                        }} }} }},
                                        datalabels: {{
                                            display: true,
                                            anchor: 'end',
                                            align: 'top',
                                            clamp: true,
                                            color: '#374151',
                                            font: {{ weight: '600', size: 11 }},
                                            formatter: function(v) {{ return formatValue(Number(v) || 0); }}
                                        }}
                                    }},
                                    scales: {{
                                        y: {{
                                            beginAtZero: true,
                                            grace: '8%',
                                            ticks: {{ callback: function(v) {{
                                                return mode === 'percent'
                                                    ? Number(v).toFixed(0) + '%'
                                                    : Number(v).toLocaleString();
                                            }} }}
                                        }},
                                        x: {{ grid: {{ display: false }} }}
                                    }},
                                    onHover: function(event, elements) {{
                                        var target = event.native && event.native.target;
                                        if (!target) return;
                                        target.style.cursor = elements.length ? 'pointer' : 'default';
                                    }},
                                    onClick: function(_event, elements) {{
                                        if (!elements.length || typeof navigateToCategory !== 'function') return;
                                        var category = steps[elements[0].index].category;
                                        if (category) navigateToCategory(category);
                                    }}
                                }}
                            }});
                        }}
                        init();
                    }})();
        """

    pattern_chart_palette = [
        '#5B98FF', '#F4BE5D', '#E95240', '#6FD8B7', '#9F88FF', '#6FD3FC', '#DA8FEB',
    ]
    try:
        flattened_for_chart = json.loads(json_data_dynamic) if has_dynamic_sql and json_data_dynamic else []
    except (TypeError, json.JSONDecodeError):
        flattened_for_chart = []
    if not isinstance(flattened_for_chart, list):
        flattened_for_chart = []
    ewi_catalog = None
    if isinstance(dynamic_sql_meta, dict):
        ewi_catalog = dynamic_sql_meta.get('ewiCatalog')
    pattern_chart_steps = dynamic_sql_pattern_chart_steps(flattened_for_chart, ewi_catalog)
    pattern_chart_height = max(160, 40 * len(pattern_chart_steps) + 48) if pattern_chart_steps else 160

    dynamic_sql_pattern_js = ""
    if has_dynamic_sql and pattern_chart_steps:
        steps_json = json.dumps(pattern_chart_steps, ensure_ascii=False)
        colors_json = json.dumps(pattern_chart_palette, ensure_ascii=False)
        dynamic_sql_pattern_js = f"""
                    (function() {{
                        var steps = {steps_json};
                        var palette = {colors_json};
                        var labels = steps.map(function(s) {{ return s.label; }});
                        var colors = steps.map(function(_s, i) {{ return palette[i % palette.length]; }});
                        var mode = 'objects';
                        var inst = null;

                        function values(asPercent) {{
                            return steps.map(function(step) {{
                                return asPercent ? (Number(step.percentage) || 0) : (Number(step.count) || 0);
                            }});
                        }}
                        function formatValue(n) {{
                            return mode === 'percent' ? Number(n).toFixed(1) + '%' : Math.round(n).toLocaleString();
                        }}

                        window.toggleDynamicSqlPatternView = function(m) {{
                            mode = m;
                            ['dsql-pat-obj', 'dsql-pat-pct'].forEach(function(id) {{
                                var btn = document.getElementById(id);
                                if (!btn) return;
                                var active = (id === 'dsql-pat-obj') ? (m === 'objects') : (m === 'percent');
                                btn.style.background = active ? '#29B5E8' : 'white';
                                btn.style.color = active ? 'white' : '#64748B';
                                btn.style.borderColor = active ? '#29B5E8' : '#E2E8F0';
                            }});
                            if (inst) {{
                                inst.data.datasets[0].data = values(m === 'percent');
                                inst.update();
                            }}
                        }};

                        function init() {{
                            if (typeof Chart === 'undefined') {{ setTimeout(init, 200); return; }}
                            var canvas = document.getElementById('dynamicSqlPatternChart');
                            if (!canvas || inst || Chart.getChart(canvas)) return;
                            if (canvas.offsetParent === null) {{
                                var observer = new ResizeObserver(function() {{
                                    if (canvas.offsetParent === null) return;
                                    observer.disconnect();
                                    init();
                                }});
                                observer.observe(canvas.parentElement || canvas);
                                return;
                            }}
                            inst = new Chart(canvas, {{
                                type: 'bar',
                                plugins: typeof ChartDataLabels !== 'undefined' ? [ChartDataLabels] : [],
                                data: {{
                                    labels: labels,
                                    datasets: [{{
                                        data: values(false),
                                        backgroundColor: colors,
                                        borderRadius: 4,
                                        barPercentage: 0.72
                                    }}]
                                }},
                                options: {{
                                    indexAxis: 'y',
                                    responsive: true,
                                    maintainAspectRatio: false,
                                    layout: {{ padding: {{ right: 36 }} }},
                                    plugins: {{
                                        legend: {{ display: false }},
                                        tooltip: {{ callbacks: {{ label: function(c) {{
                                            var text = formatValue(Number(c.raw) || 0);
                                            return mode === 'percent' ? text : text + ' unresolved occurrences';
                                        }} }} }},
                                        datalabels: {{
                                            display: true,
                                            anchor: 'end',
                                            align: 'right',
                                            clamp: true,
                                            color: '#374151',
                                            font: {{ weight: '600', size: 11 }},
                                            formatter: function(v) {{ return formatValue(Number(v) || 0); }}
                                        }}
                                    }},
                                    scales: {{
                                        x: {{
                                            beginAtZero: true,
                                            grace: '8%',
                                            ticks: {{ callback: function(v) {{
                                                return mode === 'percent'
                                                    ? Number(v).toFixed(0) + '%'
                                                    : Number(v).toLocaleString();
                                            }} }}
                                        }},
                                        y: {{ grid: {{ display: false }} }}
                                    }}
                                }}
                            }});
                        }}
                        init();
                    }})();
        """

    dynamic_sql_html = ""
    if has_dynamic_sql:
        pattern_chart_card = ""
        if pattern_chart_steps:
            pattern_chart_card = f"""
                    <div style="background:white;border-radius:12px;border:1px solid #E2E8F0;padding:24px;margin-bottom:16px;">
                        <div style="display:flex;gap:8px;margin-bottom:14px;flex-wrap:wrap;">
                            <button type="button" id="dsql-pat-obj" onclick="toggleDynamicSqlPatternView('objects')"
                                    style="padding:4px 12px;border-radius:6px;border:1px solid #29B5E8;
                                           background:#29B5E8;color:white;font-size:0.82rem;cursor:pointer;">
                                Unresolved Occurrence Count
                            </button>
                            <button type="button" id="dsql-pat-pct" onclick="toggleDynamicSqlPatternView('percent')"
                                    style="padding:4px 12px;border-radius:6px;border:1px solid #E2E8F0;
                                           background:white;color:#64748B;font-size:0.82rem;cursor:pointer;">
                                Percentage
                            </button>
                        </div>
                        <div style="position:relative;height:{pattern_chart_height}px;">
                            <canvas id="dynamicSqlPatternChart" aria-label="Unresolved occurrences categories"></canvas>
                        </div>
                    </div>
            """
        dsq_copy_icon = """
                        <svg class="dsq-copy-svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                            <rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect>
                            <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
                        </svg>"""
        dsq_check_icon = """
                        <svg class="dsq-copy-svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                            <polyline points="20 6 9 17 4 12"></polyline>
                        </svg>"""
        dynamic_sql_occ_prompt = f"""
                <div v-if="isPendingStatus(occ.status)" class="dsq-ai-off-prompt">
                    <p class="dsq-ai-off-lead"><strong>Not analyzed by AI yet.</strong> Use this prompt to run AI analysis for this occurrence.</p>
                    <div class="dsq-ai-off-code">
                        <button type="button" class="dsq-copy-btn" :class="{{ copied: dsqlCopied === ('occ-' + occ.id) }}" :aria-label="dsqlCopied === ('occ-' + occ.id) ? 'Copied' : 'Copy prompt'" @click="copyDsqlPrompt('occ-' + occ.id)">
                            <template v-if="dsqlCopied === ('occ-' + occ.id)">{dsq_check_icon}</template>
                            <template v-else>{dsq_copy_icon}</template>
                        </button>
                        <pre :id="'dsql-prompt-occ-' + occ.id" class="dsq-ai-off-pre">Run deep dynamic SQL analysis for occurrence {{{{ occ.id }}}} in procedure {{{{ selectedCodeUnit.name }}}} of this project. Analyze only that occurrence.</pre>
                    </div>
                </div>
        """
        dynamic_sql_all_prompt = f"""
                <div v-if="pendingOccurrencesCount > 0" class="dsq-ai-off-prompt" style="margin-bottom: 24px;">
                    <p class="dsq-ai-off-lead"><strong>Not all occurrences are analyzed by AI yet.</strong> Use this prompt to run AI analysis for all pending occurrences.</p>
                    <div class="dsq-ai-off-code">
                        <button type="button" class="dsq-copy-btn" :class="{{ copied: dsqlCopied === 'all' }}" :aria-label="dsqlCopied === 'all' ? 'Copied' : 'Copy prompt'" @click="copyDsqlPrompt('all')">
                            <template v-if="dsqlCopied === 'all'">{dsq_check_icon}</template>
                            <template v-else>{dsq_copy_icon}</template>
                        </button>
                        <pre id="dsql-prompt-all" class="dsq-ai-off-pre">Run deep dynamic SQL analysis for all pending occurrences in this project.</pre>
                    </div>
                </div>
        """
        dynamic_sql_unit_prompt = f"""
                <div v-if="codeUnitAllPending(selectedCodeUnit)" class="dsq-ai-off-prompt">
                    <p class="dsq-ai-off-lead"><strong>Not analyzed by AI yet.</strong> Use this prompt to run AI analysis for all pending occurrences in this procedure.</p>
                    <div class="dsq-ai-off-code">
                        <button type="button" class="dsq-copy-btn" :class="{{ copied: dsqlCopied === 'unit' }}" :aria-label="dsqlCopied === 'unit' ? 'Copied' : 'Copy prompt'" @click="copyDsqlPrompt('unit')">
                            <template v-if="dsqlCopied === 'unit'">{dsq_check_icon}</template>
                            <template v-else>{dsq_copy_icon}</template>
                        </button>
                        <pre id="dsql-prompt-unit" class="dsq-ai-off-pre">Run deep dynamic SQL analysis for all pending occurrences in code unit {{{{ selectedCodeUnit.code_unit_id }}}} of this project.</pre>
                    </div>
                </div>
        """
        dynamic_sql_html = """
            <!-- Dynamic SQL Report Tab -->
            <div class="tab-content" :class="{active: activeTab === 'dynamic-sql'}">
                <!-- Executive Summary -->
                <section id="dynamic-sql-executive-summary" style="margin-bottom: 48px;">
                    <div style="margin-bottom: 32px;">
                        <h1 style="font-size: 1.875rem; font-weight: 800; color: #102E46; margin-bottom: 12px;">
                            Dynamic SQL Analysis
                        </h1>
                        <p style="color: #64748B; font-size: 1.1rem;">
                            Deep dive into code patterns that require special attention during migration to Snowflake.
                        </p>
                    </div>
                    <div class="effort-cards dsq-kpis">
                        <div class="effort-card" data-tooltip="<!--DSQL_KPI_UNITS-->">
                            <div class="effort-card-num">{{ uniqueCodeUnits }}</div>
                            <div class="effort-card-lbl">Code units</div>
                            <div class="effort-card-lbl">With unresolved occurrences</div>
                        </div>
                        <div class="effort-card" data-tooltip="<!--DSQL_KPI_UNRESOLVED-->">
                            <div class="effort-card-num">{{ totalOccurrences }}</div>
                            <div class="effort-card-lbl">Unresolved occurrences</div>
                            <div class="effort-card-lbl">Unresolved dynamic SQL instances</div>
                        </div>
                    </div>

                    <h3 class="text-xl font-semibold text-sf-dark-blue mb-4">Unresolved occurrences categories</h3>
                    <!--DSQL_CHART-->
                    <table class="w-full border-collapse" style="border: 1px solid #8A999E;">
                        <thead class="bg-sf-blue text-white">
                            <tr>
                                <th class="p-3 text-left">Title</th>
                                <th class="p-3 text-left">Code</th>
                                <th class="p-3 text-center">Severity</th>
                                <th class="p-3 text-center">Unresolved occurrences</th>
                                <th class="p-3 text-center">Code Units</th>
                                <th class="p-3 text-center">Percentage</th>
                            </tr>
                        </thead>
                        <tbody class="text-sm">
                            <tr v-if="sortedEwis.length === 0">
                                <td class="p-3" colspan="6" style="color: #64748B;">No unresolved Dynamic SQL occurrences in this analysis.</td>
                            </tr>
                            <template v-for="(entry, index) in sortedEwis" :key="entry.code">
                                <tr class="dsq-ewi-row border-b border-sf-gray hover:bg-blue-50"
                                    :class="{open: dsqlOpenEwi === entry.code}"
                                    :style="index % 2 === 0 ? 'background: #FFFFFF' : 'background: #F9FAFB'"
                                    @click="toggleDsqlEwi(entry.code)">
                                    <td class="p-3 font-semibold">
                                        <span class="expand-icon" aria-hidden="true">&#9656;</span>{{ entry.title }}
                                    </td>
                                    <td class="p-3">{{ entry.code }}</td>
                                    <td class="p-3 text-center">{{ entry.severity }}</td>
                                    <td class="p-3 text-center">{{ entry.count }}</td>
                                    <td class="p-3 text-center">{{ entry.codeUnitCount }}</td>
                                    <td class="p-3 text-center">{{ entry.percentage }}%</td>
                                </tr>
                                <tr v-show="dsqlOpenEwi === entry.code" class="dsq-ewi-details">
                                    <td class="p-3" colspan="6">
                                        <div class="dsq-ewi-body">
                                            <div class="dsq-ewi-block dsq-ewi-what">
                                                <h4>What it is</h4>
                                                <p>{{ entry.whatItIs }}</p>
                                            </div>
                                            <div class="dsq-ewi-block dsq-ewi-why">
                                                <h4>Why it was flagged</h4>
                                                <p>{{ entry.whyFlagged }}</p>
                                            </div>
                                            <div class="dsq-ewi-block dsq-ewi-rec">
                                                <h4>Snowflake recommendation</h4>
                                                <p>{{ entry.snowflakeRecommendation }}</p>
                                            </div>
                                            <a v-if="entry.docUrl" class="dsq-ewi-doc" :href="entry.docUrl" target="_blank" rel="noopener" @click.stop>
                                                Reference: {{ entry.code }}
                                            </a>
                                            <span v-else class="dsq-ewi-doc-fallback">Reference: {{ entry.code }}</span>
                                        </div>
                                    </td>
                                </tr>
                            </template>
                        </tbody>
                    </table>
                </section>

                <section id="key-findings" style="margin-bottom: 48px;">
                    <h2 class="text-3xl font-bold text-sf-dark-blue mb-6 border-b-2 border-sf-blue pb-2">Key Findings</h2>
                    <div style="background: #F8FAFC; padding: 24px; border-radius: 8px; border-left: 4px solid #29B5E8;">
                        <ul style="list-style: disc; margin-left: 24px; line-height: 1.8;">
                            <li v-for="(finding, index) in keyFindings" :key="index" v-html="finding"></li>
                        </ul>
                    </div>
                </section>

                <section id="code-units" style="margin-bottom: 48px;">
                    <!--DSQL_ALL_PROMPT-->
                    <h2 class="text-3xl font-bold text-sf-dark-blue mb-6 border-b-2 border-sf-blue pb-2">Code Units</h2>

                    <div class="dsq-layout">
                        <!-- Left: searchable list -->
                        <div class="dsq-panel dsq-table">
                            <div class="dsq-toolbar">
                                <div class="dsq-search">
                                    <input v-model="searchQuery" type="text" placeholder="Search name, file path..." class="filter-input"/>
                                </div>
                                <select v-model="complexityFilter" class="filter-select">
                                    <option value="all">All complexities</option>
                                    <option value="critical">Critical</option>
                                    <option value="high">High</option>
                                    <option value="medium">Medium</option>
                                    <option value="low">Low</option>
                                </select>
                                <button @click="clearFilters" class="btn-primary">Reset</button>
                                <span class="text-sm text-sf-gray dsq-count">
                                    Showing {{ filteredCodeUnits.length }} of {{ uniqueCodeUnits }} code units
                                </span>
                                <span v-if="pendingOccurrencesCount > 0" class="text-xs dsq-count-note">
                                    {{ pendingOccurrencesCount }} pending unresolved occurrence{{ pendingOccurrencesCount === 1 ? '' : 's' }}
                                </span>
                            </div>

                            <div class="dsq-thead" role="row">
                                <div class="dsq-cell">Name</div>
                                <div class="dsq-cell">Complexity</div>
                                <div class="dsq-cell">Unresolved occurrences</div>
                                <div class="dsq-cell">File</div>
                            </div>

                            <div class="dsq-tbody" role="rowgroup">
                                <div v-if="filteredCodeUnits.length === 0" class="empty-state">
                                    <h3>No results</h3>
                                    <p>Try adjusting filters or search terms.</p>
                                </div>
                                <button
                                    v-for="unit in filteredCodeUnits"
                                    :key="unit.code_unit_id"
                                    class="dsq-row"
                                    role="row"
                                    type="button"
                                    :aria-selected="String(selectedCodeUnitId === unit.code_unit_id)"
                                    @click="selectCodeUnit(unit.code_unit_id)"
                                >
                                    <div class="dsq-cell dsq-name">
                                        <div class="dsq-name-strong dsq-truncate" :title="unit.name">{{ unit.name }}</div>
                                    </div>
                                    <div class="dsq-cell dsq-complexity" :title="unit.maxComplexity" :data-level="unit.maxComplexity">
                                        {{ unit.maxComplexity }}
                                    </div>
                                    <div class="dsq-cell dsq-mono">{{ unit.occurrenceCount }}</div>
                                    <div class="dsq-cell dsq-mono dsq-truncate" :title="unit.filename">{{ unit.filename }}</div>
                                </button>
                            </div>
                        </div>

                        <!-- Right: detail panel -->
                        <aside v-if="!isModalMode" class="dsq-panel dsq-detail" aria-label="Details panel">
                            <div v-if="!selectedCodeUnit" class="empty-state" style="height: 100%;">
                                <h3>Select a code unit</h3>
                                <p>Pick an item from the list to review occurrences and migration notes.</p>
                            </div>

                            <div v-else class="dsq-detail-inner">
                                <div class="dsq-detail-head">
                                    <div class="dsq-detail-title">
                                        <div class="dsq-detail-title-left">
                                            <div class="dsq-detail-name">{{ selectedCodeUnit.name }}</div>
                                        </div>
                                    </div>

                                    <div class="dsq-codeunit-grid">
                                        <div class="dsq-kvs dsq-kvs-compact">
                                            <div class="dsq-k">Complexity</div><div class="dsq-v">{{ selectedCodeUnit.maxComplexity }}</div>
                                            <div class="dsq-k">Unresolved occurrences</div><div class="dsq-v">{{ selectedCodeUnit.occurrenceCount }}</div>
                                            <div class="dsq-k">Filename</div>
                                            <div class="dsq-v dsq-vpath" :title="selectedCodeUnit.filename">{{ selectedCodeUnit.filename }}</div>
                                        </div>

                                        <div class="dsq-codeunit-patterns">
                                            <div class="dsq-k" style="margin-bottom: 6px;">EWIs</div>
                                            <div class="dsq-patterns-wrap">
                                                <div class="dsq-patterns-text" :title="(selectedCodeUnit.categories || []).join(', ')">
                                                    {{ formatPatternList(selectedCodeUnit.categories, showAllPatterns ? 999 : 6) }}
                                                </div>
                                                <button
                                                    v-if="selectedCodeUnit.categories.length > 6"
                                                    type="button"
                                                    class="dsq-link"
                                                    @click="showAllPatterns = !showAllPatterns"
                                                >
                                                    {{ showAllPatterns ? 'Show less' : `+${selectedCodeUnit.categories.length - 6} more` }}
                                                </button>
                                            </div>
                                        </div>
                                    </div>

                                </div>

                                <div class="dsq-detail-body">
                                    <!--DSQL_UNIT_PROMPT-->
                                    <details v-if="!codeUnitAllPending(selectedCodeUnit)" v-for="(occ, idx) in selectedCodeUnit.occurrences" :key="occ.id" class="dsq-occ" :open="idx === 0">
                                        <summary class="dsq-occ-summary">
                                            <div class="dsq-occ-title">
                                                <div class="dsq-occ-top">Occurrence {{ idx + 1 }}</div>
                                                <div class="dsq-occ-meta">
                                                    <span v-if="!isPendingStatus(occ.status)">Line {{ occ.line }} · </span>{{ occ.issue_code || '' }}
                                                    <span v-if="isPendingStatus(occ.status)" class="dsq-occ-status" data-status="pending">Pending</span>
                                                </div>
                                            </div>
                                        </summary>

                                        <div class="dsq-occ-body">
                                            <div class="dsq-occ-tabs" role="tablist" aria-label="Occurrence tabs">
                                                <button
                                                    class="dsq-occ-tab"
                                                    type="button"
                                                    role="tab"
                                                    :aria-selected="getOccurrenceTab(occ.id) === 'sql'"
                                                    @click="setOccurrenceTab(occ.id, 'sql')"
                                                >SQL</button>
                                                <button
                                                    class="dsq-occ-tab"
                                                    type="button"
                                                    role="tab"
                                                    :aria-selected="getOccurrenceTab(occ.id) === 'analysis'"
                                                    @click="setOccurrenceTab(occ.id, 'analysis')"
                                                >Analysis</button>
                                                <button
                                                    class="dsq-occ-tab"
                                                    type="button"
                                                    role="tab"
                                                    :aria-selected="getOccurrenceTab(occ.id) === 'complexity'"
                                                    @click="setOccurrenceTab(occ.id, 'complexity')"
                                                >Complexity</button>
                                                <button
                                                    class="dsq-occ-tab"
                                                    type="button"
                                                    role="tab"
                                                    :aria-selected="getOccurrenceTab(occ.id) === 'migration'"
                                                    @click="setOccurrenceTab(occ.id, 'migration')"
                                                >Migration</button>
                                            </div>

                                            <!-- SQL tab -->
                                            <div v-if="getOccurrenceTab(occ.id) === 'sql'" class="dsq-occ-pane">
<!--DSQL_OCC_PROMPT-->
                                                <div class="dsq-sql-stack">
                                            <div class="dsq-sql-block">
                                                <div class="dsq-sql-meta" v-if="occ.issue_code">
                                                    <span class="dsq-sql-label">EWI</span>
                                                    <span class="dsq-sql-value">{{ occ.issue_code }}</span>
                                                </div>
                                                        <div class="section-title">Generated SQL</div>
                                                        <div class="dsq-hint">Best-effort example of the SQL this code builds at runtime (may not match exact runtime values).</div>
                                                        <pre class="dsq-code">{{ occ.generated_sql || 'No generated SQL available.' }}</pre>
                                                    </div>
                                                    <div class="dsq-sql-block">
                                                        <div class="section-title">Original SQL (procedure)</div>
                                                        <pre class="dsq-code">{{ occ.procedure_source || 'No source code available.' }}</pre>
                                                    </div>
                                                </div>
                                            </div>

                                            <!-- Analysis tab -->
                                            <div v-else-if="getOccurrenceTab(occ.id) === 'analysis'" class="dsq-occ-pane">
<!--DSQL_OCC_PROMPT-->
                                                <div class="text-block">{{ occ.parsedNotes.justification || occ.notes || 'No analysis available.' }}</div>
                                            </div>

                                            <!-- Complexity tab -->
                                            <div v-else-if="getOccurrenceTab(occ.id) === 'complexity'" class="dsq-occ-pane">
                                                <pre class="dsq-code">{{ occ.parsedNotes.complexity || (occ.complexity || '').toUpperCase() || 'No complexity details available.' }}</pre>
                                            </div>

                                            <!-- Migration tab -->
                                            <div v-else class="dsq-occ-pane">
<!--DSQL_OCC_PROMPT-->
                                                <pre class="dsq-code">{{ occ.parsedNotes.migration_considerations || 'No migration considerations provided.' }}</pre>
                                            </div>
                                        </div>
                                    </details>
                                </div>
                            </div>
                        </aside>

                        <!-- Modal details (used when the split view would be cramped) -->
                        <div
                            v-if="isModalMode && isDetailModalOpen"
                            class="dsq-modal-overlay"
                            role="dialog"
                            aria-modal="true"
                            @click="closeDetailModal"
                        >
                            <div class="dsq-modal" @click.stop>
                                <div class="dsq-modal-bar">
                                    <div class="dsq-modal-title">
                                        {{ selectedCodeUnit ? selectedCodeUnit.name : 'Code Unit Details' }}
                                    </div>
                                    <button type="button" class="dsq-modal-close" @click="closeDetailModal">Close</button>
                                </div>

                                <div class="dsq-modal-body">
                                    <div v-if="!selectedCodeUnit" class="empty-state">
                                        <h3>Select a code unit</h3>
                                        <p>Pick an item from the list to review occurrences and migration notes.</p>
                                    </div>

                                    <div v-else class="dsq-detail-inner">
                                        <div class="dsq-detail-head">
                                            <div class="dsq-detail-title">
                                                <div class="dsq-detail-title-left">
                                                    <div class="dsq-detail-name">{{ selectedCodeUnit.name }}</div>
                                                </div>
                                            </div>

                                            <div class="dsq-codeunit-grid">
                                                <div class="dsq-kvs dsq-kvs-compact">
                                            <div class="dsq-k">Complexity</div><div class="dsq-v">{{ selectedCodeUnit.maxComplexity }}</div>
                                            <div class="dsq-k">Unresolved occurrences</div><div class="dsq-v">{{ selectedCodeUnit.occurrenceCount }}</div>
                                                    <div class="dsq-k">Filename</div>
                                                    <div class="dsq-v dsq-vpath" :title="selectedCodeUnit.filename">{{ selectedCodeUnit.filename }}</div>
                                                </div>

                                                <div class="dsq-codeunit-patterns">
                                                    <div class="dsq-k" style="margin-bottom: 6px;">EWIs</div>
                                                    <div class="dsq-patterns-wrap">
                                                        <div class="dsq-patterns-text" :title="(selectedCodeUnit.categories || []).join(', ')">
                                                            {{ formatPatternList(selectedCodeUnit.categories, showAllPatterns ? 999 : 6) }}
                                                        </div>
                                                        <button
                                                            v-if="selectedCodeUnit.categories.length > 6"
                                                            type="button"
                                                            class="dsq-link"
                                                            @click="showAllPatterns = !showAllPatterns"
                                                        >
                                                            {{ showAllPatterns ? 'Show less' : `+${selectedCodeUnit.categories.length - 6} more` }}
                                                        </button>
                                                    </div>
                                                </div>
                                            </div>
                                        </div>

                                        <div class="dsq-detail-body">
                                            <!--DSQL_UNIT_PROMPT-->
                                            <details v-if="!codeUnitAllPending(selectedCodeUnit)" v-for="(occ, idx) in selectedCodeUnit.occurrences" :key="occ.id" class="dsq-occ" :open="idx === 0">
                                                <summary class="dsq-occ-summary">
                                                    <div class="dsq-occ-title">
                                                        <div class="dsq-occ-top">Occurrence {{ idx + 1 }}</div>
                                                        <div class="dsq-occ-meta">
                                                            <span v-if="!isPendingStatus(occ.status)">Line {{ occ.line }} · </span>{{ occ.issue_code || '' }}
                                                            <span v-if="isPendingStatus(occ.status)" class="dsq-occ-status" data-status="pending">Pending</span>
                                                        </div>
                                                    </div>
                                                </summary>

                                                <div class="dsq-occ-body">
                                                    <div class="dsq-occ-tabs" role="tablist" aria-label="Occurrence tabs">
                                                        <button class="dsq-occ-tab" type="button" role="tab" :aria-selected="getOccurrenceTab(occ.id) === 'sql'" @click="setOccurrenceTab(occ.id, 'sql')">SQL</button>
                                                        <button class="dsq-occ-tab" type="button" role="tab" :aria-selected="getOccurrenceTab(occ.id) === 'analysis'" @click="setOccurrenceTab(occ.id, 'analysis')">Analysis</button>
                                                        <button class="dsq-occ-tab" type="button" role="tab" :aria-selected="getOccurrenceTab(occ.id) === 'complexity'" @click="setOccurrenceTab(occ.id, 'complexity')">Complexity</button>
                                                        <button class="dsq-occ-tab" type="button" role="tab" :aria-selected="getOccurrenceTab(occ.id) === 'migration'" @click="setOccurrenceTab(occ.id, 'migration')">Migration</button>
                                                    </div>

                                                    <div v-if="getOccurrenceTab(occ.id) === 'sql'" class="dsq-occ-pane">
<!--DSQL_OCC_PROMPT-->
                                                        <div class="dsq-sql-stack">
                                                            <div class="dsq-sql-block">
                                                                <div class="dsq-sql-meta" v-if="occ.issue_code">
                                                                    <span class="dsq-sql-label">EWI</span>
                                                                    <span class="dsq-sql-value">{{ occ.issue_code }}</span>
                                                                </div>
                                                                <div class="section-title">Generated SQL</div>
                                                                <div class="dsq-hint">Best-effort example of the SQL this code builds at runtime (may not match exact runtime values).</div>
                                                                <pre class="dsq-code">{{ occ.generated_sql || 'No generated SQL available.' }}</pre>
                                                            </div>
                                                            <div class="dsq-sql-block">
                                                                <div class="section-title">Original SQL (procedure)</div>
                                                                <pre class="dsq-code">{{ occ.procedure_source || 'No source code available.' }}</pre>
                                                            </div>
                                                        </div>
                                                    </div>

                                                    <div v-else-if="getOccurrenceTab(occ.id) === 'analysis'" class="dsq-occ-pane">
<!--DSQL_OCC_PROMPT-->
                                                        <div class="text-block">{{ occ.parsedNotes.justification || occ.notes || 'No analysis available.' }}</div>
                                                    </div>

                                                    <div v-else-if="getOccurrenceTab(occ.id) === 'complexity'" class="dsq-occ-pane">
                                                        <pre class="dsq-code">{{ occ.parsedNotes.complexity || (occ.complexity || '').toUpperCase() || 'No complexity details available.' }}</pre>
                                                    </div>

                                                    <div v-else class="dsq-occ-pane">
<!--DSQL_OCC_PROMPT-->
                                                        <pre class="dsq-code">{{ occ.parsedNotes.migration_considerations || 'No migration considerations provided.' }}</pre>
                                                    </div>
                                                </div>
                                            </details>
                                        </div>
                                    </div>
                                </div>
                            </div>
                        </div>
                    </div>
                </section>
            </div>
        """
        dynamic_sql_html = (
            dynamic_sql_html
            .replace("<!--DSQL_CHART-->", pattern_chart_card)
            .replace("<!--DSQL_OCC_PROMPT-->", dynamic_sql_occ_prompt)
            .replace("<!--DSQL_ALL_PROMPT-->", dynamic_sql_all_prompt)
            .replace("<!--DSQL_UNIT_PROMPT-->", dynamic_sql_unit_prompt)
            .replace(
                "<!--DSQL_KPI_UNITS-->",
                html_escape_module.escape(DSQL_KPI_TOOLTIPS["code_units"], quote=True),
            )
            .replace(
                "<!--DSQL_KPI_UNRESOLVED-->",
                html_escape_module.escape(DSQL_KPI_TOOLTIPS["unresolved"], quote=True),
            )
        )
    else:
        dynamic_sql_html = """
            <div class="tab-content print-compact" :class="{active: activeTab === 'dynamic-sql'}">
                <h2 class="text-3xl font-bold text-sf-dark-blue mb-6 border-b-2 border-sf-blue pb-2">
                    Dynamic SQL Report
                </h2>
                <div class="empty-state">
                    <h3>No Data Available</h3>
                    <p>Dynamic SQL report data was not provided.</p>
                </div>
            </div>
        """

    data_migration_html = ""
    data_migration_css = ""
    data_migration_js = ""
    if DATA_MIGRATION_SUPPORT:
        data_migration_html, data_migration_css, data_migration_js = (
            generate_data_migration_html_content(data_migration_readiness)
        )

    testing_html = ""
    testing_css = ""
    testing_js = ""
    if TESTING_SUPPORT:
        testing_html, testing_css, testing_js = generate_testing_html_content(
            testing_readiness
        )

    virtualization_html = ""
    virtualization_nav_html = ""
    if show_virtualization:
        virtualization_html = """
        <div class="tab-content" :class="{active: activeTab === 'virtualization'}">
            <div style="margin-bottom: 32px;">
                <h1 style="font-size: 1.875rem; font-weight: 800; color: #102E46; margin-bottom: 12px;">
                    Virtualization
                </h1>
                <p style="color: #64748B; font-size: 1.1rem;">
                    Some Teradata workloads rely on data virtualization to keep applications running
                    against a Teradata-compatible interface while the underlying data lives
                    elsewhere. This product doesn't yet produce an automatic, detailed virtualization
                    plan for your workload.
                </p>
            </div>
            <div style="margin-bottom: 24px;">
                <h3 style="font-size: 1.1rem; font-weight: 700; color: #102E46; margin-bottom: 8px;">Get help with virtualization planning</h3>
                <p style="color: #64748B; font-size: 1.1rem;">
                    If your workload depends on virtualization and you'd like guidance on how it
                    fits into your Snowflake migration, reach out to your Snowflake account team to
                    get connected with the right specialists.
                </p>
            </div>
        </div>
    """
        virtualization_nav_html = f"""
                <a href="{_section_href('virtualization', home_href)}" class="nav-section" data-tab="virtualization" :class="{{active: activeTab === 'virtualization'}}">
                    <span>Virtualization</span>
                </a>
        """

    conversion_issues_html = render_conversion_issues_tab(
        conversion_issues_artifact,
        project_dir,
        include_samples=True,
    )

    for _part_name, _part in (
        ("journey", journey_overview_html),
        ("discovery", discovery_html),
        ("use-cases", business_use_cases_html),
        ("overview", overview_html),
        ("conversion-issues", conversion_issues_html),
        ("effort", effort_tab_html),
        ("exclusion", exclusion_html),
        ("dynamic-sql", dynamic_sql_html),
        ("waves", waves_html),
        ("waves-js", waves_js),
        ("etl", etl_tab_content),
        ("ssis", ssis_html),
        ("informatica", informatica_html),
        ("datastage", datastage_html),
        ("json-exclusion", json_data_exclusion),
        ("json-dynamic", json_data_dynamic),
        ("data-migration", data_migration_html),
        ("testing", testing_html),
    ):
        _n = len(_part or "")
        print(
            f"  [html-part] {_part_name}: {_n:,} chars ({_n / (1024 * 1024):.1f} MiB)",
            flush=True,
        )

    def _compose(
        *,
        initial_active_tab: str,
        journey_overview_html: str,
        discovery_html: str,
        business_use_cases_html: str,
        overview_html: str,
        conversion_issues_html: str,
        effort_tab_html: str,
        exclusion_html: str,
        dynamic_sql_html: str,
        waves_html: str,
        etl_tab_content: str,
        data_migration_html: str,
        testing_html: str,
        virtualization_html: str,
        waves_js: str,
        json_data_dynamic: str,
        export_data_json: str,
        ssis_js: str,
        informatica_js: str,
        datastage_js: str,
        data_lineage_js: str,
        anti_patterns_js: str,
        workload_insights_javascript: str,
        data_migration_js: str,
        testing_js: str,
        exclusion_category_js: str,
        dynamic_sql_pattern_js: str,
        effort_overrides_js: str,
    ) -> str:
        """One page of the report: the shared shell, sidebar, styles and Vue app.

        Every file in the report folder is rendered by this same template, so the
        look and the behaviour cannot drift apart. Only the pane (and the data that
        pane's scripts read) is filled in; the other panes stay empty.
        """
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{assessment_title_prefix}Migration Assessment Report</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap" rel="stylesheet">
    <script src="https://cdn.tailwindcss.com"></script>
    <script src="https://cdn.jsdelivr.net/npm/vue@3/dist/vue.global.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/chartjs-plugin-datalabels@2.2.0"></script>
    <script src="https://cdn.sheetjs.com/xlsx-0.20.1/package/dist/xlsx.full.min.js"></script>
    <script>
      tailwind.config = {{
        theme: {{
          extend: {{
            colors: {{
              'sf-blue': '#29B5E8',
              'sf-dark-blue': '#11567F',
              'sf-deep-blue': '#003545',
              'sf-navy': '#102E46',
              'sf-orange': '#FF9F36',
              'sf-cyan': '#71D3DC',
              'sf-purple': '#7D44CF',
              'sf-pink': '#D45B90',
              'sf-gray': '#8A999E',
              'sf-dark-gray': '#24323D'
            }}
          }}
        }}
      }}
    </script>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}

        /* Shared assessment cards + tables — Conversion Issues / Effort Estimates style */
        .effort-cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; margin-bottom: 1.5rem; }}
        .effort-card {{ background: white; border: 1px solid #E2E8F0; border-radius: 12px; padding: 20px; box-shadow: 0 2px 4px rgba(0,0,0,0.05); transition: all 0.2s; }}
        .effort-card:hover {{ transform: translateY(-2px); box-shadow: 0 4px 8px rgba(0,0,0,0.15); }}
        /* Workload Inventory: an info banner like the report's others (a left accent,
           bold labels, plain values), then two side-by-side tables, stacked only on a phone's width. */
        .workload-inventory {{ margin-bottom: 40px; }}
        .inventory-chip {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; background: #F0F9FF; border: 1px solid #B6D5F3; border-left: 4px solid #29B5E8; border-radius: 8px; padding: 10px 12px; color: #1E4E79; font-size: 0.9rem; font-weight: 400; margin-bottom: 16px; }}
        .inventory-chip strong {{ font-weight: 700; color: #1E4E79; }}
        .inventory-chip .info-icon {{ margin-left: 4px; width: 18px; height: 18px; font-size: 12px; background: #DBEAFE; color: #3B82F6; }}
        .inventory-chip .info-icon:hover, .inventory-chip .info-icon:focus {{ background: #3B82F6; color: white; }}
        .inventory-chip .info-icon:focus .tooltip {{ visibility: visible; opacity: 1; }}
        .inventory-tables {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; align-items: start; }}
        .inventory-tables .effort-table-wrap {{ margin-bottom: 0; }}
        @media (max-width: 640px) {{ .inventory-tables {{ grid-template-columns: minmax(0, 1fr); }} }}
        .inventory-tip[data-tooltip] {{ cursor: help; border-bottom: 1px dotted currentColor; }}
        .effort-card-num {{ font-size: 28px; font-weight: 800; color: #1E252F; }}
        .effort-card-lbl {{ font-size: 14px; font-weight: 400; color: #5D6A85; line-height: 1.25rem; margin-top: 4px; }}
        .effort-table-wrap {{ overflow-x: auto; margin-bottom: 24px; }}
        .effort-table {{ width: 100%; border-collapse: collapse; background: white; border-radius: 8px; overflow: hidden; border: 1px solid #E2E8F0; }}
        .effort-table th, .effort-table td {{ padding: 0.75rem; text-align: left; border-bottom: 1px solid #E2E8F0; font-size: 0.85rem; color: #1E252F; }}
        .effort-table th {{ background: #F8FAFC; font-weight: 600; text-transform: none; letter-spacing: 0; }}
        .effort-table tbody tr:hover {{ background: #F1F5F9; }}
        .effort-table td.num, .effort-table th.num {{ text-align: right; }}
        .effort-table td.ctr, .effort-table th.ctr {{ text-align: center; }}
        .effort-table.compact th, .effort-table.compact td {{ padding: 0.5rem 0.6rem; font-size: 0.8rem; }}
        .effort-table.sticky thead th {{ position: sticky; top: 0; z-index: 1; }}
        .effort-table tr.effort-total td {{ background: #E0F2FE; font-weight: 700; color: #102E46; }}
        /* The grouping note is a full sentence. Cap the column so it wraps
           instead of stretching the calculator across the page. */
        .effort-table td.effort-comments {{ color: #64748B; font-size: 0.85rem; }}
        .effort-comments-body {{ max-width: 56ch; overflow-wrap: break-word; }}
        /* Interactive effort calculator: editable per-band rates and their paired
           Snowflake values. */
        .effort-band-legend {{ display: flex; flex-wrap: wrap; gap: 4px 18px; margin-bottom: 12px; color: #5D6A85; font-size: 0.8rem; line-height: 1.5; }}
        .effort-band-legend-lead {{ flex: 0 0 100%; font-weight: 600; color: #1E252F; }}
        .effort-toolbar {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 12px; }}
        /* Explanatory prose. Capped only against the extreme: on a wide monitor an
           uncapped paragraph runs past 180 characters a line, but a cap much below the
           tables beside it reads as a broken layout rather than a measure. */
        .effort-lead {{ max-width: min(100%, 110ch); color: #5D6A85; font-size: 0.95rem; line-height: 1.65; margin: 0 0 12px; }}
        /* One menu instead of three buttons: the file format is ours to know, not the
           reader's, and each action explains itself in its own sub-label. */
        .effort-menu-wrap {{ position: relative; }}
        .effort-menu-btn {{ display: inline-flex; align-items: center; gap: 6px; }}
        .effort-menu-backdrop {{ position: fixed; inset: 0; z-index: 40; }}
        .effort-menu {{
            position: absolute; top: calc(100% + 4px); left: 0; z-index: 41; min-width: 320px;
            background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 8px; padding: 4px;
            box-shadow: 0 8px 24px rgba(16, 46, 70, 0.14);
        }}
        .effort-menu-item {{
            display: flex; align-items: flex-start; gap: 10px; width: 100%; text-align: left;
            background: none; border: 0; border-radius: 6px; padding: 8px 10px; cursor: pointer;
            font: inherit; color: #102E46;
        }}
        .effort-menu-item:hover:not(:disabled) {{ background: #F0F9FF; }}
        .effort-menu-item:disabled {{ cursor: default; color: #94A3B8; }}
        .effort-menu-icon {{ display: inline-flex; margin-top: 2px; color: #64748B; }}
        .effort-menu-danger:not(:disabled) {{ color: #B42318; }}
        .effort-menu-danger:not(:disabled) .effort-menu-icon {{ color: #B42318; }}
        .effort-menu-text {{ display: flex; flex-direction: column; gap: 2px; }}
        .effort-menu-label {{ font-size: 0.85rem; font-weight: 600; }}
        .effort-menu-sub {{ font-size: 0.78rem; font-weight: 400; color: #64748B; line-height: 1.35; }}
        .effort-btn {{ background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 12px; font-size: 0.82rem; font-weight: 600; color: #005C8F; cursor: pointer; }}
        .effort-btn:hover:not(:disabled) {{ background: #F0F9FF; border-color: #005C8F; }}
        .effort-btn:disabled {{ color: #94A3B8; border-color: #E2E8F0; cursor: default; }}
        .effort-badge {{ background: #E0F2FE; color: #0369A1; border-radius: 999px; padding: 3px 10px; font-size: 0.78rem; font-weight: 600; }}
        .effort-notice {{ color: #0369A1; background: #F0F9FF; border: 1px solid #BAE6FD; border-radius: 6px; padding: 8px 12px; font-size: 0.82rem; margin: 0 0 12px; }}
        .effort-warning {{ color: #92400E; background: #FFFBEB; border: 1px solid #FDE68A; border-radius: 6px; padding: 8px 12px; font-size: 0.82rem; margin: 0 0 12px; }}
        .effort-input {{ width: 4.5rem; height: 24px; box-sizing: border-box; text-align: right; padding: 2px 6px; border: 1px solid #CBD5E1; border-radius: 4px; font-size: 0.85rem; font-family: inherit; color: #1E252F; background: #FFFFFF; }}
        /* Option C: a light box around each editable number, inset from the cell. */
        .effort-sheet td:has(> .effort-input) {{ padding: 0; }}
        .effort-sheet td:has(> .effort-input) > span {{ display: block; padding: 2px 8px; }}
        .effort-sheet .effort-input {{
            width: calc(100% - 8px); min-width: 0; height: 24px; margin: 3px 4px;
            display: block; box-sizing: border-box; border: 0; border-radius: 0;
            padding: 2px 6px; background: #FFFFFF; box-shadow: inset 0 0 0 1px #CBD5E1;
        }}
        .effort-input:focus {{ outline: 2px solid #93C5FD; outline-offset: 0; border-color: #005C8F; }}
        .effort-sheet .effort-input:focus {{ outline: 2px solid #005C8F; outline-offset: 0; box-shadow: none; }}
        .effort-input:disabled {{ background: #F1F5F9; color: #94A3B8; cursor: not-allowed; }}
        .effort-input-error {{ border-color: #DC2626; background: #FEF2F2; }}
        .effort-sheet .effort-input.effort-input-error {{ box-shadow: inset 0 0 0 1px #DC2626; background: #FEF2F2; }}
        .effort-error {{ display: block; color: #B91C1C; font-size: 0.72rem; margin-top: 2px; }}
        .effort-sf-note {{ display: block; color: #64748B; font-size: 0.72rem; font-weight: 400; margin-top: 2px; white-space: nowrap; }}
        .effort-ewi-link {{
            display: block; margin-top: 4px; padding: 0; border: 0; background: transparent;
            color: #0284C7; font: inherit; font-size: 0.78rem; font-weight: 600; cursor: pointer;
            text-align: left;
        }}
        .effort-ewi-link:hover {{ text-decoration: underline; }}
        .effort-ewi-modal-overlay {{
            position: fixed; inset: 0; background: rgba(0, 0, 0, 0.35); z-index: 2000;
            display: flex; align-items: center; justify-content: center; padding: 24px;
            overflow: auto;
        }}
        .effort-ewi-modal {{
            width: 100%; max-width: 720px; height: 36rem; max-height: 90vh;
            display: flex; flex-direction: column;
            background: #FFFFFF; border-radius: 14px;
            border: 1px solid rgba(227, 232, 238, 0.95); box-shadow: 0 18px 60px rgba(0, 0, 0, 0.25);
            overflow: hidden;
        }}
        .effort-ewi-modal-bar {{
            flex: 0 0 56px; height: 56px; padding: 0 14px; display: flex; align-items: center;
            justify-content: space-between; border-bottom: 1px solid #E3E8EE; background: #F8FAFC;
        }}
        .effort-ewi-modal-title {{
            font-weight: 800; color: #11567F; font-size: 0.95rem; overflow: hidden;
            text-overflow: ellipsis; white-space: nowrap; max-width: 80%;
        }}
        .effort-ewi-modal-close {{
            border: 1px solid #E3E8EE; background: #FFFFFF; color: #11567F; font-weight: 800;
            padding: 8px 12px; border-radius: 10px; cursor: pointer;
        }}
        .effort-ewi-modal-close:hover {{
            background: rgba(41, 181, 232, 0.06); border-color: rgba(41, 181, 232, 0.35);
        }}
        .effort-ewi-modal-body {{
            flex: 1 1 auto; min-height: 0; overflow: auto; padding: 16px;
        }}
        .effort-ewi-doc-link {{
            color: #0C7AA6; text-decoration: none;
        }}
        .effort-ewi-doc-link:hover {{
            text-decoration: underline;
        }}
        .effort-ewi-tip {{
            cursor: help; text-decoration: underline dotted; text-underline-offset: 3px;
        }}
        .effort-table tr.effort-row-overridden td {{ background: #FFFDF5; }}
        .effort-table tr.effort-row-overridden:hover td {{ background: #FEF9E7; }}
        /* Spreadsheet lines: lines of one object type sit tight, and a heavier rule
           separates each object type from the next. */
        .effort-sheet {{ border-collapse: collapse; table-layout: fixed; width: 100%; }}
        .effort-sheet td {{ vertical-align: middle; padding: 3px 8px; }}
        .effort-sheet thead th, .effort-sheet thead th.num, .effort-sheet thead th.ctr {{ text-align: center; white-space: nowrap; }}
        .effort-sheet th, .effort-sheet td {{ border-right: 1px solid #CBD5E1; }}
        .effort-sheet tr > :first-child {{ border-left: 1px solid #CBD5E1; }}
        .effort-sheet tbody tr.effort-line-first td {{ border-top: 2px solid #CBD5E1; }}
        .effort-sheet td.effort-line-total {{ font-weight: 600; font-variant-numeric: tabular-nums; }}
        /* Narrow enough that Comments keeps a readable measure on a laptop; below
           the table's min-width the wrapper scrolls sideways instead of squeezing. */
        .effort-sheet {{ min-width: 1080px; }}
        .effort-col-type {{ width: 180px; }}
        .effort-col-category {{ width: 110px; }}
        .effort-col-count {{ width: 95px; }}
        .effort-col-rate {{ width: 115px; }}
        .effort-col-fixed {{ width: 105px; }}
        .effort-col-grouping {{ width: 100px; }}
        .effort-col-total {{ width: 105px; }}
        .effort-sheet thead th {{ padding: 8px; }}
        /* Print fits the calculator to the page width: every column, Comments
           included, stays on the page instead of running off its right edge. */
        @media print {{
            .effort-table-wrap:has(> .effort-sheet) {{ overflow: visible; }}
            .effort-sheet {{ min-width: 0; width: 100%; }}
            .effort-sheet th, .effort-sheet td {{ font-size: 0.62rem; padding: 2px 4px; }}
            .effort-sheet thead th, .effort-sheet thead th.num, .effort-sheet thead th.ctr {{ white-space: normal; padding: 4px; }}
            .effort-sheet tr {{ break-inside: avoid; page-break-inside: avoid; }}
            .effort-col-type {{ width: 13%; }}
            .effort-col-category {{ width: 10%; }}
            .effort-col-count {{ width: 7%; }}
            .effort-col-rate {{ width: 10%; }}
            .effort-col-fixed {{ width: 9%; }}
            .effort-col-grouping {{ width: 8%; }}
            .effort-col-total {{ width: 9%; }}
            .effort-sheet .effort-comments-body {{ max-width: none; font-size: 0.6rem; }}
            .effort-sheet .effort-ewi-link {{ font-size: 0.6rem; }}
            .effort-sheet .effort-sf-note {{ white-space: normal; font-size: 0.56rem; }}
            .effort-sheet .effort-input {{ font-size: inherit; height: auto; padding: 1px 3px; }}
            .effort-section-toggle {{ padding: 4px 6px; font-size: 0.66rem; }}
        }}
        .effort-sheet td.effort-type-cell {{ vertical-align: middle; }}
        .effort-sheet td.effort-comments {{ vertical-align: top; }}
        .effort-comments-body {{ font-size: 0.78rem; color: #475569; line-height: 1.45; white-space: normal; }}
        .effort-comment-note {{ display: block; margin-top: 4px; color: #64748B; }}
        /* Section banner: the only divider in the table, so a reader can tell at a
           glance which pricing rule the rows below it follow. */
        .effort-table th.effort-section {{
            text-align: left; background: #E0F2FE; padding: 0;
            border-top: 1px solid #E2E8F0;
        }}
        /* The whole banner is the control, so the hit area is the row, not a glyph. */
        .effort-section-toggle {{
            display: flex; align-items: center; gap: 8px; width: 100%; background: none;
            border: 0; padding: 9px 14px; font: inherit; font-size: 0.82rem; font-weight: 700;
            color: #102E46; text-align: left; cursor: pointer;
        }}
        .effort-section-toggle:hover {{ background: #CDEBFB; }}
        .effort-chevron {{ display: inline-flex; color: #64748B; }}
        .effort-section-blurb {{ font-weight: 400; color: #64748B; }}
        /* The subtotal sits in the Total hours column, so it reads as the sum of that
           column's lines; the banner title spans the columns to its left. */
        .effort-table th.effort-section-total {{
            text-align: right; padding: 9px 8px; color: #102E46;
            font-weight: 700; font-variant-numeric: tabular-nums;
        }}
        .effort-table tr.effort-total td {{ border-top: 2px solid #CBD5E1; }}
        .effort-muted {{ color: #64748B; font-size: 0.85rem; }}
        .nav-preview-badge {{
            display: inline-block;
            margin-left: 6px;
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 0.65rem;
            font-weight: 600;
            background: #E0F2FE;
            color: #0284C7;
            vertical-align: middle;
            letter-spacing: 0.02em;
        }}

        :root {{
            /* Snowflake color palette - aligned with waves-generator */
            --sf-blue: #29B5E8;
            --sf-dark-blue: #11567F;
            --sf-deep-blue: #003545;
            --sf-navy: #102E46;
            --sf-orange: #FF9F36;
            --sf-cyan: #71D3DC;
            --sf-purple: #7D44CF;
            --sf-pink: #D45B90;
            --sf-gray: #8A999E;
            --sf-dark-gray: #24323D;
            
            /* Semantic colors */
            --primary-color: var(--sf-blue);
            --secondary-color: var(--sf-dark-blue);
            --success-color: #10b981;
            --warning-color: var(--sf-orange);
            --danger-color: #ef4444;
            --info-color: var(--sf-cyan);
            --bg-color: #f8fafc;
            --card-bg: #ffffff;
            --text-primary: #000000;
            --text-secondary: var(--sf-gray);
            --border-color: #e2e8f0;
            --nav-bg: var(--sf-navy);
            --nav-hover: var(--sf-blue);
        }}
        
        body {{
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            margin: 0;
            padding: 0;
            background: #FFFFFF;
            -webkit-font-smoothing: antialiased;
            -moz-osx-font-smoothing: grayscale;
        }}
        .sidebar {{
            width: 268px;
            position: fixed;
            height: 100vh;
            background: #F7F7F7;
            color: #2A3342;
            overflow-y: auto;
            border-right: 1px solid #D5DAE4;
        }}
        /* Stellar StatusBadge variant="neutral", inlined because this page has no
           React build. Height is unset on purpose so long names wrap, not clip. */
        .status-badge-neutral {{
            display: inline-block;
            max-width: 100%;
            margin-top: 6px;
            padding: 2px 6px;
            border-radius: 4px;
            background: rgba(5, 25, 58, 0.07); /* stellar color-background-neutral */
            color: #23272C;
            font-size: 12px;
            font-weight: 600;
            line-height: 18px;
            overflow-wrap: break-word;
        }}
        .content {{
            margin-left: 268px;
            padding: 2rem;
            background: #FFFFFF;
        }}
        .nav-link {{
            display: flex;
            align-items: center;
            gap: 12px;
            min-height: 30px;
            padding: 0 16px;
            margin: 0 16px;
            border-radius: 4px;
            color: #2A3342;
            text-decoration: none;
            transition: background 0.2s;
            cursor: pointer;
            font-size: 14px;
            font-weight: 400;
        }}
        .nav-link:hover {{
            background: #D5DAE4;
        }}
        .nav-link.active {{
            background: #D6E6FF;
            color: #1A6CE7;
        }}
        /* Effort Estimates is the longest Code/ETL label and sits close enough
           to the sidebar edge that a wider font fallback would wrap it, and the
           fixed row height would clip the second line. */
        .nav-link[data-tab="effort-estimates"] {{
            white-space: nowrap;
        }}
        .nav-sublist {{
            padding: 4px 0 8px 0;
        }}
        .nav-subhead {{
            display: block;
            padding: 8px 16px 2px 24px;
            margin: 0 16px;
            color: #2A3342;
            font-size: 11px;
            font-weight: 600;
            letter-spacing: 0.04em;
            text-transform: uppercase;
        }}
        .nav-sublink {{
            display: block;
            min-height: 30px;
            padding: 6px 16px 6px 24px;
            line-height: 1.25;
            white-space: normal;
            margin: 0 16px;
            border-radius: 4px;
            color: #5C6775;
            font-size: 13px;
            text-decoration: none;
            cursor: pointer;
            font-weight: 400;
        }}
        .nav-sublink:hover {{
            color: #2A3342;
            background: #D5DAE4;
        }}
        .nav-section {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
            min-height: 34px;
            padding: 0 16px;
            margin: 2px 16px;
            border-radius: 4px;
            color: #2A3342;
            font-size: 14px;
            font-weight: 600;
            text-decoration: none;
            cursor: pointer;
            transition: background 0.2s;
        }}
        .nav-section:hover {{
            background: #D5DAE4;
        }}
        .nav-section.active {{
            background: #D6E6FF;
            color: #1A6CE7;
        }}
        .nav-group {{
            padding: 2px 0 6px 8px;
        }}

        /* Migration Journey Overview (entry point) */
        .journey-hero {{
            background: linear-gradient(135deg, #F0F9FF 0%, #FFFFFF 65%);
            border: 1px solid #E2E8F0;
            border-radius: 16px;
            padding: 36px 40px;
            margin-bottom: 28px;
        }}
        .journey-hero h1 {{
            color: #102E46;
            font-size: 2rem;
            font-weight: 800;
            margin: 0 0 12px 0;
        }}
        .journey-hero p {{
            color: #64748B;
            font-size: 1.1rem;
            line-height: 1.6;
            margin: 0;
            max-width: 760px;
        }}
        .journey-actions {{
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 12px;
            margin-top: 20px;
        }}
        .journey-pill {{
            display: inline-flex;
            align-items: center;
            background: #E0F2FE;
            color: #0284C7;
            padding: 6px 14px;
            border-radius: 999px;
            font-size: 0.85rem;
            font-weight: 600;
        }}
        .journey-footer {{
            display: flex;
            justify-content: flex-start;
            margin-top: 8px;
        }}
        .journey-download {{
            display: inline-flex;
            align-items: center;
            color: #64748B;
            padding: 4px 0;
            font-size: 0.85rem;
            font-weight: 500;
            text-decoration: none;
        }}
        .journey-download:hover {{
            color: #0284C7;
            text-decoration: underline;
        }}
        .journey-grid {{
            display: flex;
            flex-direction: column;
            gap: 12px;
        }}
        .journey-card {{
            display: flex;
            align-items: center;
            gap: 20px;
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            padding: 20px 24px;
            cursor: pointer;
            color: inherit;
            text-decoration: none;
            transition: border-color 0.2s, box-shadow 0.2s, transform 0.2s;
        }}
        .journey-card:hover {{
            border-color: #29B5E8;
            box-shadow: 0 4px 14px rgba(41, 181, 232, 0.12);
            transform: translateX(4px);
        }}
        .journey-badge {{
            flex-shrink: 0;
            display: flex;
            align-items: center;
            justify-content: center;
            width: 40px;
            height: 40px;
            border-radius: 10px;
            background: #E0F2FE;
            color: #0284C7;
            font-size: 1.05rem;
            font-weight: 800;
        }}
        .journey-card-body {{
            flex: 1;
            min-width: 0;
        }}
        .journey-card h3 {{
            margin: 0 0 4px 0;
            color: #102E46;
            font-size: 1.1rem;
            font-weight: 700;
        }}
        .journey-card p {{
            color: #64748B;
            font-size: 0.9rem;
            line-height: 1.5;
            margin: 0;
        }}
        .journey-cta {{
            flex-shrink: 0;
            display: inline-flex;
            align-items: center;
            color: #94A3B8;
        }}
        .journey-card:hover .journey-cta {{
            color: #29B5E8;
        }}
        .journey-cta svg {{
            transition: transform 0.2s;
        }}
        .journey-card:hover .journey-cta svg {{
            transform: translateX(4px);
        }}

        /* Exclusion Report Styles */
        .header {{
            background: #FFFFFF;
            color: #102E46;
            padding: 1.5rem 1.5rem;
            border-radius: 12px;
            margin-bottom: 2rem;
            border: 1px solid #D5DAE4;
            box-shadow: 0 1px 3px rgba(0,0,0,0.06);
        }}
        .header h1 {{
            font-size: 1.625rem;
            font-weight: 800;
            margin-bottom: 0.5rem;
            color: #102E46;
        }}
        .header p {{
            font-size: 1rem;
            opacity: 1;
            color: #64748B;
        }}
        .section {{
            background: var(--card-bg);
            border-radius: 12px;
            padding: 2rem;
            margin-bottom: 2rem;
            box-shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.1);
        }}
        .section-title {{
            font-size: 1.875rem;
            font-weight: 700;
            color: var(--sf-dark-blue);
            margin-bottom: 1.5rem;
            padding-bottom: 0.5rem;
            border-bottom: 2px solid var(--sf-blue);
            display: flex;
            align-items: center;
            gap: 0.75rem;
        }}
        .stats-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
            gap: 1.25rem;
            margin: 1.5rem 0;
        }}
        .stat-card {{
            background: white;
            border: 1px solid var(--sf-gray);
            border-radius: 8px;
            padding: 1.5rem;
            text-align: center;
            box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
            transition: all 0.2s;
        }}
        .stat-card:hover {{
            transform: translateY(-2px);
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.15);
        }}
        .stat-card h3 {{
            font-size: 2.5rem;
            font-weight: 700;
            color: var(--sf-blue);
            margin-bottom: 0.5rem;
        }}
        .stat-card p {{
            font-size: 0.875rem;
            color: var(--sf-gray);
            font-weight: 500;
            margin-top: 0.5rem;
        }}
        .stat-card.primary h3 {{ color: var(--sf-blue); }}
        .stat-card.warning h3 {{ color: var(--sf-orange); }}
        .stat-card.danger h3 {{ color: var(--danger-color); }}
        .stat-card.success h3 {{ color: var(--success-color); }}
        .stat-card.info h3 {{ color: var(--sf-cyan); }}
        .summary-box {{
            background: #f8fafc;
            padding: 1.5rem;
            border-radius: 10px;
            margin: 1.5rem 0;
            line-height: 1.8;
            font-size: 0.9375rem;
            color: var(--text-primary);
            box-shadow: 0 1px 3px rgba(0, 0, 0, 0.1);
            border-left: 4px solid var(--primary-color);
        }}
        .summary-box strong {{
            color: var(--primary-color);
            font-weight: 600;
        }}
        .pattern-badge {{
            display: inline-block;
            background: var(--primary-color);
            color: white;
            padding: 0.25rem 0.65rem;
            border-radius: 12px;
            font-size: 0.8rem;
            margin: 0.15rem;
            font-weight: 600;
        }}
        .testing-reason {{
            color: var(--info-color);
            font-weight: 600;
            margin-top: 0.5rem;
            padding: 0.5rem;
            background: #e0f2fe;
            border-radius: 6px;
            font-size: 0.9rem;
        }}
        .production-version-info {{
            color: var(--success-color);
            font-weight: 600;
            margin-top: 0.5rem;
            padding: 0.5rem;
            background: #d1fae5;
            border-radius: 6px;
            font-size: 0.9rem;
        }}
        .dependency-warning {{
            color: #b45309;
            font-weight: 600;
            margin-top: 0.5rem;
            padding: 0.75rem;
            background: #fef3c7;
            border-radius: 6px;
            border-left: 4px solid #f59e0b;
            font-size: 0.9rem;
        }}
        .dependency-info {{
            color: #1e40af;
            font-weight: 500;
            margin-top: 0.5rem;
            padding: 0.75rem;
            background: #dbeafe;
            border-radius: 6px;
            border-left: 4px solid #3b82f6;
            font-size: 0.85rem;
        }}
        .dependency-list {{
            margin-top: 0.5rem;
            padding-left: 1rem;
            font-size: 0.85rem;
            color: var(--text-secondary);
        }}
        .dependency-list li {{
            margin: 0.25rem 0;
        }}
        .caller-info {{
            margin-top: 0.75rem;
            padding: 0.75rem;
            background: #f0f9ff;
            border-radius: 6px;
            border-left: 4px solid #0ea5e9;
        }}
        .caller-toggle {{
            background: linear-gradient(135deg, #0ea5e9 0%, #0284c7 100%);
            color: white;
            border: none;
            padding: 0.625rem 1.25rem;
            border-radius: 6px;
            font-size: 0.9rem;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.2s;
            display: inline-flex;
            align-items: center;
            gap: 0.5rem;
            box-shadow: 0 2px 4px rgba(14, 165, 233, 0.2);
        }}
        .caller-toggle:hover {{
            transform: translateY(-1px);
            box-shadow: 0 4px 8px rgba(14, 165, 233, 0.3);
        }}
        .caller-toggle:active {{
            transform: translateY(0);
        }}
        .caller-toggle .arrow {{
            transition: transform 0.2s;
            font-size: 0.8rem;
        }}
        .caller-toggle.expanded .arrow {{
            transform: rotate(180deg);
        }}
        .caller-list {{
            display: none;
            margin-top: 0.75rem;
            padding: 0;
            list-style: none;
        }}
        .caller-list.show {{
            display: block;
        }}
        .caller-item {{
            padding: 0.75rem;
            margin: 0.5rem 0;
            background: white;
            border-radius: 6px;
            border-left: 3px solid #0ea5e9;
            box-shadow: 0 1px 3px rgba(0, 0, 0, 0.1);
            transition: all 0.2s;
        }}
        .caller-item:hover {{
            box-shadow: 0 2px 6px rgba(0, 0, 0, 0.15);
            transform: translateX(2px);
        }}
        .caller-item.problematic {{
            border-left-color: #ef4444;
            background: #fef2f2;
        }}
        .caller-item-name {{
            font-weight: 600;
            color: var(--text-primary);
            font-size: 0.95rem;
            margin-bottom: 0.25rem;
        }}
        .caller-item-details {{
            font-size: 0.85rem;
            color: var(--text-secondary);
            display: flex;
            gap: 1rem;
            flex-wrap: wrap;
        }}
        .caller-badge {{
            display: inline-block;
            background: #fee2e2;
            color: #991b1b;
            padding: 0.25rem 0.5rem;
            border-radius: 4px;
            font-size: 0.75rem;
            font-weight: 600;
            text-transform: uppercase;
        }}
        .production-badge {{
            display: inline-block;
            background: var(--success-color);
            color: white;
            padding: 0.375rem 0.875rem;
            border-radius: 16px;
            font-size: 0.8rem;
            font-weight: 700;
            margin-left: 0.5rem;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }}
        .deprecated-badge {{
            display: inline-block;
            background: var(--warning-color);
            color: white;
            padding: 0.375rem 0.875rem;
            border-radius: 16px;
            font-size: 0.8rem;
            font-weight: 700;
            margin-left: 0.5rem;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }}
        .version-badge {{
            display: inline-block;
            background: var(--info-color);
            color: white;
            padding: 0.25rem 0.65rem;
            border-radius: 12px;
            font-size: 0.75rem;
            font-weight: 600;
            margin-left: 0.5rem;
        }}
        .no-results {{
            text-align: center;
            padding: 3rem;
            color: var(--text-secondary);
            font-size: 1rem;
            font-style: italic;
        }}
        code {{
            background: #f1f5f9;
            padding: 0.2rem 0.5rem;
            border-radius: 4px;
            font-family: 'Monaco', 'Courier New', monospace;
            font-size: 0.875em;
            color: var(--secondary-color);
            border: 1px solid var(--border-color);
        }}
        @media (max-width: 768px) {{
            .header h1 {{
                font-size: 1.5rem;
            }}
            .section-title {{
                font-size: 1.5rem;
            }}
            .stats-grid {{
                grid-template-columns: 1fr;
            }}
        }}
        .download-section {{
            margin: 1.5rem 0;
            padding: 2rem;
            background: linear-gradient(135deg, var(--primary-color) 0%, var(--secondary-color) 100%);
            border-radius: 12px;
            text-align: center;
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
        }}
        .download-section h3 {{
            color: white;
            margin-bottom: 1.5rem;
            font-size: 1.125rem;
            font-weight: 700;
        }}
        .download-buttons {{
            display: flex;
            gap: 0.75rem;
            justify-content: center;
            flex-wrap: wrap;
        }}
        .download-btn {{
            background: white;
            color: var(--secondary-color);
            border: none;
            padding: 0.75rem 1.5rem;
            border-radius: 8px;
            font-size: 0.875rem;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.2s;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
            display: inline-flex;
            align-items: center;
            gap: 0.5rem;
        }}
        .download-btn:hover {{
            transform: translateY(-2px);
            box-shadow: 0 4px 8px rgba(0,0,0,0.2);
            background: #f8fafc;
        }}
        .download-btn:active {{
            transform: translateY(0);
        }}
        .download-btn svg {{
            width: 16px;
            height: 16px;
        }}
        .toast {{
            position: fixed;
            bottom: 2rem;
            right: 2rem;
            background: var(--sf-navy);
            color: white;
            padding: 1rem 1.5rem;
            border-radius: 8px;
            box-shadow: 0 4px 12px rgba(0, 0, 0, 0.2);
            z-index: 9999;
            opacity: 0;
            transform: translateY(20px);
            transition: all 0.3s;
            font-weight: 600;
        }}
        .toast.show {{
            opacity: 1;
            transform: translateY(0);
        }}
        .toast.success {{
            background: #059669;
        }}
        .toast.error {{
            background: #dc2626;
        }}
        .info-icon {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 20px;
            height: 20px;
            background: rgba(113, 211, 220, 0.15);
            border-radius: 50%;
            font-size: 13px;
            font-weight: 700;
            color: #71D3DC;
            cursor: help;
            position: relative;
            margin-left: 0.5rem;
            vertical-align: middle;
            transition: all 0.2s;
        }}
        .info-icon:hover {{
            background: #71D3DC;
            color: white;
            transform: scale(1.1);
        }}
        .info-icon .tooltip {{
            visibility: hidden;
            opacity: 0;
            position: absolute;
            bottom: 130%;
            left: 50%;
            transform: translateX(-50%);
            background: var(--sf-navy);
            color: white;
            padding: 0.75rem 1rem;
            border-radius: 8px;
            font-size: 0.8rem;
            font-weight: 500;
            width: 280px;
            text-align: left;
            line-height: 1.5;
            z-index: 1000;
            box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3);
            transition: all 0.2s;
        }}
        .info-icon .tooltip::after {{
            content: '';
            position: absolute;
            top: 100%;
            left: 50%;
            transform: translateX(-50%);
            border: 8px solid transparent;
            border-top-color: var(--sf-navy);
        }}
        .info-icon:hover .tooltip {{
            visibility: visible;
            opacity: 1;
        }}

        /* Dynamic tooltip appended to body via JavaScript */
        .info-tooltip-dynamic {{
            position: fixed;
            background: #102E46;
            color: white;
            padding: 10px 14px;
            border-radius: 6px;
            font-size: 0.875rem;
            white-space: normal;
            max-width: 300px;
            z-index: 10000;
            box-shadow: 0 4px 16px rgba(0,0,0,0.3);
            pointer-events: none;
            line-height: 1.5;
            font-weight: 400;
            text-align: left;
        }}

        .info-tooltip-dynamic::after {{
            content: '';
            position: absolute;
            top: 100%;
            left: 50%;
            transform: translateX(-50%);
            border: 6px solid transparent;
            border-top-color: #102E46;
        }}

        .stat-card.clickable {{
            cursor: pointer;
        }}
        .stat-card.clickable:hover {{
            transform: translateY(-4px);
            box-shadow: 0 8px 16px rgba(0, 0, 0, 0.15);
            border-color: var(--primary-color);
            transform: translateY(0);
        }}
        
        /* Dynamic SQL Report Styles */
        .tags-container {{
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
        }}
        /* Modern chips (scoped to Dynamic SQL split-view) */
        /* Pattern display (no chips): readable text + subtle count */
        .dsq-patterns-wrap {{
            display: flex;
            align-items: baseline;
            gap: 10px;
            flex-wrap: wrap;
        }}
        .dsq-patterns-text {{
            color: #11567F;
            font-size: 0.86rem;
            font-weight: 650;
            letter-spacing: 0.1px;
        }}
        .dsq-patterns-more {{
            margin-left: 8px;
            font-size: 0.82rem;
            font-weight: 800;
            color: #65757F;
            border: 1px solid rgba(138, 153, 158, 0.35);
            border-radius: 6px;
            padding: 2px 6px;
        }}
        .dsq-link {{
            border: 0;
            background: transparent;
            color: #29B5E8;
            font-weight: 750;
            cursor: pointer;
            padding: 0;
        }}
        .dsq-link:hover {{
            text-decoration: underline;
        }}

        /* Complexity badges removed (use text instead) */
        .occurrences-list {{ list-style: none; padding: 0; }}
        .occurrence-item {{
            padding: 8px 12px;
            background: #F8FAFC;
            border-radius: 4px;
            margin-bottom: 6px;
            font-size: 0.9rem;
        }}
        .analysis-container {{
            background: #F8FAFC;
            padding: 16px;
            border-radius: 6px;
        }}
        .text-block {{
            font-size: 0.9rem;
            line-height: 1.6;
            white-space: pre-wrap;
            color: #24323D;
        }}

        /* Split-view layout inspired by idea.html (light theme, Snowflake-ish) */
        .dsq-layout {{
            display: grid;
            /* Wider detail panel for readability */
            grid-template-columns: minmax(520px, 1fr) minmax(620px, 720px);
            gap: 14px;
            min-height: 0;
        }}
        .dsq-panel {{
            border: 1px solid #E3E8EE;
            border-radius: 12px;
            background: #FFFFFF;
            overflow: hidden;
            min-height: 0;
            box-shadow: 0 2px 6px rgba(0, 92, 143, 0.08);
        }}
        .dsq-toolbar {{
            padding: 12px;
            border-bottom: 1px solid #E3E8EE;
            display: flex;
            gap: 10px;
            align-items: center;
            flex-wrap: wrap;
            background: linear-gradient(180deg, rgba(0,0,0,0.03), transparent);
        }}
        .dsq-search {{
            flex: 1;
            min-width: 240px;
        }}
        .dsq-count {{
            margin-left: auto;
            white-space: nowrap;
        }}
        .dsq-thead, .dsq-row {{
            display: grid;
            grid-template-columns: 1.6fr 140px 120px 2.2fr;
            gap: 10px;
            align-items: center;
            padding: 10px 12px;
        }}
        .dsq-thead {{
            font-size: 0.85rem;
            color: #8A999E;
            border-bottom: 1px solid #E3E8EE;
            background: #F8FAFC;
            font-weight: 700;
            letter-spacing: 0.2px;
        }}
        .dsq-tbody {{
            overflow: auto;
            max-height: 520px;
        }}
        .dsq-row {{
            width: 100%;
            border: 0;
            background: transparent;
            text-align: left;
            cursor: pointer;
            border-bottom: 1px solid rgba(227, 232, 238, 0.7);
        }}
        .dsq-row:hover {{
            background: rgba(41, 181, 232, 0.06);
        }}
        .dsq-row[aria-selected="true"] {{
            background: rgba(41, 181, 232, 0.10);
            box-shadow: inset 4px 0 0 #29B5E8;
        }}
        .dsq-row:focus {{
            outline: none;
        }}
        .dsq-row:focus-visible {{
            outline: 3px solid rgba(41, 181, 232, 0.35);
            outline-offset: -2px;
        }}
        .dsq-cell {{
            min-width: 0;
        }}
        .dsq-name-strong {{
            font-weight: 700;
            color: #11567F;
            max-width: 100%;
        }}
        .dsq-subtext {{
            font-size: 0.8rem;
            color: #8A999E;
            margin-top: 2px;
            font-variant-numeric: tabular-nums;
        }}
        .dsq-mono {{
            font-family: 'Courier New', monospace;
            font-size: 0.85rem;
            color: #65757F;
            font-variant-numeric: tabular-nums;
        }}
        .dsq-complexity {{
            display: inline-flex;
            align-items: center;
            gap: 8px;
            font-size: 0.85rem;
            font-weight: 800;
            text-transform: uppercase;
            letter-spacing: 0.2px;
            color: #24323D;
        }}
        .dsq-complexity::before {{
            content: '';
            width: 8px;
            height: 8px;
            border-radius: 999px;
            background: rgba(41, 181, 232, 0.55); /* default: blue */
            flex: 0 0 auto;
        }}
        .dsq-complexity[data-level="low"] {{
            color: #11567F;
        }}
        .dsq-complexity[data-level="low"]::before {{
            background: rgba(41, 181, 232, 0.55);
        }}
        .dsq-complexity[data-level="medium"] {{
            color: #11567F;
        }}
        .dsq-complexity[data-level="medium"]::before {{
            background: rgba(41, 181, 232, 0.70);
        }}
        .dsq-complexity[data-level="high"] {{
            color: #8A4B00;
        }}
        .dsq-complexity[data-level="high"]::before {{
            background: rgba(255, 159, 54, 0.80);
        }}
        .dsq-complexity[data-level="critical"] {{
            color: #991B1B;
        }}
        .dsq-complexity[data-level="critical"]::before {{
            background: rgba(239, 68, 68, 0.85);
        }}
        .dsq-truncate {{
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }}
        /* .dsq-chips removed (patterns column removed) */
        .dsq-detail {{
            display: flex;
            flex-direction: column;
            min-height: 0;
        }}
        .dsq-detail-inner {{
            display: flex;
            flex-direction: column;
            min-height: 0;
            height: 100%;
        }}
        .dsq-detail-head {{
            padding: 14px;
            border-bottom: 1px solid #E3E8EE;
            background: linear-gradient(180deg, rgba(0,0,0,0.03), transparent);
        }}
        .dsq-detail-title {{
            display: flex;
            gap: 10px;
            align-items: flex-start;
            justify-content: space-between;
        }}
        .dsq-detail-name {{
            font-size: 1rem;
            font-weight: 800;
            color: #11567F;
            word-break: break-word;
        }}
        .dsq-detail-badge-row {{
            margin-top: 10px;
            display: flex;
            align-items: center;
            justify-content: flex-start;
        }}
        .dsq-detail-path {{
            margin-top: 6px;
            font-family: 'Courier New', monospace;
            font-size: 0.8rem;
            color: #8A999E;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
            max-width: 460px;
        }}
        .dsq-vmono {{
            font-family: 'Courier New', monospace;
            font-variant-numeric: tabular-nums;
            color: #65757F;
        }}
        .dsq-vpath {{
            font-family: 'Courier New', monospace;
            font-size: 0.85rem;
            color: #65757F;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }}
        .dsq-kvs-compact {{
            margin-top: 0;
            gap: 6px 10px;
        }}
        .dsq-codeunit-grid {{
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 14px;
            margin-top: 10px;
            padding: 10px 12px;
            border: 1px solid #E3E8EE;
            border-radius: 12px;
            background: #F8FAFC;
        }}
        .dsq-codeunit-patterns {{
            min-width: 0;
        }}
        .dsq-kvs {{
            display: grid;
            grid-template-columns: 110px 1fr;
            gap: 8px 10px;
            margin-top: 10px;
            font-size: 0.85rem;
            color: #65757F;
        }}

        .dsq-ai-off-prompt {{
            background: #F8FAFC;
            padding: 16px 18px;
            border-radius: 8px;
            border-left: 4px solid #29B5E8;
            margin-bottom: 16px;
        }}
        .dsq-ai-off-lead {{
            margin: 0 0 8px 0;
            color: #102E46;
        }}
        .dsq-ai-off-hint {{
            margin: 8px 0 0 0;
            color: #475569;
        }}
        .dsq-ai-off-code {{
            position: relative;
        }}
        .dsq-ai-off-pre {{
            margin: 0;
            padding: 14px 40px 14px 14px;
            background: #102E46;
            color: #E2E8F0;
            border-radius: 6px;
            white-space: pre-wrap;
            font-size: 0.85rem;
            line-height: 1.5;
        }}
        .dsq-copy-btn {{
            position: absolute;
            top: 8px;
            right: 8px;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 28px;
            height: 28px;
            padding: 0;
            border: 0;
            border-radius: 6px;
            background: rgba(255, 255, 255, 0.12);
            color: #E2E8F0;
            cursor: pointer;
        }}
        .dsq-copy-btn:hover {{
            background: rgba(255, 255, 255, 0.22);
        }}
        .dsq-copy-btn.copied {{
            color: #86EFAC;
        }}
        .dsq-copy-svg {{
            display: block;
        }}
        #dynamic-sql-executive-summary .effort-card[data-tooltip] {{ cursor: help; }}
        .dsq-ewi-row {{ cursor: pointer; }}
        .dsq-ewi-row .expand-icon {{
            display: inline-block; margin-right: 8px; transition: transform 0.15s; color: #102E46;
        }}
        .dsq-ewi-row.open .expand-icon {{ transform: rotate(90deg); }}
        .dsq-ewi-details > td {{ background: #f8fafc; }}
        .dsq-ewi-body {{ padding: 6px 4px 10px; }}
        .dsq-ewi-block {{
            border-left: 4px solid #005C8F; padding: 6px 12px; margin-top: 10px; background: #fff;
        }}
        .dsq-ewi-block h4 {{ margin: 0 0 4px; font-size: 13px; }}
        .dsq-ewi-block p {{ margin: 0; color: #5D6A85; }}
        .dsq-ewi-block.dsq-ewi-why {{ border-left-color: #FF9F36; }}
        .dsq-ewi-block.dsq-ewi-rec {{ border-left-color: #10b981; }}
        .dsq-ewi-doc, .dsq-ewi-doc-fallback {{
            display: inline-block; margin-top: 10px; font-size: 12px; color: #11567F;
        }}

        .dsq-k {{
            color: #8A999E;
            font-weight: 700;
        }}
        .dsq-v {{
            color: #24323D;
            min-width: 0;
        }}
        /* Code-unit-level tabs removed; we use per-occurrence tabs instead */
        .dsq-detail-body {{
            padding: 14px;
            overflow: auto;
            min-height: 0;
            height: 100%;
        }}

        /* Modal for code-unit details (used when split-view would be cramped) */
        .dsq-modal-overlay {{
            position: fixed;
            inset: 0;
            background: rgba(0, 0, 0, 0.35);
            z-index: 2000;
            display: flex;
            align-items: flex-start;
            justify-content: center;
            padding: 24px;
            overflow: auto;
        }}
        .dsq-modal {{
            width: 100%;
            max-width: 1100px;
            background: #FFFFFF;
            border-radius: 14px;
            border: 1px solid rgba(227, 232, 238, 0.95);
            box-shadow: 0 18px 60px rgba(0, 0, 0, 0.25);
            overflow: hidden;
        }}
        .dsq-modal-bar {{
            height: 56px;
            padding: 0 14px;
            display: flex;
            align-items: center;
            justify-content: space-between;
            border-bottom: 1px solid #E3E8EE;
            background: #F8FAFC;
        }}
        .dsq-modal-title {{
            font-weight: 800;
            color: #11567F;
            font-size: 0.95rem;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
            max-width: 80%;
        }}
        .dsq-modal-close {{
            border: 1px solid #E3E8EE;
            background: #FFFFFF;
            color: #11567F;
            font-weight: 800;
            padding: 8px 12px;
            border-radius: 10px;
            cursor: pointer;
        }}
        .dsq-modal-close:hover {{
            background: rgba(41, 181, 232, 0.06);
            border-color: rgba(41, 181, 232, 0.35);
        }}
        .dsq-modal-body {{
            overflow: auto;
            max-height: calc(90vh - 56px);
        }}
        .dsq-modal-body .dsq-detail-head {{
            border-bottom: 1px solid #E3E8EE;
        }}
        .dsq-modal-body .dsq-detail-body {{
            height: auto;
        }}
        @media (max-width: 720px) {{
            .dsq-codeunit-grid {{
                grid-template-columns: 1fr;
            }}
        }}
        .dsq-occ {{
            border: 1px solid #E3E8EE;
            border-radius: 12px;
            background: #F8FAFC;
            overflow: hidden;
            margin-bottom: 10px;
        }}
        .dsq-occ-summary {{
            list-style: none;
            cursor: pointer;
            padding: 12px;
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 10px;
            user-select: none;
        }}
        .dsq-occ-summary::-webkit-details-marker {{ display: none; }}
        .dsq-occ-top {{
            font-size: 0.95rem;
            font-weight: 800;
            color: #24323D;
        }}
        .dsq-occ-meta {{
            margin-top: 4px;
            font-size: 0.8rem;
            color: #65757F;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
            max-width: 440px;
        }}
        .dsq-occ-status {{
            margin-left: 8px;
            padding: 2px 6px;
            border-radius: 10px;
            font-size: 0.7rem;
            font-weight: 700;
            background: rgba(255, 159, 54, 0.15);
            color: #9A5A0D;
        }}
        .dsq-occ-body {{
            border-top: 1px solid #E3E8EE;
            padding: 12px;
            display: flex;
            flex-direction: column;
            gap: 12px;
            background: #FFFFFF;
        }}
        .dsq-occ-tabs {{
            display: flex;
            gap: 14px;
            flex-wrap: wrap;
            border-bottom: 1px solid #E3E8EE;
            padding-bottom: 6px;
        }}
        .dsq-occ-tab {{
            height: 32px;
            padding: 0 4px;
            border: 0;
            border-bottom: 3px solid transparent;
            background: transparent;
            color: #65757F;
            font-size: 0.9rem;
            font-weight: 800;
            cursor: pointer;
        }}
        .dsq-occ-tab[aria-selected="true"] {{
            color: #11567F;
            border-bottom-color: #29B5E8;
        }}
        .dsq-occ-pane {{
            padding-top: 6px;
        }}
        .dsq-sql-stack {{
            display: grid;
            grid-template-columns: 1fr;
            gap: 12px;
        }}
        .dsq-sql-meta {{
            display: flex;
            align-items: center;
            gap: 8px;
            margin-bottom: 6px;
            font-size: 0.78rem;
            color: #65757F;
        }}
        .dsq-sql-label {{
            text-transform: uppercase;
            letter-spacing: 0.04em;
            font-weight: 700;
            color: #8A999E;
        }}
        .dsq-sql-value {{
            padding: 2px 8px;
            border-radius: 10px;
            background: rgba(41, 181, 232, 0.12);
            color: #11567F;
            font-weight: 700;
            font-size: 0.78rem;
        }}
        .dsq-code {{
            margin: 0;
            padding: 12px;
            border-radius: 10px;
            background: #F8FAFC;
            border: 1px solid #E3E8EE;
            color: #24323D;
            font-family: 'Courier New', monospace;
            font-size: 0.85rem;
            line-height: 1.55;
            /* Wrap long lines (no horizontal scrolling), keep vertical scrolling */
            white-space: pre-wrap;
            overflow-wrap: anywhere;
            word-break: break-word;
            overflow-y: auto;
            overflow-x: hidden;
            max-height: 240px;
        }}
        .dsq-hint {{
            font-size: 0.78rem;
            color: #8A999E;
            margin: 2px 0 8px;
            line-height: 1.35;
        }}
        /* Smaller section labels inside occurrence panes (Generated SQL / Original SQL / etc.) */
        .dsq-occ-body .section-title {{
            font-size: 0.78rem;
            font-weight: 800;
            letter-spacing: 0.2px;
            color: #65757F;
            margin-bottom: 6px;
            text-transform: uppercase;
        }}

        /* Stack on typical laptop widths; keep side-by-side mainly for large monitors */
        @media (max-width: 1750px) {{
            .dsq-layout {{ grid-template-columns: 1fr; }}
            .dsq-tbody {{ max-height: 420px; }}
        }}
        .badge {{
            padding: 4px 12px;
            border-radius: 16px;
            font-size: 0.8rem;
            font-weight: 600;
            margin-left: 8px;
        }}
        .badge.critical {{ background: #FF9F36; color: white; }}
        .badge.high {{ background: #D45B90; color: white; }}
        .badge.medium {{ background: #29B5E8; color: white; }}
        .badge.low {{ background: #71D3DC; color: white; }}
        .info-tooltip:hover .tooltip-content {{
            display: block !important;
        }}
        .info-tooltip svg {{
            transition: all 0.2s;
        }}
        .info-tooltip:hover svg {{
            transform: scale(1.1);
        }}
        .metrics-row {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
            gap: 12px;
            margin-bottom: 20px;
        }}
        .metric-item {{
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 8px;
            padding: 10px 14px;
        }}
        .metric-label {{
            font-size: 0.78rem;
            color: #64748B;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }}
        .metric-value {{
            font-size: 1.5rem;
            font-weight: 700;
            color: #11567F;
            margin-top: 2px;
        }}
        .metric-value-warn {{
            color: #FF9F36;
        }}
        .metric-sub {{
            font-size: 0.78rem;
            color: #8A999E;
            margin-top: 2px;
        }}
        .metric-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
            gap: 12px;
            margin: 1rem 0;
        }}
        .metric-card {{
            background: white;
            border-radius: 12px;
            padding: 20px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.05);
            border: 1px solid #E2E8F0;
            transition: all 0.2s;
            cursor: help;
            position: relative;
        }}

        /* Metric-card tooltip is rendered via JS near cursor */
        .metric-card[data-tooltip]::before {{
            content: none;
            opacity: 0;
            pointer-events: none;
        }}

        .metric-card[data-tooltip]::after {{
            content: none;
            opacity: 0;
            pointer-events: none;
        }}
        .metric-card:hover {{
            transform: translateY(-2px);
            box-shadow: 0 4px 8px rgba(0,0,0,0.15);
            border-color: rgb(41, 181, 232);
        }}

        .metric-tooltip-cursor-dynamic {{
            position: fixed;
            background: rgba(255, 255, 255, 0.78);
            color: #102E46;
            border: 1px solid rgba(16, 46, 70, 0.10);
            border-radius: 8px;
            padding: 8px 10px;
            font-size: 0.875rem;
            line-height: 1.4;
            max-width: 300px;
            z-index: 10000;
            box-shadow: 0 8px 24px rgba(16, 46, 70, 0.12);
            backdrop-filter: blur(2px);
            pointer-events: none;
        }}
        .metric-card .metric-label {{
            font-size: 0.85rem;
            font-weight: 600;
            color: #64748B;
            text-transform: uppercase;
            margin-bottom: 0.25rem;
            line-height: 1.2;
        }}
        .metric-card .metric-value {{
            font-size: 2rem;
            font-weight: 800;
            color: #102E46;
            margin-top: 4px;
        }}
        .metric-card .metric-description {{
            font-size: 0.875rem;
            color: #8A999E;
            margin-top: 0.5rem;
        }}
        .export-buttons {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.75rem;
            margin: 1rem 0;
        }}
        .export-btn-compact {{
            background: white;
            border: 1px solid #E2E8F0;
            border-radius: 6px;
            padding: 0.5rem 1rem;
            font-size: 0.875rem;
            font-weight: 500;
            color: #102E46;
            cursor: pointer;
            transition: all 0.15s;
        }}
        .export-btn-compact:hover {{
            border-color: #29B5E8;
            color: #29B5E8;
            background: #F8FAFC;
        }}
        .exclusion-table {{
            width: 100%;
            table-layout: fixed;
            border-collapse: collapse;
            background: white;
            border-radius: 8px;
            overflow: hidden;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}
        .exclusion-table thead {{
            background: #29B5E8;
            color: white;
        }}
        .exclusion-table th {{
            padding: 0.75rem 0.75rem;
            text-align: left;
            font-weight: 600;
            font-size: 0.85rem;
            vertical-align: middle;
        }}
        /* The columns have fixed widths, so each filter sits under its label
           and shrinks to its cell instead of spilling into the next one. */
        .exclusion-table th .th-content {{
            display: flex;
            flex-direction: column;
            align-items: stretch;
            gap: 0.35rem;
        }}
        .exclusion-table th .th-content > span {{
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }}
        .exclusion-table th .column-filter {{
            min-width: 0;
            max-width: 100%;
        }}
        .exclusion-table td {{
            padding: 0.75rem 0.75rem;
            border-bottom: 1px solid #E2E8F0;
            font-size: 0.85rem;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }}
        .exclusion-table td code {{
            display: inline-block;
            max-width: 100%;
            overflow: hidden;
            text-overflow: ellipsis;
            vertical-align: bottom;
        }}
        /* Column widths - total 100% (5 columns) */
        .exclusion-table .col-name {{ width: 40%; }}
        .exclusion-table .col-schema {{ width: 12%; }}
        .exclusion-table .col-type {{ width: 12%; }}
        .exclusion-table .col-reason {{ width: 18%; }}
        .exclusion-table .col-classification {{ width: 18%; }}
        /* Name cell with file path underneath */
        .exclusion-table .name-cell {{
            white-space: normal;
        }}
        .exclusion-table .object-name {{
            display: flex;
            align-items: center;
            gap: 0.25rem;
        }}
        .exclusion-table .object-name code {{
            word-break: break-all;
        }}
        .exclusion-table .object-file {{
            font-size: 0.75rem;
            color: #64748B;
            margin-top: 2px;
            word-break: break-all;
        }}
        .exclusion-table tbody tr:not(.details-row) {{
            background: #FFFFFF;
        }}
        .exclusion-table tbody tr:hover:not(.details-row) {{
            background: #F1F5F9;
        }}
        .exclusion-table tbody tr:last-child td {{
            border-bottom: none;
        }}
        .classification-badge {{
            display: inline-block;
            padding: 0.3rem 0.75rem;
            border-radius: 4px;
            font-size: 0.875rem;
            font-weight: 500;
            white-space: nowrap;
        }}
        .classification-temp {{
            background: #FEF3C7;
            color: #92400E;
        }}
        .classification-deprecated {{
            background: #FEE2E2;
            color: #991B1B;
        }}
        .classification-testing {{
            background: #E0F2FE;
            color: #0369A1;
        }}
        .classification-duplicate {{
            background: #F3E8FF;
            color: #7C3AED;
        }}
        /* Duplicate files list styles */
        .duplicate-files-list {{
            margin-top: 8px;
            display: flex;
            flex-direction: column;
            gap: 6px;
        }}
        .duplicate-file-item {{
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 10px;
            padding: 6px 12px;
            background: #F8FAFC;
            border-radius: 4px;
        }}
        .duplicate-file-item .file-path {{
            font-family: 'SF Mono', Monaco, 'Courier New', monospace;
            font-size: 0.85rem;
            color: #334155;
            word-break: break-all;
        }}
        /* Referenced by list styles */
        .refs-list {{
            margin-top: 8px;
            display: flex;
            flex-direction: column;
            gap: 4px;
        }}
        .refs-item {{
            padding: 4px 12px;
            background: #F8FAFC;
            border-radius: 4px;
        }}
        .refs-item code {{
            font-family: 'SF Mono', Monaco, 'Courier New', monospace;
            font-size: 0.85rem;
            color: #334155;
            word-break: break-all;
        }}
        .refs-item.refs-more {{
            color: #64748B;
            font-style: italic;
            font-size: 0.85rem;
        }}
        .file-recommended-tag {{
            font-size: 0.75rem;
            color: #166534;
            font-weight: 500;
        }}
        .column-filter {{
            padding: 0.35rem 0.6rem;
            border: 1px solid rgba(255,255,255,0.4);
            border-radius: 4px;
            font-size: 0.85rem;
            font-weight: 400;
            background: rgba(255,255,255,0.2);
            color: white;
            cursor: pointer;
            min-width: 100px;
        }}
        .column-filter:focus {{
            outline: none;
            background: rgba(255,255,255,0.3);
        }}
        .column-filter option {{
            color: #102E46;
            background: white;
        }}
        .exclusion-table tr.expandable {{
            cursor: pointer;
        }}
        .exclusion-table tr.expandable:hover td:first-child {{
            color: #29B5E8;
        }}
        .expand-icon {{
            display: inline-block;
            width: 18px;
            height: 18px;
            line-height: 16px;
            text-align: center;
            background: #E2E8F0;
            border-radius: 4px;
            font-size: 0.85rem;
            font-weight: 600;
            color: #64748B;
            margin-left: 0.5rem;
            vertical-align: middle;
        }}
        .exclusion-table tr.expanded .expand-icon {{
            background: #29B5E8;
            color: white;
        }}
        .details-row {{
            background: #F8FAFC !important;
        }}
        .details-row:hover {{
            background: #F8FAFC !important;
        }}
        .details-cell {{
            padding: 1rem 1.25rem 1rem 2.5rem !important;
            border-bottom: 2px solid #E2E8F0 !important;
        }}
        .detail-item {{
            margin-bottom: 0.75rem;
            font-size: 0.95rem;
        }}
        .detail-item:last-child {{
            margin-bottom: 0;
        }}
        .detail-label {{
            font-weight: 600;
            color: #102E46;
        }}
        .detail-sub {{
            display: block;
            margin-top: 0.25rem;
            font-size: 0.875rem;
            color: #64748B;
            padding-left: 1rem;
        }}
        .detail-replacement {{
            background: rgba(16, 185, 129, 0.1);
            padding: 0.75rem;
            border-radius: 6px;
            border-left: 3px solid #10B981;
        }}
        .detail-warning {{
            background: rgba(245, 158, 11, 0.1);
            padding: 0.75rem;
            border-radius: 6px;
            border-left: 3px solid #F59E0B;
        }}
        .detail-info {{
            background: rgba(59, 130, 246, 0.1);
            padding: 0.75rem;
            border-radius: 6px;
            border-left: 3px solid #3B82F6;
        }}
        .dsq-count-note {{
            padding-left: 8px;
            color: #8A999E;
        }}
        .dsq-pending-tag {{
            display: inline-flex;
            align-items: center;
            margin-left: 8px;
            padding: 2px 6px;
            border-radius: 10px;
            background: rgba(255, 159, 54, 0.15);
            color: #9A5A0D;
            font-size: 0.7rem;
            font-weight: 600;
        }}
        .filter-input {{
            padding: 8px 12px;
            border: 1px solid #8A999E;
            border-radius: 6px;
            width: 100%;
            max-width: 300px;
        }}
        .filter-select {{
            padding: 8px 12px;
            border: 1px solid #8A999E;
            border-radius: 6px;
            background: white;
        }}
        .btn-primary {{
            background: #29B5E8;
            color: white;
            padding: 8px 16px;
            border-radius: 6px;
            border: none;
            cursor: pointer;
            transition: background 0.2s;
        }}
        .btn-primary:hover {{ background: #11567F; }}
        .tab-content {{ display: none; }}
        .tab-content.active {{ display: block; }}
        /* Screen keeps one tab visible. Print (and the assessment report PDF) shows every tab.
           html.is-printing is applied in beforeprint, while the screen stylesheet is still
           active, so Chart.js can measure canvases that lived in display:none panes. */
        @media print {{
            .sidebar {{ display: none !important; }}
            .content {{ margin-left: 0 !important; }}
            .content > .tab-content {{ display: block !important; }}
            .content > .tab-content ~ .tab-content {{
                break-before: page;
                page-break-before: always;
            }}
            /* A tab with no data prints its one-line empty state under the previous tab. */
            .content > .tab-content.print-compact {{
                break-before: auto;
                page-break-before: auto;
                margin-top: 32px;
            }}
            .discovery-panel,
            #data-lineage-panel,
            #query-logs-analysis-panel {{
                display: block !important;
            }}
            .wi-card {{
                break-inside: avoid;
                page-break-inside: avoid;
            }}
        }}
        html.is-printing .sidebar {{ display: none !important; }}
        html.is-printing .content {{ margin-left: 0 !important; }}
        html.is-printing .content > .tab-content {{ display: block !important; }}
        html.is-printing .discovery-panel,
        html.is-printing #data-lineage-panel,
        html.is-printing #query-logs-analysis-panel {{
            display: block !important;
        }}
        
        /* Business use cases readiness (scoped to #business-use-cases-report) */
{business_use_cases_css}
        /* The PDF is a summary: long lists print their first rows and a pointer to the
           full list (.print-omit), and say so in a note only print shows (.print-only). */
        .print-only {{ display: none !important; }}
        @media print {{
            .print-omit {{ display: none !important; }}
            .print-only {{ display: block !important; }}
        }}
        html.is-printing .print-omit {{ display: none !important; }}
        html.is-printing .print-only {{ display: block !important; }}
        html.is-printing .print-clip-1-page {{
            max-height: {PRINT_CLIP_INCHES_PER_PAGE}in;
            overflow: hidden;
        }}
        html.is-printing .print-clip-3-page {{
            max-height: {PRINT_CLIP_INCHES_PER_PAGE * EXCLUSION_PRINT_PAGES}in;
            overflow: hidden;
        }}
        @media print {{
            .print-clip-1-page {{
                max-height: {PRINT_CLIP_INCHES_PER_PAGE}in;
                overflow: hidden;
            }}
            .print-clip-3-page {{
                max-height: {PRINT_CLIP_INCHES_PER_PAGE * EXCLUSION_PRINT_PAGES}in;
                overflow: hidden;
            }}
        }}
        .print-note {{
            margin: 8px 0 16px;
            padding: 8px 12px;
            border-left: 4px solid #29B5E8;
            background: #F8FBFC;
            color: #2A3342;
            font-size: 0.85rem;
        }}

        /* SSIS report styles (scoped to #ssis-report) */
{ssis_css}

        /* Informatica report styles (scoped to #informatica-report) */
{informatica_css}

        /* DataStage report styles (scoped to #datastage-report) */
{datastage_css}

        /* EWI heatmap (shared by the SSIS and Informatica reports) */
{EWI_HEATMAP_CSS}

        /* Anti-patterns report styles (scoped to #anti-patterns-report) */
{anti_patterns_css}

        /* Data Lineage report styles (scoped to #data-lineage-report) */
{data_lineage_css}
{workload_insights_styles}
{testing_css}
{data_migration_css}
        .empty-state {{
            text-align: center;
            padding: 60px 20px;
            color: #8A999E;
        }}
        .empty-state h3 {{
            font-size: 1.5rem;
            font-weight: 600;
            color: #11567F;
            margin-bottom: 12px;
        }}
        
        /* Dependencies Report Styles */
        /* NOTE: these styles are intentionally scoped to the Dependencies tab to avoid leaking
           into other tabs and causing header styling/height issues. */
        .tab-content.dependencies-tab .container {{
            max-width: 1600px;
            margin: 0 auto;
            background-color: #FCFFFE;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
            padding: 40px;
        }}
        
        .tab-content.dependencies-tab html {{
            scroll-behavior: smooth;
            scroll-padding-top: 20px;
        }}
        
        .tab-content.dependencies-tab h1 {{
            color: #005C8F;
            font-size: 2.2em;
            margin-bottom: 10px;
            border-bottom: 3px solid #B6D5F3;
            padding-bottom: 15px;
        }}
        
        .tab-content.dependencies-tab h2 {{
            color: #005C8F;
            font-size: 1.6em;
            margin-top: 40px;
            margin-bottom: 20px;
            border-left: 4px solid #B6D5F3;
            padding-left: 15px;
            scroll-margin-top: 20px;
        }}
        
        .tab-content.dependencies-tab h3 {{
            color: #005C8F;
            font-size: 1.2em;
            margin-top: 25px;
            margin-bottom: 15px;
        }}
        
        .tab-content.dependencies-tab .timestamp {{
            color: #666;
            font-size: 0.95em;
            margin-bottom: 30px;
        }}
        
        .tab-content.dependencies-tab .analysis-info {{
            background: linear-gradient(135deg, #EEF6F7 0%, #CFECEF 100%);
            border-left: 4px solid #005C8F;
            padding: 20px;
            margin: 25px 0;
            border-radius: 6px;
        }}
        
        .tab-content.dependencies-tab .analysis-info p {{
            margin: 8px 0;
            font-size: 0.95em;
        }}
        
        .tab-content.dependencies-tab .analysis-info strong {{
            color: #005C8F;
            font-weight: 600;
        }}
        
        .tab-content.dependencies-tab .stat-label {{
            font-size: 0.9em;
            color: #005C8F;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            margin-bottom: 10px;
        }}
        
        .tab-content.dependencies-tab .stat-value {{
            font-size: 2.2em;
            font-weight: 700;
            color: #005C8F;
        }}
        
        .tab-content.dependencies-tab .stat-value.large {{
            font-size: 2.8em;
        }}
        
        .tab-content.dependencies-tab .filters {{
            background-color: #EEF6F7;
            border-radius: 8px;
            padding: 15px;
            margin: 20px 0;
            border: 1px solid #CFECEF;
        }}
        
        .tab-content.dependencies-tab .filter-group {{
            display: flex;
            flex-wrap: wrap;
            gap: 12px;
            align-items: flex-start;
        }}
        
        .tab-content.dependencies-tab .filter-item {{
            display: flex;
            flex-direction: column;
            gap: 5px;
            min-width: 180px;
        }}
        
        .tab-content.dependencies-tab .filter-item-input-wrapper {{
            display: flex;
            flex-direction: column;
            gap: 6px;
        }}
        
        .tab-content.dependencies-tab .filter-item label {{
            font-size: 0.85em;
            font-weight: 600;
            color: #005C8F;
        }}
        
        .tab-content.dependencies-tab .filter-item input,
        .tab-content.dependencies-tab .filter-item select {{
            padding: 8px 12px;
            border: 1px solid #B6D5F3;
            border-radius: 4px;
            font-size: 0.9em;
            background-color: #FCFFFE;
            transition: border-color 0.2s;
        }}
        
        .tab-content.dependencies-tab .filter-item input:focus,
        .tab-content.dependencies-tab .filter-item select:focus {{
            outline: none;
            border-color: #005C8F;
        }}
        
        .tab-content.dependencies-tab table {{
            width: 100%;
            border-collapse: collapse;
            margin: 25px 0;
            background-color: #FCFFFE;
            border-radius: 8px;
            overflow: hidden;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}

        /* All Objects (waves generator) table: cap columns so long names don't stretch layout */
        .tab-content.dependencies-tab #objectsTable {{
            table-layout: fixed;
        }}

        .tab-content.dependencies-tab #objectsTable th,
        .tab-content.dependencies-tab #objectsTable td {{
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        .tab-content.dependencies-tab #objectsTable th.col-checkbox {{ width: 40px; min-width: 40px; max-width: 40px; text-align: center; }}
        .tab-content.dependencies-tab #objectsTable th.col-object-name {{ width: 260px; min-width: 220px; text-align: left; }}
        .tab-content.dependencies-tab #objectsTable th.col-type {{ width: 80px; min-width: 70px; }}
        .tab-content.dependencies-tab #objectsTable th.col-file {{ width: 240px; min-width: 200px; text-align: left; }}
        .tab-content.dependencies-tab #objectsTable th.col-wave {{ width: 60px; min-width: 55px; text-align: center; }}
        .tab-content.dependencies-tab #objectsTable th.col-deps {{ width: 88px; min-width: 70px; text-align: center; }}
        .tab-content.dependencies-tab #objectsTable th.col-dependents {{ width: 88px; min-width: 70px; text-align: center; }}
        .tab-content.dependencies-tab #objectsTable th.col-status {{ width: 96px; min-width: 80px; }}
        .tab-content.dependencies-tab #objectsTable th.col-missing {{ width: 96px; min-width: 80px; text-align: center; }}

        .tab-content.dependencies-tab #objectsTable td:nth-child(1) {{ width: 40px; min-width: 40px; max-width: 40px; text-align: center; }}
        .tab-content.dependencies-tab #objectsTable td:nth-child(2) {{ width: 260px; min-width: 220px; text-align: left; }}
        .tab-content.dependencies-tab #objectsTable td:nth-child(3) {{ width: 80px; min-width: 70px; text-align: left; }}
        .tab-content.dependencies-tab #objectsTable td:nth-child(4) {{ width: 240px; min-width: 200px; text-align: left; }}
        .tab-content.dependencies-tab #objectsTable td:nth-child(5) {{ width: 60px; min-width: 55px; text-align: center; }}
        .tab-content.dependencies-tab #objectsTable td:nth-child(6) {{ width: 88px; min-width: 70px; text-align: center; }}
        .tab-content.dependencies-tab #objectsTable td:nth-child(7) {{ width: 88px; min-width: 70px; text-align: center; }}
        .tab-content.dependencies-tab #objectsTable td:nth-child(8) {{ width: 96px; min-width: 80px; text-align: left; }}
        .tab-content.dependencies-tab #objectsTable td:nth-child(9) {{ width: 96px; min-width: 80px; text-align: center; }}

        /* Column resizer for dependencies table */
        .tab-content.dependencies-tab .column-resizer {{
            position: absolute;
            top: 0;
            right: 0;
            width: 8px;
            height: 100%;
            cursor: col-resize;
            user-select: none;
            z-index: 100;
        }}

        .tab-content.dependencies-tab .column-resizer:hover {{
            background-color: rgba(41, 181, 232, 0.3);
            border-right: 2px solid #29B5E8;
        }}

        .tab-content.dependencies-tab #objectsTable thead th {{
            position: sticky;
            top: 0;
            z-index: 110;
        }}

        .tab-content.dependencies-tab thead {{
            background-color: rgb(16, 46, 70);
            color: #FFFFFF;
            position: sticky;
            top: 0;
            z-index: 100;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}

        /* Table container with scrolling */
        .tab-content.dependencies-tab .table-container {{
            max-height: none;
            overflow: visible;
        }}

        .tab-content.dependencies-tab #objectsTable thead,
        .tab-content.dependencies-tab #objectsTable tbody tr {{
            display: table;
            width: 100%;
            table-layout: fixed;
        }}

        .tab-content.dependencies-tab #objectsTable tbody {{
            display: block;
            max-height: 560px;
            overflow-y: auto;
            overflow-x: hidden;
        }}

        .tab-content.dependencies-tab th {{
            padding: 6px 8px;
            text-align: left;
            font-weight: 600;
            font-size: 0.6875em;
            cursor: pointer;
            user-select: none;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            border-bottom: 1px solid #E5E7EB;
            position: sticky;
            top: 0;
            z-index: 100;
            background-color: rgb(16, 46, 70);
            color: #FFFFFF;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}

        .tab-content.dependencies-tab th:hover {{
            background-color: rgb(14, 40, 61);
        }}

        .tab-content.dependencies-tab td {{
            padding: 6px 8px;
            border-bottom: 1px solid #F3F4F6;
            font-size: 0.75em;
        }}

        .tab-content.dependencies-tab #objectsTable th.col-checkbox,
        .tab-content.dependencies-tab #objectsTable td:nth-child(1) {{
            padding-left: 0 !important;
            padding-right: 0 !important;
        }}

        .tab-content.dependencies-tab #objectsTable #selectAllCheckbox,
        .tab-content.dependencies-tab #objectsTable .row-checkbox {{
            display: block;
            margin: 0 auto;
        }}

        .tab-content.dependencies-tab tbody tr:hover {{
            background-color: #F9FAFB;
        }}
        
        tbody tr:last-child td {{
            border-bottom: none;
        }}
        
        .object-row {{
            cursor: pointer;
            transition: background-color 0.2s;
        }}
        
        .object-row:hover {{
            background-color: #F9FAFB !important;
        }}
        
        .picked-scc-row {{
            background-color: #FFFACD !important;
            border-left: 4px solid #FFD700 !important;
        }}
        
        .picked-scc-row:hover {{
            background-color: #FFF4B0 !important;
        }}
        
        .expandable-row {{
            display: none;
            background-color: #F8FBFC;
        }}
        
        .expandable-row.show {{
            display: table-row;
        }}
        
        .expandable-content {{
            padding: 15px 20px;
            max-height: 300px;
            overflow-y: auto;
            border-left: 4px solid #005C8F;
            background-color: #FCFFFE;
            border-radius: 4px;
        }}
        
        .expandable-content h4 {{
            color: #005C8F;
            margin-bottom: 10px;
            font-size: 0.95em;
        }}
        
        .missing-dep-item {{
            padding: 8px 12px;
            margin: 5px 0;
            background-color: #FFF3CD;
            border-left: 3px solid #856404;
            border-radius: 3px;
            font-size: 0.85em;
        }}
        
        .missing-dep-item strong {{
            color: #856404;
        }}
        
        .no-info-text {{
            color: #666;
            font-style: italic;
            padding: 10px;
        }}
        
        .badge-success {{
            background-color: #D4EDDA;
            color: #155724;
        }}
        
        .badge-warning {{
            background-color: #FFF3CD;
            color: #856404;
        }}
        
        .badge-danger {{
            background-color: #F8D7DA;
            color: #721C24;
        }}
        
        .badge-info {{
            background-color: #D1ECF1;
            color: #0C5460;
        }}
        
        .modal-overlay {{
            display: none;
            position: fixed;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            background-color: rgba(0, 92, 143, 0.4);
            z-index: 1000;
            justify-content: center;
            align-items: center;
            backdrop-filter: blur(3px);
        }}
        
        .modal-overlay.show {{
            display: flex;
            animation: fadeIn 0.3s ease-out;
        }}
        
        .modal-content {{
            background-color: #FCFFFE;
            border-radius: 12px;
            width: 95%;
            max-width: 1400px;
            max-height: 90vh;
            display: flex;
            flex-direction: column;
            box-shadow: 0 10px 40px rgba(0, 92, 143, 0.3);
            animation: slideUp 0.3s ease-out;
            border: 3px solid #005C8F;
        }}
        
        .modal-header {{
            padding: 20px 25px;
            background: linear-gradient(135deg, #005C8F 0%, #0074A8 100%);
            border-radius: 9px 9px 0 0;
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 3px solid #CFECEF;
        }}
        
        .modal-title {{
            display: flex;
            align-items: center;
            gap: 15px;
        }}
        
        .modal-wave-label {{
            font-weight: 700;
            color: #FCFFFE;
            font-size: 1.3em;
            text-shadow: 0 1px 2px rgba(0, 0, 0, 0.2);
        }}
        
        .modal-wave-badge {{
            background-color: #FDF9DC;
            color: #005C8F;
            padding: 6px 16px;
            border-radius: 18px;
            font-size: 0.9em;
            font-weight: 700;
            box-shadow: 0 2px 4px rgba(0, 0, 0, 0.2);
        }}
        
        .modal-nav-btn {{
            background-color: transparent;
            border: 1px solid #FCFFFE;
            color: #FCFFFE;
            font-size: 0.9em;
            cursor: pointer;
            padding: 4px 10px;
            border-radius: 4px;
            font-weight: 600;
            transition: all 0.2s;
        }}
        
        .modal-nav-btn:hover:not(:disabled) {{
            background-color: #FCFFFE;
            color: #005C8F;
        }}
        
        .modal-nav-btn:disabled {{
            opacity: 0.3;
            cursor: not-allowed;
        }}
        
        .modal-close {{
            background-color: transparent;
            border: 1px solid #FCFFFE;
            color: #FCFFFE;
            font-size: 1.1em;
            cursor: pointer;
            padding: 4px 12px;
            border-radius: 4px;
            font-weight: 600;
            transition: all 0.2s;
        }}
        
        .modal-close:hover {{
            background-color: #FCFFFE;
            color: #005C8F;
        }}
        
        .modal-body {{
            padding: 25px;
            overflow-y: auto;
            overflow-x: auto;
            flex: 1;
        }}
        
        .modal-body table {{
            width: 100%;
            min-width: 800px;
            table-layout: fixed;
        }}
        
        .modal-body table th,
        .modal-body table td {{
            overflow: hidden;
            text-overflow: ellipsis;
        }}
        
        .modal-body table th:nth-child(1),
        .modal-body table td:nth-child(1) {{
            width: 8%;
        }}
        
        .modal-body table th:nth-child(2),
        .modal-body table td:nth-child(2) {{
            width: 10%;
        }}
        
        .modal-body table th:nth-child(3),
        .modal-body table td:nth-child(3) {{
            width: 22%;
        }}
        
        .modal-body table th:nth-child(4),
        .modal-body table td:nth-child(4) {{
            width: 20%;
        }}
        
        .modal-body table th:nth-child(5),
        .modal-body table td:nth-child(5) {{
            width: 8%;
        }}
        
        .modal-body table th:nth-child(6),
        .modal-body table td:nth-child(6) {{
            width: 14%;
        }}
        
        .modal-body table th:nth-child(7),
        .modal-body table td:nth-child(7) {{
            width: 13%;
        }}
        
        @keyframes fadeIn {{
            from {{
                opacity: 0;
            }}
            to {{
                opacity: 1;
            }}
        }}
        
        @keyframes slideUp {{
            from {{
                transform: translateY(50px);
                opacity: 0;
            }}
            to {{
                transform: translateY(0);
                opacity: 1;
            }}
        }}
        
        .wave-dropdown {{
            background-color: #FCFFFE;
            border: 2px solid #B6D5F3;
            border-radius: 8px;
            margin-bottom: 16px;
            overflow: hidden;
            transition: all 0.3s;
            box-shadow: 0 2px 6px rgba(0, 92, 143, 0.1);
        }}
        
        .wave-dropdown:hover {{
            box-shadow: 0 4px 12px rgba(0, 92, 143, 0.15);
            border-color: #005C8F;
        }}
        
        .wave-header {{
            padding: 16px 20px;
            cursor: pointer;
            display: flex;
            justify-content: space-between;
            align-items: center;
            background: linear-gradient(135deg, #005C8F 0%, #0074A8 100%);
            transition: all 0.2s;
            position: relative;
        }}
        
        .wave-header:hover {{
            background: linear-gradient(135deg, #004570 0%, #005C8F 100%);
        }}
        
        .wave-header-title {{
            display: flex;
            align-items: center;
            gap: 15px;
        }}
        
        .wave-label {{
            font-weight: 700;
            color: #FCFFFE;
            font-size: 1.1em;
            text-shadow: 0 1px 2px rgba(0, 0, 0, 0.2);
        }}
        
        .wave-badge {{
            background-color: #FDF9DC;
            color: #005C8F;
            padding: 5px 14px;
            border-radius: 16px;
            font-size: 0.85em;
            font-weight: 700;
            box-shadow: 0 1px 3px rgba(0, 0, 0, 0.15);
        }}
        
        @keyframes slideDown {{
            from {{
                opacity: 0;
                max-height: 0;
            }}
            to {{
                opacity: 1;
                max-height: 5000px;
            }}
        }}
        
        .object-table {{
            width: 100%;
            margin-top: 15px;
        }}
        
        .object-table th {{
            background-color: #F9FAFB;
            color: #374151;
            font-size: 0.6875em;
        }}
        
        .scrollable-table-container {{
            max-height: 350px;
            overflow-y: auto;
            overflow-x: hidden;
            border: 1px solid #B6D5F3;
            border-top: none;
            border-radius: 0 0 6px 6px;
            margin: 0 0 20px 0;
            position: relative;
        }}
        
        
        .filter-buttons {{
            display: flex;
            gap: 8px;
            margin-top: 10px;
        }}
        
        .filter-btn {{
            padding: 8px 16px;
            border: 1px solid #B6D5F3;
            background-color: #005C8F;
            color: #FCFFFE;
            border-radius: 4px;
            cursor: pointer;
            font-weight: 600;
            font-size: 0.85em;
            transition: all 0.2s;
        }}
        
        .filter-btn:hover {{
            background-color: #003D5C;
        }}
        
        .filter-btn.secondary {{
            background-color: #FCFFFE;
            color: #005C8F;
        }}
        
        .filter-btn.secondary:hover {{
            background-color: #EEF6F7;
        }}
        
        .copy-icon {{
            cursor: pointer;
            display: inline-block;
            margin-left: 6px;
            padding: 2px 6px;
            background: #EEF6F7;
            border-radius: 3px;
            font-size: 0.85em;
            color: #005C8F;
            transition: all 0.2s;
            vertical-align: middle;
        }}
        
        .copy-icon:hover {{
            background: #B6D5F3;
            transform: scale(1.1);
        }}
        
        .copy-icon:active {{
            transform: scale(0.95);
        }}
        
        .copy-success {{
            display: inline-block;
            margin-left: 6px;
            padding: 2px 6px;
            background: #D4EDDA;
            color: #155724;
            border-radius: 3px;
            font-size: 0.75em;
            animation: fadeOut 2s forwards;
        }}
        
        @keyframes fadeOut {{
            0% {{ opacity: 1; }}
            70% {{ opacity: 1; }}
            100% {{ opacity: 0; }}
        }}
        
        .cycle-item {{
            background-color: #FFF3CD;
            border-left: 3px solid #FFC107;
            padding: 15px;
            margin: 10px 0;
            border-radius: 4px;
        }}
        
        .cycle-item h4 {{
            color: #856404;
            margin-bottom: 8px;
        }}
        
        .cycle-nodes {{
            font-size: 0.9em;
            color: #666;
            margin-top: 8px;
            max-height: 200px;
            overflow-y: auto;
            padding: 10px;
            background-color: #f8f9fa;
            border-radius: 4px;
        }}
        
        .cycle-nodes ul {{
            list-style-type: none;
            padding-left: 0;
            margin: 0;
        }}
        
        .cycle-nodes li {{
            padding: 4px 0;
            border-bottom: 1px solid #e0e0e0;
        }}
        
        .cycle-nodes li:last-child {{
            border-bottom: none;
        }}
        
        .info-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
            gap: 15px;
            margin: 20px 0;
        }}
        
        .info-item {{
            background-color: #EEF6F7;
            padding: 15px;
            border-radius: 6px;
            border-left: 3px solid #B6D5F3;
        }}
        
        .info-item strong {{
            color: #005C8F;
            display: block;
            margin-bottom: 5px;
        }}
        
        .blocked-objects-section {{
            background: #FFF8E1;
            border: 2px solid #FFAB00;
            border-radius: 8px;
            padding: 20px;
            margin: 30px 0;
            max-height: 400px;
        }}
        
        .blocked-section-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 15px;
            position: sticky;
            top: 0;
            background: #FFF8E1;
            z-index: 10;
            padding-bottom: 10px;
        }}
        
        .blocked-section-title {{
            color: #005C8F;
            font-size: 1.6em;
            margin: 0;
            border-left: 4px solid #B6D5F3;
            padding-left: 15px;
        }}
        
        .blocked-objects-list-container {{
            max-height: 300px;
            overflow-y: auto;
            padding-right: 10px;
        }}
        
        .blocked-objects-list-container::-webkit-scrollbar {{
            width: 8px;
        }}
        
        .blocked-objects-list-container::-webkit-scrollbar-track {{
            background: #f1f1f1;
            border-radius: 4px;
        }}
        
        .blocked-objects-list-container::-webkit-scrollbar-thumb {{
            background: #FFAB00;
            border-radius: 4px;
        }}
        
        .blocked-objects-list-container::-webkit-scrollbar-thumb:hover {{
            background: #FF9800;
        }}
        
        .blocked-filter-toggle {{
            display: flex;
            align-items: center;
            gap: 10px;
            background: white;
            padding: 10px 15px;
            border-radius: 6px;
            border: 1px solid #ddd;
        }}
        
        .blocked-filter-toggle label {{
            font-size: 0.9em;
            color: #333;
            cursor: pointer;
            margin: 0;
        }}
        
        .blocked-filter-toggle input[type="checkbox"] {{
            cursor: pointer;
            width: 18px;
            height: 18px;
        }}
        
        .blocked-object-card {{
            background: white;
            border: 1px solid #FFAB00;
            border-radius: 6px;
            margin-bottom: 10px;
            overflow: hidden;
        }}
        
        .blocked-object-header {{
            background: linear-gradient(135deg, #FFAB00 0%, #FFD54F 100%);
            color: #333;
            padding: 12px 15px;
            cursor: pointer;
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-weight: 600;
        }}
        
        .blocked-object-header:hover {{
            background: linear-gradient(135deg, #FF9800 0%, #FFAB00 100%);
        }}
        
        .blocked-dependents-list {{
            padding: 15px;
            display: none;
        }}
        
        .blocked-dependents-list.active {{
            display: block;
        }}
        
        .blocked-dependent-item {{
            background: #F5F5F5;
            border-left: 3px solid #005C8F;
            padding: 10px 12px;
            margin-bottom: 8px;
            border-radius: 4px;
        }}
        
        .blocked-dependent-name {{
            font-weight: 600;
            color: #005C8F;
            margin-bottom: 4px;
        }}
        
        .blocked-dependent-wave {{
            display: inline-block;
            background: #005C8F;
            color: white;
            padding: 2px 8px;
            border-radius: 12px;
            font-size: 0.85em;
            margin-right: 8px;
        }}
        
        .blocked-no-objects {{
            background: #E8F5E9;
            border: 2px solid #4CAF50;
            border-radius: 6px;
            padding: 20px;
            text-align: center;
            color: #2E7D32;
            font-size: 1.1em;
        }}

        /* All Objects tooltips are rendered by JS near cursor */
        .tab-content.dependencies-tab .object-table [data-tooltip] {{
            position: relative;
            cursor: default;
        }}

        .tab-content.dependencies-tab .object-table [data-tooltip]:hover::after,
        .tab-content.dependencies-tab .object-table [data-tooltip]:hover::before {{
            content: none;
        }}

        .tab-content.dependencies-tab .sort-arrow {{
            margin-left: 2px;
            padding-left: 2px;
        }}

        .discovery-title {{
            margin: 0 0 12px;
            color: #102E46;
            font-size: 1.875rem;
            font-weight: 800;
        }}

        .discovery-tabs {{
            display: flex;
            gap: 24px;
            border-bottom: 1px solid #D5DAE4;
            margin-bottom: 24px;
        }}

        .discovery-tabs button {{
            border: 0;
            border-bottom: 3px solid transparent;
            background: transparent;
            color: #5D6A85;
            cursor: pointer;
            font: inherit;
            font-weight: 600;
            padding: 10px 2px;
        }}

        .discovery-tabs button.active {{
            border-bottom-color: #1A56DB;
            color: #102E46;
        }}

        .lineage-segment {{
            display: inline-flex;
            align-items: stretch;
            gap: 2px;
            background: #F1F2F4;
            border-radius: 6px;
            padding: 2px;
            margin: 0 0 24px;
        }}

        .lineage-segment button {{
            border: 1px solid transparent;
            background: transparent;
            color: #3E4651;
            cursor: pointer;
            font: inherit;
            font-size: 0.875rem;
            font-weight: 500;
            line-height: 1.25;
            padding: 4px 12px;
            border-radius: 4px;
        }}

        .lineage-segment button:hover:not(.active) {{
            color: #1E252F;
        }}

        .lineage-segment button.active {{
            background: #FFFFFF;
            color: #1A56DB;
            border-color: #D6DAE1;
            box-shadow: 0 1px 2px rgba(16, 24, 40, 0.06);
        }}

        .lineage-segment button:focus-visible {{
            outline: 2px solid #1A56DB;
            outline-offset: 2px;
        }}

        .object-lineage-notice {{
            max-width: 720px;
            margin: 0 auto;
            color: #5D6A85;
        }}

        .object-lineage-notice .prompt-head {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
            margin-top: 20px;
            text-align: left;
        }}

        .object-lineage-notice .prompt-copy {{
            flex: none;
            font: inherit;
            font-size: 0.82rem;
            font-weight: 600;
            color: #102E46;
            background: #FFFFFF;
            border: 1px solid #D5DAE4;
            border-radius: 6px;
            padding: 6px 14px;
            cursor: pointer;
        }}

        .object-lineage-notice .prompt-copy:hover {{
            background: #F1F5F9;
        }}

        .object-lineage-notice .prompt-copy:focus-visible {{
            outline: 2px solid #29B5E8;
            outline-offset: 2px;
        }}

        .object-lineage-notice .prompt-copy.copied {{
            color: #0B6E4F;
            border-color: #9FD5BE;
            background: #F0FAF5;
        }}

        .object-lineage-notice pre {{
            white-space: pre-wrap;
            overflow-wrap: anywhere;
            text-align: left;
            background: #F8FAFC;
            border: 1px solid #D5DAE4;
            border-radius: 4px;
            padding: 16px;
            margin-top: 12px;
            color: #102E46;
        }}
        {conversion_issues_css()}
    </style>
</head>
<body>
    <div id="app">
        <div class="sidebar">
            <div style="padding: 24px 24px 16px 24px;">
                <div style="margin-bottom: 8px;">
                    {snowflake_logo_svg}
                </div>
                <div style="border-bottom: 1px solid #D5DAE4; padding-bottom: 0.75rem; margin-bottom: 0.75rem;">
                </div>
                <p style="font-size: 1rem; color: #5D6A85; margin: 0; font-weight: 500;">Assessment</p>
                {assessment_name_html}
            </div>
            <nav style="padding: 16px 0;">
                <a href="{home_href}" class="nav-section" data-tab="journey" :class="{{active: activeTab === 'journey'}}">
                    <span>Migration Journey</span>
                </a>
                {discovery_nav_html}
                <a href="{_section_href('business-use-cases', home_href)}" class="nav-section" data-tab="business-use-cases">
                    <span>Wave Planning</span> <span class="nav-preview-badge">Preview</span>
                </a>
                <div class="nav-group" v-show="planningTabs.includes(activeTab)">
                    <a href="{_section_href('business-use-cases', home_href)}" class="nav-link" data-tab="business-use-cases" :class="{{active: activeTab === 'business-use-cases'}}">
                        Business use cases
                    </a>
                </div>
                <a href="{_section_href('overview', home_href)}" class="nav-section">
                    <span>Code/ETL Conversion</span>
                </a>
                <div class="nav-group" v-show="codeEtlTabs.includes(activeTab)">
                    <a href="{_section_href('overview', home_href)}" class="nav-link" data-tab="overview" :class="{{active: activeTab === 'overview'}}">
                        Overview
                    </a>
                    <div v-if="activeTab === 'overview'" class="nav-sublist">
                        <a href="overview.html#workload-inventory" class="nav-sublink">Workload Inventory</a>
                        {effort_nav_overview_sublink}
                        <a href="overview.html#how-to-use" class="nav-sublink">How to Use This Report</a>
                        <a href="overview.html#missing-objects" class="nav-sublink">Missing Objects Analysis</a>
                    </div>
                    {effort_nav_link}
                    {effort_nav_sublist}
                    {render_conversion_issues_nav()}
                    <a href="{_section_href('waves', home_href)}" class="nav-link" data-tab="waves" :class="{{active: activeTab === 'waves'}}">
                        Dependencies Report
                    </a>
                    {waves_nav_sublist}
                    {exclusion_nav_link}
                    <a href="{_section_href('dynamic-sql', home_href)}" class="nav-link" data-tab="dynamic-sql" :class="{{active: activeTab === 'dynamic-sql'}}">
                        Dynamic SQL Report
                    </a>
                    <a href="{_section_href('etl', home_href)}" class="nav-link" data-tab="etl" :class="{{active: activeTab === 'etl'}}">
                        ETL Report
                    </a>
                    {etl_nav_sublist}
                </div>
                <a href="{_section_href('data-migration', home_href)}" class="nav-section" data-tab="data-migration" :class="{{active: activeTab === 'data-migration'}}">
                    <span>Data Migration &amp; Validation</span>
                </a>
                <a href="{_section_href('testing', home_href)}" class="nav-section" data-tab="testing" :class="{{active: activeTab === 'testing'}}">
                    <span>Testing</span>
                </a>
                {virtualization_nav_html}
            </nav>
        </div>

        <div class="content">
            {journey_overview_html}
            {discovery_html}
            {business_use_cases_html}
            {overview_html}
            {conversion_issues_html}
            {effort_tab_html}
            {exclusion_html}
            {dynamic_sql_html}
            {waves_html}
            {etl_tab_content}
            {data_migration_html}
            {testing_html}
            {virtualization_html}
        </div>
    </div>

    <!-- Effort Estimates interactivity: the shared override module, the baseline
         payload, and the Vue mixin the root app pulls in. Must load before the
         app block below, which reads window.__EFFORT_MIXIN__ at createApp time. -->
    <script>
        {effort_overrides_js}
    </script>

    <script>
        /**
         * @typedef {{Object}} DynamicSqlOccurrence
         * @property {{number}} id - Unique occurrence ID
         * @property {{string}} name - Procedure/function name
         * @property {{string}} filename - Source file path
         * @property {{number}} line - Line number in source file
         * @property {{string}} procedure_name - Full procedure name
         * @property {{string}} code_unit_id - Unique code unit identifier
         * @property {{number}} code_unit_start_line - Starting line of code unit
         * @property {{number}} lines_of_code - Total lines in code unit
         * @property {{string}} status - Review status (e.g., REVIEWED, PENDING)
         * @property {{string[]}} category - Pattern categories
         * @property {{string}} complexity - Complexity level (critical/high/medium/low)
         * @property {{string}} notes - Analysis notes
         * @property {{string}} generated_sql - Generated SQL (if any)
         * @property {{string}} sql_classification - SQL type classification
         */

        /**
         * @typedef {{Object}} CodeUnitCard
         * @property {{string}} code_unit_id - Unique identifier
         * @property {{string}} name - Code unit name
         * @property {{string}} filename - Source file
         * @property {{number}} code_unit_start_line - Start line
         * @property {{number}} lines_of_code - LOC count
         * @property {{string}} maxComplexity - Highest complexity (critical/high/medium/low)
         * @property {{number}} occurrenceCount - Number of unresolved occurrences
         * @property {{number}} pendingCount - Pending occurrences (still used to hide occurrence cards until a review exists)

         * @property {{string[]}} categories - Pattern categories
         * @property {{DynamicSqlOccurrence[]}} occurrences - Analyzed occurrences
         */

        /**
         * Validates and normalizes a Dynamic SQL occurrence object
         * @param {{any}} occ - Raw occurrence data
         * @returns {{DynamicSqlOccurrence}} Validated occurrence
         */
        function validateOccurrence(occ) {{
            if (!occ || typeof occ !== 'object') {{
                console.error('Invalid occurrence data:', occ);
                return createDefaultOccurrence();
            }}
            
            return {{
                id: Number(occ.id) || 0,
                name: String(occ.name || occ.procedure_name || 'Unknown'),
                filename: String(occ.filename || 'Unknown'),
                line: Number(occ.line) || 0,
                procedure_name: String(occ.procedure_name || occ.name || 'Unknown'),
                procedure_source: String(occ.procedure_source || ''),
                code_unit_id: String(occ.code_unit_id || 'unknown'),
                code_unit_start_line: Number(occ.code_unit_start_line) || 0,
                lines_of_code: Number(occ.lines_of_code) || 0,
                status: String(occ.status || 'PENDING'),
                issue_code: String(occ.issue_code || ''),
                category: Array.isArray(occ.category) ? occ.category : [],
                complexity: String(occ.complexity || 'low'),
                notes: String(occ.notes || ''),
                generated_sql: String(occ.generated_sql || ''),
                sql_classification: String(occ.sql_classification || '')
            }};
        }}

        /**
         * Creates a default occurrence object for error cases
         * @returns {{DynamicSqlOccurrence}}
         */
        function createDefaultOccurrence() {{
            return {{
                id: 0,
                name: 'Unknown',
                filename: 'Unknown',
                line: 0,
                procedure_name: 'Unknown',
                procedure_source: '',
                code_unit_id: 'unknown',
                code_unit_start_line: 0,
                lines_of_code: 0,
                status: 'UNKNOWN',
                issue_code: '',
                category: [],
                complexity: 'low',
                notes: 'No data available',
                generated_sql: '',
                sql_classification: ''
            }};
        }}

        /**
         * Determines whether a status should be treated as pending.
         * @param {{any}} status
         * @returns {{boolean}}
         */
        function isPendingStatus(status) {{
            const normalized = String(status || '').trim().toUpperCase();
            return normalized === '' || normalized === 'PENDING';
        }}

        const dsqlEwiDetails = {json.dumps(DSQL_EWI_DETAILS)};
        const dsqlEwiFallbackWhy = {json.dumps(DSQL_EWI_FALLBACK_WHY)};
        const dsqlEwiFallbackRec = {json.dumps(DSQL_EWI_FALLBACK_REC)};
        function dsqlEwiDocUrl(code) {{
            const match = String(code || '').toUpperCase().match(/^SSC-EWI-([A-Z]*)(\\d+)$/);
            if (!match) return '';
            const pages = {{ '': 'generalEWI', SSIS: 'ssisEWI', TS: 'sqlServerEWI' }};
            const page = pages[match[1]];
            if (!page) return '';
            return 'https://docs.snowflake.com/en/migrations/aim-for-datawarehouses/code-conversion/issues-and-troubleshooting/conversion-issues/'
                + page + '#' + String(code).toLowerCase();
        }}
        function enrichDsqlEwi(code, entry) {{
            const src = entry && typeof entry === 'object' ? entry : {{}};
            const known = dsqlEwiDetails[code] || {{}};
            return {{
                whatItIs: src.what_it_is || known.what_it_is || src.description || src.title || code,
                whyFlagged: src.why_flagged || known.why_flagged || dsqlEwiFallbackWhy,
                snowflakeRecommendation: src.snowflake_recommendation || known.snowflake_recommendation || dsqlEwiFallbackRec,
                docUrl: src.doc_url || dsqlEwiDocUrl(code) || ''
            }};
        }}

        // Load and validate data
        const exportData = {export_data_json};
        const isAdaptive = {str(is_adaptive).lower()};
        const rawDynamicSqlData = {json_data_dynamic};
        const dynamicSqlMeta = {dynamic_sql_meta_json};
        const hasExclusion = {str(has_exclusion).lower()};
        const hasDynamicSql = {str(has_dynamic_sql).lower()};
        const hasWaves = {str(has_waves).lower()};
        // Validate and normalize dynamic SQL data
        const dynamicSqlData = Array.isArray(rawDynamicSqlData) 
            ? rawDynamicSqlData.map(validateOccurrence)
            : [];

        if (dynamicSqlData.length === 0 && hasDynamicSql) {{
            console.warn('Dynamic SQL data is empty or invalid');
        }}

        const {{ createApp }} = Vue;

        createApp({{
            mixins: window.__EFFORT_MIXIN__ ? [window.__EFFORT_MIXIN__] : [],
            data() {{
                return {{
                    activeTab: '{initial_active_tab}',
                    discoveryTab: '{initial_discovery_tab}',
                    lineageView: '{initial_lineage_view}',
                    queryLogsView: 'analysis',
                    objectLineagePromptCopied: false,
                    dsqlCopied: '',
                    dsqlOpenEwi: null,
                    sourceDialect: {source_dialect_json},
                    // Must list every nav-link inside the group: the group is
                    // v-show'd on membership, so an omitted tab hides its own sub-nav.
                    planningTabs: ['business-use-cases'],
                    codeEtlTabs: ['overview', 'conversion-issues', 'effort-estimates', 'waves', 'exclusion', 'dynamic-sql', 'etl'],
                    jsonData: dynamicSqlData,
                    searchQuery: '',
                    complexityFilter: 'all',
                    sqlClassificationFilter: 'all',
                    selectedCodeUnitId: null,
                    showAllPatterns: false,
                    occurrenceTabs: {{}},
                    windowWidth: (typeof window !== 'undefined' ? window.innerWidth : 9999),
                    isDetailModalOpen: false,
                    ciPanel: '{conversion_issues_initial_panel(conversion_issues_artifact)}',
                    ciOpenDetail: null,
                    ciOpenMenu: null,
                    ciFilters: {{}},
                    ciCodeFull: {{}}
                }}
            }},
            computed: {{
                hasDynamicSqlMeta() {{
                    return dynamicSqlMeta && typeof dynamicSqlMeta === 'object' && Object.keys(dynamicSqlMeta).length > 0;
                }},
                dynamicSqlFiles() {{
                    // SCAI emits metadata.files (camelCase keys: sourceDir,
                    // issuesCsv, topLevelCodeUnitsCsv, registryDir).
                    const files = (dynamicSqlMeta && dynamicSqlMeta.files) ? dynamicSqlMeta.files : {{}};
                    return files || {{}};
                }},
                formattedDynamicSqlGeneratedAt() {{
                    const raw = dynamicSqlMeta && dynamicSqlMeta.generatedAt ? String(dynamicSqlMeta.generatedAt) : '';
                    if (!raw) return 'Unknown';
                    const d = new Date(raw);
                    if (Number.isNaN(d.getTime())) return raw;
                    return d.toLocaleString(undefined, {{
                        year: 'numeric',
                        month: 'short',
                        day: '2-digit',
                        hour: '2-digit',
                        minute: '2-digit'
                    }});
                }},
                groupedByCodeUnit() {{
                    const groups = {{}};
                    if (!Array.isArray(this.jsonData)) {{
                        console.error('jsonData is not an array');
                        return groups;
                    }}
                    
                    this.jsonData.forEach(row => {{
                        const codeUnitId = row.code_unit_id || 'unknown';
                        if (!groups[codeUnitId]) groups[codeUnitId] = [];
                        groups[codeUnitId].push(row);
                    }});
                    return groups;
                }},
                analyzedOccurrences() {{
                    if (!Array.isArray(this.jsonData)) return [];
                    return this.jsonData.filter(row => !isPendingStatus(row && row.status));
                }},
                analyzedOccurrencesCount() {{
                    return Array.isArray(this.analyzedOccurrences) ? this.analyzedOccurrences.length : 0;
                }},
                pendingOccurrencesCount() {{
                    if (!Array.isArray(this.jsonData)) return 0;
                    return this.jsonData.filter(row => isPendingStatus(row && row.status)).length;
                }},
                codeUnitCards() {{
                    try {{
                        return Object.keys(this.groupedByCodeUnit).map(code_unit_id => {{
                            const allOccurrences = this.groupedByCodeUnit[code_unit_id];
                            
                            if (!Array.isArray(allOccurrences) || allOccurrences.length === 0) {{
                                console.warn(`No occurrences for code unit: ${{code_unit_id}}`);
                                return null;
                            }}
                            
                            const analyzedOccurrences = allOccurrences.filter(occ => !isPendingStatus(occ && occ.status));
                            const pendingCount = allOccurrences.length - analyzedOccurrences.length;
                            const categories = new Set();
                            allOccurrences.forEach(occ => {{
                                const code = occ && occ.issue_code ? String(occ.issue_code).trim() : '';
                                if (code) categories.add(code);
                            }});
                            
                            const firstOcc = analyzedOccurrences[0] || allOccurrences[0] || {{}};
                            
                            return {{
                                code_unit_id,
                                name: firstOcc.name || 'Unknown',
                                filename: firstOcc.filename || 'Unknown',
                                code_unit_start_line: firstOcc.code_unit_start_line || 0,
                                lines_of_code: firstOcc.lines_of_code || 0,
                                maxComplexity: this.getMaxComplexity(allOccurrences),
                                occurrenceCount: allOccurrences.length,
                                pendingCount,
                                categories: Array.from(categories),
                                occurrences: allOccurrences.map(occ => ({{
                                    ...occ,
                                    parsedNotes: this.parseNotes(occ.notes)
                                }}))
                            }};
                        }}).filter(card => card !== null).sort((a, b) => {{
                            const complexityOrder = {{ critical: 0, high: 1, medium: 2, low: 3 }};
                            const aComplexity = a.maxComplexity || 'low';
                            const bComplexity = b.maxComplexity || 'low';
                            const complexityDiff = (complexityOrder[aComplexity] || 3) - (complexityOrder[bComplexity] || 3);
                            if (complexityDiff !== 0) return complexityDiff;
                            return b.occurrenceCount - a.occurrenceCount;
                        }});
                    }} catch (error) {{
                        console.error('Error in codeUnitCards:', error);
                        return [];
                    }}
                }},
                filteredCodeUnits() {{
                    try {{
                        return this.codeUnitCards.filter(unit => {{
                            if (!unit) return false;
                            
                            const searchLower = (this.searchQuery || '').toLowerCase();
                            const matchesSearch = searchLower === '' ||
                                (unit.name || '').toLowerCase().includes(searchLower) ||
                                (unit.filename || '').toLowerCase().includes(searchLower) ||
                                (Array.isArray(unit.categories) && unit.categories.join(' ').toLowerCase().includes(searchLower)) ||
                                (Array.isArray(unit.occurrences) && unit.occurrences.some(o => String((o && o.generated_sql) || '').toLowerCase().includes(searchLower)));
                            
                            const matchesComplexity = this.complexityFilter === 'all' || 
                                unit.maxComplexity === this.complexityFilter;
                            
                            return matchesSearch && matchesComplexity;
                        }});
                    }} catch (error) {{
                        console.error('Error in filteredCodeUnits:', error);
                        return [];
                    }}
                }},
                selectedCodeUnit() {{
                    if (!this.selectedCodeUnitId) return null;
                    const all = Array.isArray(this.codeUnitCards) ? this.codeUnitCards : [];
                    return all.find(u => u && u.code_unit_id === this.selectedCodeUnitId) || null;
                }},
                isModalMode() {{
                    // Keep in sync with the CSS breakpoint used to switch to single-column list
                    return (this.windowWidth || 0) < 1750;
                }},
                totalOccurrences() {{ 
                    return Array.isArray(this.jsonData) ? this.jsonData.length : 0;
                }},
                uniqueCodeUnits() {{ 
                    return Array.isArray(this.codeUnitCards) ? this.codeUnitCards.length : 0;
                }},
                sortedEwis() {{
                    const catalog = (dynamicSqlMeta && dynamicSqlMeta.ewiCatalog) ? dynamicSqlMeta.ewiCatalog : {{}};
                    const totals = {{}};
                    const units = {{}};
                    if (Array.isArray(this.jsonData)) {{
                        this.jsonData.forEach(row => {{
                            const code = String((row && row.issue_code) || '').trim() || 'UNKNOWN';
                            const codeUnitId = (row && row.code_unit_id) ? String(row.code_unit_id) : 'unknown';
                            totals[code] = (totals[code] || 0) + 1;
                            if (!units[code]) units[code] = new Set();
                            units[code].add(codeUnitId);
                        }});
                    }}
                    const total = Object.values(totals).reduce((sum, n) => sum + n, 0) || 1;
                    return Object.keys(totals).map(code => {{
                        const entry = catalog[code] || {{}};
                        const count = totals[code];
                        const details = enrichDsqlEwi(code, entry);
                        return {{
                            code,
                            title: entry.title || code,
                            severity: entry.severity || 'Unknown',
                            count,
                            codeUnitCount: units[code] ? units[code].size : 0,
                            percentage: ((count / total) * 100).toFixed(1),
                            whatItIs: details.whatItIs,
                            whyFlagged: details.whyFlagged,
                            snowflakeRecommendation: details.snowflakeRecommendation,
                            docUrl: details.docUrl
                        }};
                    }}).sort((a, b) => {{
                        if (b.count !== a.count) return b.count - a.count;
                        return String(a.code).localeCompare(String(b.code));
                    }});
                }},
                sortedPatterns() {{
                    /**
                     * Category summary should reflect:
                     * - occurrences: how many times a category appears across all occurrences
                     * - code units: how many distinct code units contain at least one occurrence of the category
                     */
                    const totalsByCategory = {{}};
                    const codeUnitsByCategory = {{}};
                    const patterns = [];
                    const total = this.analyzedOccurrencesCount || 1; // Avoid division by zero

                    if (Array.isArray(this.analyzedOccurrences)) {{
                        this.analyzedOccurrences.forEach(row => {{
                            const codeUnitId = (row && row.code_unit_id) ? String(row.code_unit_id) : 'unknown';
                            if (row && Array.isArray(row.category)) {{
                                row.category.forEach(cat => {{
                                    if (cat && typeof cat === 'string') {{
                                        const category = cat.trim();
                                        if (!category) return;
                                        totalsByCategory[category] = (totalsByCategory[category] || 0) + 1;
                                        if (!codeUnitsByCategory[category]) codeUnitsByCategory[category] = new Set();
                                        codeUnitsByCategory[category].add(codeUnitId);
                                    }}
                                }});
                            }}
                        }});
                    }}

                    for (const [name, count] of Object.entries(totalsByCategory)) {{
                        const cuSet = codeUnitsByCategory[name];
                        const codeUnitCount = cuSet && typeof cuSet.size === 'number' ? cuSet.size : 0;
                        patterns.push({{
                            name,
                            count,
                            codeUnitCount,
                            percentage: ((count / total) * 100).toFixed(1)
                        }});
                    }}

                    return patterns.sort((a, b) => {{
                        if (b.count !== a.count) return b.count - a.count;
                        if (b.codeUnitCount !== a.codeUnitCount) return b.codeUnitCount - a.codeUnitCount;
                        const left = String((a && a.name) || '');
                        const right = String((b && b.name) || '');
                        if (left < right) return -1;
                        if (left > right) return 1;
                        return 0;
                    }});
                }},
                sortedSqlClassifications() {{
                    const totalsByClass = {{}};
                    const codeUnitsByClass = {{}};
                    const entries = [];
                    const total = this.analyzedOccurrencesCount || 1;

                    if (Array.isArray(this.analyzedOccurrences)) {{
                        this.analyzedOccurrences.forEach(row => {{
                            const codeUnitId = (row && row.code_unit_id) ? String(row.code_unit_id) : 'unknown';
                            const cls = String((row && row.sql_classification) || 'UNKNOWN').trim().toUpperCase();
                            totalsByClass[cls] = (totalsByClass[cls] || 0) + 1;
                            if (!codeUnitsByClass[cls]) codeUnitsByClass[cls] = new Set();
                            codeUnitsByClass[cls].add(codeUnitId);
                        }});
                    }}

                    for (const [name, count] of Object.entries(totalsByClass)) {{
                        const cuSet = codeUnitsByClass[name];
                        const codeUnitCount = cuSet && typeof cuSet.size === 'number' ? cuSet.size : 0;
                        entries.push({{
                            name,
                            count,
                            codeUnitCount,
                            percentage: ((count / total) * 100).toFixed(1)
                        }});
                    }}

                    return entries.sort((a, b) => b.count - a.count);
                }},
                allSqlClassifications() {{
                    const entries = Array.isArray(this.sortedSqlClassifications) ? this.sortedSqlClassifications : [];
                    return entries.map(e => e.name).filter(Boolean).sort();
                }},
                keyFindings() {{
                    const findings = [];
                    const ewis = Array.isArray(this.sortedEwis) ? this.sortedEwis : [];
                    
                    if (ewis.length > 0) {{
                        const top = ewis[0];
                        if (top && top.code && top.count !== undefined) {{
                            findings.push(`<strong>${{top.code}}</strong> is the most common Dynamic SQL EWI (${{top.count}} unresolved occurrences).`);
                        }}
                    }}
                    
                    if (this.pendingOccurrencesCount > 0) {{
                        findings.push(`<strong>${{this.pendingOccurrencesCount}}</strong> occurrence${{this.pendingOccurrencesCount === 1 ? '' : 's'}} pending AI review.`);
                    }}
                    
                    return findings;
                }}
            }},
            watch: {{
                activeTab(newTab) {{
                    // Every pane shares the document's scroll, so a switch would otherwise
                    // open mid-pane. Synchronous, so a sub-link's scrollIntoView still wins.
                    window.scrollTo(0, 0);
                    if (newTab === 'discovery' && this.discoveryTab === 'query-logs') {{
                        this.$nextTick(() => {{
                            if (typeof window.renderWorkloadInsightsCharts === 'function') {{
                                window.renderWorkloadInsightsCharts();
                            }}
                        }});
                    }}
                }},
                discoveryTab(newTab) {{
                    if (newTab !== 'query-logs') return;
                    this.$nextTick(() => {{
                        if (typeof window.renderWorkloadInsightsCharts === 'function') {{
                            window.renderWorkloadInsightsCharts();
                        }}
                    }});
                }},
                filteredCodeUnits(newList) {{
                    // Keep a valid selection as filters/search change
                    if (!Array.isArray(newList) || newList.length === 0) {{
                        this.selectedCodeUnitId = null;
                        this.isDetailModalOpen = false;
                        return;
                    }}
                    const stillVisible = newList.some(u => u && u.code_unit_id === this.selectedCodeUnitId);
                    if (!this.selectedCodeUnitId || !stillVisible) {{
                        this.selectedCodeUnitId = newList[0].code_unit_id;
                        this.showAllPatterns = false;
                    }}
                }},
                isModalMode(newVal) {{
                    // If we leave modal mode (wide screen), ensure modal is closed
                    if (!newVal) {{
                        this.isDetailModalOpen = false;
                        try {{ document.body.style.overflow = ''; }} catch (e) {{}}
                    }}
                }}
            }},
            methods: {{
                ciSelectPanel(id) {{
                    this.ciPanel = id;
                    this.ciOpenMenu = null;
                    this.ciOpenDetail = null;
                }},
                ciToggleDetail(id) {{
                    this.ciOpenDetail = this.ciOpenDetail === id ? null : id;
                }},
                ciToggleMenu(id) {{
                    this.ciOpenMenu = this.ciOpenMenu === id ? null : id;
                }},
                ciFilterOn(key, value) {{
                    const selected = this.ciFilters[key] || [];
                    return selected.indexOf(value) !== -1;
                }},
                ciToggleFilter(key, value, checked) {{
                    const selected = (this.ciFilters[key] || []).slice();
                    const index = selected.indexOf(value);
                    if (checked && index === -1) selected.push(value);
                    if (!checked && index !== -1) selected.splice(index, 1);
                    this.ciFilters = Object.assign({{}}, this.ciFilters, {{ [key]: selected }});
                    this.ciOpenDetail = null;
                }},
                ciClearFilter(key) {{
                    this.ciFilters = Object.assign({{}}, this.ciFilters, {{ [key]: [] }});
                    this.ciOpenDetail = null;
                }},
                ciRowVisible(panel, code, type) {{
                    const codes = this.ciFilters[panel + ':code'] || [];
                    const types = this.ciFilters[panel + ':type'] || [];
                    const codeOk = codes.length === 0 || codes.indexOf(code) !== -1;
                    const typeOk = types.length === 0 || types.indexOf(type) !== -1;
                    return codeOk && typeOk;
                }},
                ciCodeIsFull(id) {{
                    return this.ciCodeFull[id] === true;
                }},
                ciShowFullCode(id) {{
                    this.ciCodeFull = Object.assign({{}}, this.ciCodeFull, {{ [id]: true }});
                }},
                ciShowFocusedCode(id) {{
                    const next = Object.assign({{}}, this.ciCodeFull);
                    delete next[id];
                    this.ciCodeFull = next;
                }},
                selectDiscoveryTab(tab) {{
                    this.discoveryTab = tab;
                }},
                copyObjectLineagePrompt() {{
                    const source = document.getElementById('object-lineage-prompt');
                    if (!source) return;
                    const text = (source.innerText || source.textContent || '').trim();
                    const flash = () => {{
                        this.objectLineagePromptCopied = true;
                        setTimeout(() => {{ this.objectLineagePromptCopied = false; }}, 1500);
                    }};
                    // execCommand keeps the button working on the file:// origins
                    // these reports are usually opened from, where the async
                    // clipboard API is unavailable or rejects.
                    const fallback = () => {{
                        const area = document.createElement('textarea');
                        area.value = text;
                        document.body.appendChild(area);
                        area.select();
                        try {{ document.execCommand('copy'); flash(); }} finally {{ area.remove(); }}
                    }};
                    if (navigator.clipboard && navigator.clipboard.writeText) {{
                        navigator.clipboard.writeText(text).then(flash).catch(fallback);
                    }} else {{
                        fallback();
                    }}
                }},
                selectSection(tabs, first) {{
                    if (!tabs.includes(this.activeTab)) {{
                        this.activeTab = first || tabs[0];
                    }}
                }},
                isPendingStatus(status) {{
                    return isPendingStatus(status);
                }},
                codeUnitAllPending(unit) {{
                    return !!unit && unit.pendingCount > 0 && unit.pendingCount === unit.occurrenceCount;
                }},
                copyDsqlPrompt(which) {{
                    const source = document.getElementById('dsql-prompt-' + which);
                    if (!source) return;
                    const text = (source.innerText || source.textContent || '').trim();
                    const flash = () => {{
                        this.dsqlCopied = which;
                        setTimeout(() => {{ if (this.dsqlCopied === which) this.dsqlCopied = ''; }}, 1500);
                    }};
                    const fallback = () => {{
                        const area = document.createElement('textarea');
                        area.value = text;
                        document.body.appendChild(area);
                        area.select();
                        try {{ document.execCommand('copy'); flash(); }} finally {{ area.remove(); }}
                    }};
                    if (navigator.clipboard && navigator.clipboard.writeText) {{
                        navigator.clipboard.writeText(text).then(flash).catch(fallback);
                    }} else {{
                        fallback();
                    }}
                }},
                toggleDsqlEwi(code) {{
                    this.dsqlOpenEwi = this.dsqlOpenEwi === code ? null : code;
                }},
                getMaxComplexity(occurrences) {{
                    const complexityOrder = {{ critical: 0, high: 1, medium: 2, low: 3 }};
                    let max = 'low';
                    occurrences.forEach(occ => {{
                        const complexity = (occ.complexity || 'low').toLowerCase();
                        if (complexityOrder[complexity] !== undefined && complexityOrder[complexity] < complexityOrder[max]) {{
                            max = complexity;
                        }}
                    }});
                    return max;
                }},
                parseNotes(notesString) {{
                    // If notes is already an object, return structured data
                    if (typeof notesString === 'object') {{
                        return {{
                            justification: notesString.justification || notesString.notes || '',
                            complexity: notesString.complexity || '',
                            migration_considerations: notesString.migration_considerations || ''
                        }};
                    }}
                    
                    // Try to parse as JSON first
                    try {{
                        const notes = JSON.parse(notesString);
                        return {{
                            justification: notes.justification || notes.notes || '',
                            complexity: notes.complexity || '',
                            migration_considerations: notes.migration_considerations || ''
                        }};
                    }} catch (e) {{
                        // If not JSON, treat as plain text - put it all in justification
                        return {{ 
                            justification: notesString || 'No notes available',
                            complexity: '',
                            migration_considerations: ''
                        }};
                    }}
                }},
                selectCodeUnit(codeUnitId) {{
                    this.selectedCodeUnitId = codeUnitId;
                    this.showAllPatterns = false;
                    if (this.isModalMode) {{
                        this.openDetailModal();
                    }}
                }},
                openDetailModal() {{
                    this.isDetailModalOpen = true;
                    try {{ document.body.style.overflow = 'hidden'; }} catch (e) {{}}
                }},
                closeDetailModal() {{
                    this.isDetailModalOpen = false;
                    try {{ document.body.style.overflow = ''; }} catch (e) {{}}
                }},
                getOccurrenceTab(occId) {{
                    const id = String(occId);
                    return (this.occurrenceTabs && this.occurrenceTabs[id]) ? this.occurrenceTabs[id] : 'sql';
                }},
                setOccurrenceTab(occId, tab) {{
                    const id = String(occId);
                    if (!this.occurrenceTabs) this.occurrenceTabs = {{}};
                    this.occurrenceTabs[id] = tab;
                }},
                formatPatternList(patterns, limit) {{
                    const list = Array.isArray(patterns) ? patterns.filter(Boolean) : [];
                    const n = Number(limit) || list.length;
                    return list.slice(0, n).join(', ');
                }},
                clearFilters() {{
                    this.searchQuery = '';
                    this.complexityFilter = 'all';
                    this.sqlClassificationFilter = 'all';
                    // Selection will be set by watcher once filtered list updates
                }},
                scrollToSection(selector, tab = 'etl') {{
                    // Ensure the correct tab is active, then scroll to the section
                    this.activeTab = tab;
                    this.$nextTick(() => {{
                        try {{
                            const el = document.querySelector(selector);
                            if (el) {{
                                el.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
                            }}
                        }} catch (e) {{}}
                    }});
                }},
                getSqlClassificationColor(classification) {{
                    const colors = {{
                        'DQL': 'low', 'DML': 'medium', 'DDL': 'high',
                        'DCL': 'medium', 'TCL': 'medium', 'UNKNOWN': 'low'
                    }};
                    return colors[classification] || 'low';
                }}
            }},
            mounted() {{
                try {{
                    const params = new URLSearchParams(window.location.search);
                    const tab = params.get('tab');
                    if (tab) this.activeTab = tab;
                    const discoveryTab = params.get('discoveryTab');
                    if (discoveryTab) this.discoveryTab = discoveryTab;
                }} catch (e) {{}}
                // Initialize selection (first visible code unit) for a better default UX
                if (Array.isArray(this.filteredCodeUnits) && this.filteredCodeUnits.length > 0) {{
                    this.selectedCodeUnitId = this.filteredCodeUnits[0].code_unit_id;
                }}

                // Track viewport width to decide when to use modal vs side-by-side
                const onResize = () => {{
                    this.windowWidth = window.innerWidth;
                }};
                window.addEventListener('resize', onResize);

                // Close modal on ESC
                const onKeyDown = (e) => {{
                    if (e && e.key === 'Escape' && this.isDetailModalOpen) {{
                        this.closeDetailModal();
                    }}
                }};
                window.addEventListener('keydown', onKeyDown);

                const closeCiMenu = (event) => {{
                    const target = event && event.target;
                    if (target && target.closest && (target.closest('.ci-filter-menu') || target.closest('.ci-filter-arrow'))) {{
                        return;
                    }}
                    this.ciOpenMenu = null;
                }};
                document.addEventListener('click', closeCiMenu);
            }}
        }}).mount('#app');
        
        function toggleCallers(objId, event) {{
            const callerList = document.getElementById('callers-' + objId);
            const button = event.currentTarget;
            
            if (callerList.classList.contains('show')) {{
                callerList.classList.remove('show');
                button.classList.remove('expanded');
            }} else {{
                callerList.classList.add('show');
                button.classList.add('expanded');
            }}
        }}
        
        // Exclusion table filter functionality
        function filterExclusionTable() {{
            const classificationFilter = document.getElementById('classification-filter');
            const typeFilter = document.getElementById('type-filter');
            const schemaFilter = document.getElementById('schema-filter');
            const reasonFilter = document.getElementById('reason-filter');
            const searchInput = document.getElementById('search-objects');
            const table = document.getElementById('exclusion-objects-table');
            const countSpan = document.getElementById('table-count');
            
            if (!table) return;
            
            const classification = classificationFilter ? classificationFilter.value : 'all';
            const objType = typeFilter ? typeFilter.value : 'all';
            const schema = schemaFilter ? schemaFilter.value : 'all';
            const reason = reasonFilter ? reasonFilter.value : 'all';
            const searchText = searchInput ? searchInput.value.toLowerCase() : '';
            
            // Get data rows (not details rows)
            const rows = table.querySelectorAll('tbody tr:not(.details-row)');
            
            let visibleCount = 0;
            let totalCount = rows.length;
            
            rows.forEach(row => {{
                const rowClassification = row.getAttribute('data-classification');
                const rowType = row.getAttribute('data-type');
                const rowSchema = row.getAttribute('data-schema');
                const rowReason = row.getAttribute('data-reason');
                const rowText = row.textContent.toLowerCase();
                
                const matchesClassification = classification === 'all' || (rowClassification && rowClassification.includes(classification));
                const matchesType = objType === 'all' || rowType === objType;
                const matchesSchema = schema === 'all' || rowSchema === schema;
                const matchesReason = reason === 'all' || (rowReason && rowReason.includes(reason));
                const matchesSearch = searchText === '' || rowText.includes(searchText);
                
                if (matchesClassification && matchesType && matchesSchema && matchesReason && matchesSearch) {{
                    row.style.display = '';
                    visibleCount++;
                }} else {{
                    row.style.display = 'none';
                    row.classList.remove('expanded');
                    const icon = row.querySelector('.expand-icon');
                    if (icon) icon.textContent = '+';
                }}
            }});
            
            // Hide all details rows when filtering
            table.querySelectorAll('.details-row').forEach(detailRow => {{
                detailRow.style.display = 'none';
            }});
            
            // Reset expanded state
            table.querySelectorAll('tr.expanded').forEach(row => {{
                row.classList.remove('expanded');
                const icon = row.querySelector('.expand-icon');
                if (icon) icon.textContent = '+';
            }});
            
            if (countSpan) {{
                countSpan.textContent = `Showing ${{visibleCount}} of ${{totalCount}} objects`;
            }}
        }}
        
        // Clear all filters
        function clearExclusionFilters() {{
            const classificationFilter = document.getElementById('classification-filter');
            const typeFilter = document.getElementById('type-filter');
            const schemaFilter = document.getElementById('schema-filter');
            const reasonFilter = document.getElementById('reason-filter');
            const searchInput = document.getElementById('search-objects');
            
            if (classificationFilter) classificationFilter.value = 'all';
            if (typeFilter) typeFilter.value = 'all';
            if (schemaFilter) schemaFilter.value = 'all';
            if (reasonFilter) reasonFilter.value = 'all';
            if (searchInput) searchInput.value = '';
            
            filterExclusionTable();
        }}
        
        // Toggle details row
        function toggleDetails(rowId, rowElement) {{
            const detailsRow = document.getElementById('details-' + rowId);
            if (!detailsRow) return;
            
            if (detailsRow.style.display === 'none') {{
                detailsRow.style.display = '';
                rowElement.classList.add('expanded');
                const icon = rowElement.querySelector('.expand-icon');
                if (icon) icon.textContent = '−';
            }} else {{
                detailsRow.style.display = 'none';
                rowElement.classList.remove('expanded');
                const icon = rowElement.querySelector('.expand-icon');
                if (icon) icon.textContent = '+';
            }}
        }}
        
        // Initialize table count on load
        document.addEventListener('DOMContentLoaded', function() {{
            filterExclusionTable();
        }});
        
        // Navigate to table and optionally set filter
        function navigateToCategory(category) {{
            // Scroll to flagged objects table
            const tableSection = document.getElementById('objects');
            if (tableSection) {{
                const offset = 20;
                const elementPosition = tableSection.getBoundingClientRect().top;
                const offsetPosition = elementPosition + window.pageYOffset - offset;
                
                window.scrollTo({{
                    top: offsetPosition,
                    behavior: 'smooth'
                }});
            }}
            
            // Set classification filter based on category
            const classificationFilter = document.getElementById('classification-filter');
            if (classificationFilter) {{
                if (category === 'temp') {{
                    classificationFilter.value = 'temp';
                }} else if (category === 'deprecated') {{
                    classificationFilter.value = 'deprecated';
                }} else if (category === 'testing') {{
                    classificationFilter.value = 'testing';
                }} else if (category === 'duplicate') {{
                    classificationFilter.value = 'duplicate';
                }} else {{
                    classificationFilter.value = 'all';
                }}
                filterExclusionTable();
            }}
        }}
        
        // ============================================
        // Missing Objects Table Functionality
        // ============================================
        const missingObjectsData = {missing_objects_json};
        let filteredMissingObjects = [...missingObjectsData];
        let missingCurrentPage = 1;
        const missingPageSize = 50;
        
        function initMissingObjectsTable() {{
            filterMissingObjects();
        }}
        
        function filterMissingObjects() {{
            const searchTerm = (document.getElementById('missing-search')?.value || '').toLowerCase();
            
            filteredMissingObjects = missingObjectsData.filter(obj => {{
                if (!searchTerm) return true;
                // Search in referenced name
                if (obj.referenced.toLowerCase().includes(searchTerm)) return true;
                // Search in callers array
                if (obj.callers && obj.callers.some(c => c.toLowerCase().includes(searchTerm))) return true;
                return false;
            }});
            
            missingCurrentPage = 1;
            renderMissingObjectsTable();
        }}
        
        function renderMissingObjectsTable() {{
            const tbody = document.getElementById('missing-objects-tbody');
            if (!tbody) return;
            
            const start = (missingCurrentPage - 1) * missingPageSize;
            const end = start + missingPageSize;
            const pageData = filteredMissingObjects.slice(start, end);
            
            if (pageData.length === 0) {{
                tbody.innerHTML = '<tr><td colspan="2" style="padding: 40px; text-align: center; color: #64748B;">No missing objects found matching your criteria.</td></tr>';
            }} else {{
                tbody.innerHTML = pageData.map((obj, idx) => {{
                    const callersList = (obj.callers || []).map(c => escapeHtml(c)).join('<br>');
                    const callersCount = (obj.callers || []).length;
                    return `
                    <tr style="background: ${{idx % 2 === 0 ? '#FFFFFF' : '#F9FAFB'}}; border-bottom: 1px solid #E2E8F0;">
                        <td style="padding: 12px 16px;">
                            <div style="font-weight: 600; color: #102E46; word-break: break-all;">${{escapeHtml(obj.referenced)}}</div>
                        </td>
                        <td style="padding: 12px 16px;">
                            <div style="color: #64748B; font-size: 0.8rem; margin-bottom: 4px;">Referenced by ${{callersCount}} object${{callersCount !== 1 ? 's' : ''}}:</div>
                            <div style="color: #475569; font-size: 0.85rem; word-break: break-all; line-height: 1.6;">${{callersList}}</div>
                        </td>
                    </tr>`;
                }}).join('');
            }}
            
            // Update pagination info
            const totalPages = Math.ceil(filteredMissingObjects.length / missingPageSize);
            const pageInfo = document.getElementById('missing-page-info');
            const countDisplay = document.getElementById('missing-count-display');
            const prevBtn = document.getElementById('missing-prev-btn');
            const nextBtn = document.getElementById('missing-next-btn');
            
            if (pageInfo) {{
                pageInfo.textContent = `Page ${{missingCurrentPage}} of ${{totalPages || 1}}`;
            }}
            if (countDisplay) {{
                countDisplay.textContent = `Showing ${{filteredMissingObjects.length}} of ${{missingObjectsData.length}} objects`;
            }}
            if (prevBtn) {{
                prevBtn.disabled = missingCurrentPage <= 1;
                prevBtn.style.opacity = prevBtn.disabled ? '0.5' : '1';
            }}
            if (nextBtn) {{
                nextBtn.disabled = missingCurrentPage >= totalPages;
                nextBtn.style.opacity = nextBtn.disabled ? '0.5' : '1';
            }}
        }}
        
        function changeMissingPage(delta) {{
            const totalPages = Math.ceil(filteredMissingObjects.length / missingPageSize);
            const newPage = missingCurrentPage + delta;
            if (newPage >= 1 && newPage <= totalPages) {{
                missingCurrentPage = newPage;
                renderMissingObjectsTable();
            }}
        }}
        
        function escapeHtml(text) {{
            const div = document.createElement('div');
            div.textContent = text || '';
            return div.innerHTML;
        }}
        
        function downloadMissingObjectsCSV() {{
            const exportRows = getMissingObjectsExportRows();
            if (exportRows.length === 0) {{
                alert('No missing objects to export.');
                return;
            }}

            const headers = ['Object Name', 'File', 'Dependents', 'Conversion Status'];
            let csvContent = headers.join(',') + '\\n';

            exportRows.forEach(row => {{
                const csvRow = [
                    escapeCSV(row.object_name),
                    escapeCSV(row.file),
                    row.dependents,
                    escapeCSV(row.conversion_status)
                ];
                csvContent += csvRow.join(',') + '\\n';
            }});
            
            const blob = new Blob([csvContent], {{ type: 'text/csv;charset=utf-8;' }});
            const link = document.createElement('a');
            link.href = URL.createObjectURL(blob);
            link.download = 'missing_objects.csv';
            link.click();
        }}
        
        function downloadMissingObjectsExcel() {{
            const exportRows = getMissingObjectsExportRows();
            if (exportRows.length === 0) {{
                alert('No missing objects to export.');
                return;
            }}

            if (typeof XLSX === 'undefined') {{
                alert('Excel export requires the XLSX library. Please use CSV export instead.');
                return;
            }}
            
            const headers = ['Object Name', 'File', 'Dependents', 'Conversion Status'];
            const data = exportRows.map(row => {{
                return [
                    row.object_name,
                    row.file,
                    row.dependents,
                    row.conversion_status
                ];
            }});
            
            const ws = XLSX.utils.aoa_to_sheet([headers, ...data]);
            ws['!cols'] = [{{ wch: 52 }}, {{ wch: 70 }}, {{ wch: 14 }}, {{ wch: 18 }}];
            
            const wb = XLSX.utils.book_new();
            XLSX.utils.book_append_sheet(wb, ws, 'Missing Objects');
            XLSX.writeFile(wb, 'missing_objects.xlsx');
        }}

        function getMissingObjectsExportRows() {{
            // Preferred source: Dependencies "All Objects" table data for exact column parity.
            if (typeof allObjectsData !== 'undefined' && Array.isArray(allObjectsData) && allObjectsData.length > 0) {{
                return allObjectsData
                    .filter(obj => String(obj?.conversion_status || '').toLowerCase() === 'missing')
                    .map(obj => ({{
                        object_name: String(obj?.name || ''),
                        file: String(obj?.file || '-'),
                        dependents: Number(obj?.dependents || 0),
                        conversion_status: String(obj?.conversion_status || 'Missing'),
                    }}));
            }}

            // Fallback: derived from overview missing-object data if dependencies payload is unavailable.
            return (filteredMissingObjects || []).map(obj => ({{
                object_name: String(obj?.referenced || ''),
                file: '-',
                dependents: Array.isArray(obj?.callers) ? obj.callers.length : Number(obj?.dependants_count || 0),
                conversion_status: 'Missing',
            }}));
        }}

        function toggleMissingExportMenu() {{
            const menu = document.getElementById('missingExportMenu');
            if (!menu) return;
            if (menu.style.display === 'none' || menu.style.display === '') {{
                menu.style.display = 'block';
            }} else {{
                menu.style.display = 'none';
            }}
        }}
        
        // Initialize on page load
        window.addEventListener('DOMContentLoaded', function() {{
            initMissingObjectsTable();
            document.addEventListener('click', function(event) {{
                const exportBtn = document.getElementById('missingExportBtn');
                const exportMenu = document.getElementById('missingExportMenu');
                if (exportBtn && exportMenu && !exportBtn.contains(event.target) && !exportMenu.contains(event.target)) {{
                    exportMenu.style.display = 'none';
                }}
            }});
        }});
        
        // CSV Export Function
        function downloadCSV(category) {{
            let dataToExport = exportData;
            let filename = 'naming_convention_analysis';
            
            if (category === 'temp') {{
                dataToExport = exportData.filter(obj => obj.category === 'Temporary/Staging');
                filename = 'temporary_staging_objects';
            }} else if (category === 'deprecated') {{
                dataToExport = exportData.filter(obj => obj.category === 'Deprecated/Legacy');
                filename = 'deprecated_legacy_objects';
            }} else if (category === 'testing') {{
                dataToExport = exportData.filter(obj => obj.category === 'Testing');
                filename = 'testing_objects';
            }} else if (category === 'duplicate') {{
                dataToExport = exportData.filter(obj => obj.category === 'Duplicate');
                filename = 'duplicate_objects';
            }}
            
            if (dataToExport.length === 0) {{
                alert('No objects to export in this category.');
                return;
            }}
            
            let headers = ['Category', 'Object Name', 'Full Name', 'Schema', 'Type', 'File', 'Production Version', 'Customer Decision', 'Testing Reason'];
            if (isAdaptive) {{
                headers.push('Confidence', 'Top Signals');
            }}
            let csvContent = headers.join(',') + '\\n';
            
            dataToExport.forEach(obj => {{
                const reason = obj.testing_reason || obj.questionable_reason || '';
                const productionVersion = obj.production_version || '';
                const decision = obj.customer_decision || 'Pending Review';
                const row = [
                    escapeCSV(obj.category || ''),
                    escapeCSV(obj.name || ''),
                    escapeCSV(obj.full_name || ''),
                    escapeCSV(obj.schema || ''),
                    escapeCSV(obj.type || ''),
                    escapeCSV(obj.file || ''),
                    escapeCSV(productionVersion),
                    escapeCSV(decision),
                    escapeCSV(reason)
                ];
                if (isAdaptive) {{
                    row.push(escapeCSV((obj.confidence || 0).toString()));
                    const signals = (obj.signals || []).slice(0, 3).join('; ');
                    row.push(escapeCSV(signals));
                }}
                csvContent += row.join(',') + '\\n';
            }});
            
            const blob = new Blob([csvContent], {{ type: 'text/csv;charset=utf-8;' }});
            const link = document.createElement('a');
            const url = URL.createObjectURL(blob);
            link.setAttribute('href', url);
            link.setAttribute('download', filename + '.csv');
            link.style.visibility = 'hidden';
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
        }}
        
        // Excel Export Function
        function downloadExcel(category) {{
            let dataToExport = exportData;
            let filename = 'naming_convention_analysis';
            
            if (category === 'temp') {{
                dataToExport = exportData.filter(obj => obj.category === 'Temporary/Staging');
                filename = 'temporary_staging_objects';
            }} else if (category === 'deprecated') {{
                dataToExport = exportData.filter(obj => obj.category === 'Deprecated/Legacy');
                filename = 'deprecated_legacy_objects';
            }} else if (category === 'testing') {{
                dataToExport = exportData.filter(obj => obj.category === 'Testing');
                filename = 'testing_objects';
            }} else if (category === 'duplicate') {{
                dataToExport = exportData.filter(obj => obj.category === 'Duplicate');
                filename = 'duplicate_objects';
            }}
            
            if (dataToExport.length === 0) {{
                alert('No objects to export in this category.');
                return;
            }}
            
            let excelHeaders = ['Category', 'Object Name', 'Full Name', 'Schema', 'Type', 'File', 'Production Version', 'Customer Decision', 'Testing Reason'];
            if (isAdaptive) {{
                excelHeaders.push('Confidence', 'Top Signals');
            }}
            const worksheetData = [excelHeaders];
            
            dataToExport.forEach(obj => {{
                const reason = obj.testing_reason || obj.questionable_reason || '';
                const productionVersion = obj.production_version || '';
                const decision = obj.customer_decision || 'Pending Review';
                const row = [
                    obj.category || '',
                    obj.name || '',
                    obj.full_name || '',
                    obj.schema || '',
                    obj.type || '',
                    obj.file || '',
                    productionVersion,
                    decision,
                    reason
                ];
                if (isAdaptive) {{
                    row.push((obj.confidence || 0).toString());
                    const signals = (obj.signals || []).slice(0, 3).join('; ');
                    row.push(signals);
                }}
                worksheetData.push(row);
            }});
            
            const wb = XLSX.utils.book_new();
            const ws = XLSX.utils.aoa_to_sheet(worksheetData);
            
            const colWidths = [
                {{ wch: 20 }},
                {{ wch: 30 }},
                {{ wch: 40 }},
                {{ wch: 15 }},
                {{ wch: 15 }},
                {{ wch: 50 }},
                {{ wch: 40 }},
                {{ wch: 18 }},
                {{ wch: 40 }}
            ];
            if (isAdaptive) {{
                colWidths.push({{ wch: 12 }});
                colWidths.push({{ wch: 50 }});
            }}
            ws['!cols'] = colWidths;
            
            XLSX.utils.book_append_sheet(wb, ws, 'Objects');
            XLSX.writeFile(wb, filename + '.xlsx');
        }}
        
        function escapeCSV(field) {{
            if (field === null || field === undefined) {{
                return '';
            }}
            field = String(field);
            if (field.includes(',') || field.includes('"') || field.includes('\\n')) {{
                field = '"' + field.replace(/"/g, '""') + '"';
            }}
            return field;
        }}
        
        // Show toast notification
        function showToast(message, type) {{
            document.querySelectorAll('.toast').forEach(t => t.remove());
            
            const toast = document.createElement('div');
            toast.className = 'toast ' + (type || '');
            toast.textContent = message;
            document.body.appendChild(toast);
            
            setTimeout(() => toast.classList.add('show'), 10);
            
            setTimeout(() => {{
                toast.classList.remove('show');
                setTimeout(() => toast.remove(), 300);
            }}, 3000);
        }}
    </script>

    <!-- Exclusion chart boots after Vue mounts; a script inside the tab is dropped. -->
    <script>
        {exclusion_category_js}
    </script>

    <!-- Dynamic SQL pattern chart boots after Vue mounts; a script inside the tab is dropped. -->
    <script>
        {dynamic_sql_pattern_js}
    </script>

    <!-- Workload Insights charts are defined after Vue has compiled and mounted the tab. -->
    <script>
        {workload_insights_javascript}
    </script>
    
    <!-- SSIS Report JavaScript (package filters) -->
    <script>
        {ssis_js}
    </script>

    <!-- Informatica Report JavaScript (workflow filters) -->
    <script>
        {informatica_js}
    </script>

    <!-- DataStage Report JavaScript (job filters) -->
    <script>
        {datastage_js}
    </script>

    <!-- Anti-Patterns Report JavaScript -->
    <script>
        {anti_patterns_js}
    </script>

    <!-- Data Lineage Report JavaScript: the graph payload plus click-to-highlight.
         The payload has to be assigned out here rather than embedded in the tab
         body, because Vue drops a <script> element when it compiles the mounted
         template. -->
    <script>
        {data_lineage_js}
    </script>

    <!-- Dependencies Report JavaScript (separate script block for global scope) -->
    <script>
        {waves_js}
    </script>

    <!-- Data Migration & Validation tab JavaScript (runs after the Vue app mounts) -->
    <script>
        {data_migration_js}
    </script>

    <!-- Testing tab JavaScript (runs after the Vue app mounts) -->
    <script>
        {testing_js}
    </script>

    <!-- Info-icon tooltip handler -->
    <script>
        // Info-icon tooltips — appended to <body> so they escape any overflow/transform
        (function() {{
            let tip = null;
            document.addEventListener('mouseover', function(e) {{
                const icon = e.target.closest('.info-icon[data-info]');
                if (!icon) return;
                if (tip) tip.remove();
                tip = document.createElement('div');
                tip.className = 'info-tooltip-dynamic';
                tip.textContent = icon.getAttribute('data-info');
                document.body.appendChild(tip);
                const rect = icon.getBoundingClientRect();
                const tipW = tip.offsetWidth;
                const tipH = tip.offsetHeight;
                let left = rect.left + rect.width / 2 - tipW / 2;
                left = Math.max(8, Math.min(left, window.innerWidth - tipW - 8));
                tip.style.left = left + 'px';
                tip.style.top = (rect.top - tipH - 10) + 'px';
            }});
            document.addEventListener('mouseout', function(e) {{
                const icon = e.target.closest('.info-icon[data-info]');
                if (!icon) return;
                if (tip) {{ tip.remove(); tip = null; }}
            }});
        }})();
    </script>
    <script>
        // Dependencies metric-card tooltips — follow cursor
        (function() {{
            let tip = null;
            const OFFSET_X = 14;
            const OFFSET_Y = 14;

            function placeTip(evt) {{
                if (!tip) return;
                const tipW = tip.offsetWidth || 0;
                const tipH = tip.offsetHeight || 0;
                const maxX = window.innerWidth - tipW - 8;
                const maxY = window.innerHeight - tipH - 8;
                const x = Math.max(8, Math.min(evt.clientX + OFFSET_X, maxX));
                const y = Math.max(8, Math.min(evt.clientY + OFFSET_Y, maxY));
                tip.style.left = x + 'px';
                tip.style.top = y + 'px';
            }}

            const tooltipCard = '.tab-content.dependencies-tab .metric-card[data-tooltip], .workload-inventory .inventory-tip[data-tooltip], #dynamic-sql-executive-summary .effort-card[data-tooltip]';

            document.addEventListener('mouseover', function(e) {{
                const card = e.target.closest(tooltipCard);
                if (!card) return;
                if (tip) tip.remove();
                tip = document.createElement('div');
                tip.className = 'metric-tooltip-cursor-dynamic';
                tip.textContent = card.getAttribute('data-tooltip') || '';
                document.body.appendChild(tip);
            }});

            document.addEventListener('mousemove', function(e) {{
                if (!tip) return;
                placeTip(e);
            }});

            document.addEventListener('mouseout', function(e) {{
                const card = e.target.closest(tooltipCard);
                if (!card) return;
                if (tip) {{
                    tip.remove();
                    tip = null;
                }}
            }});
        }})();
    </script>
    <script>
        function prepareReportForPrint() {{
            document.documentElement.classList.add('is-printing');
            if (window.Chart) {{
                Chart.defaults.animation = false;
            }}
            void document.body.offsetHeight;
            if (typeof window.renderWorkloadInsightsCharts === 'function') {{
                window.renderWorkloadInsightsCharts();
            }}
            if (window.Chart && typeof Chart.getChart === 'function') {{
                document.querySelectorAll('canvas').forEach(function (canvas) {{
                    var chart = Chart.getChart(canvas);
                    if (chart) chart.resize();
                }});
            }}
        }}
        window.addEventListener('beforeprint', prepareReportForPrint);
        window.addEventListener('afterprint', function () {{
            document.documentElement.classList.remove('is-printing');
        }});
    </script>
</body>
</html>
"""

    blank = dict(
        initial_active_tab="journey",
        journey_overview_html=_empty_tab("journey"),
        discovery_html=_empty_tab("discovery"),
        business_use_cases_html=_empty_tab("business-use-cases"),
        overview_html=_empty_tab("overview"),
        conversion_issues_html=_empty_tab("conversion-issues", "ci-tab"),
        effort_tab_html=_empty_tab("effort-estimates"),
        exclusion_html=_empty_tab("exclusion"),
        dynamic_sql_html=_empty_tab("dynamic-sql"),
        waves_html=_empty_tab("waves", "dependencies-tab"),
        etl_tab_content=_empty_tab("etl"),
        data_migration_html=_empty_tab("data-migration"),
        testing_html=_empty_tab("testing"),
        virtualization_html=_empty_tab("virtualization"),
        waves_js="",
        json_data_dynamic="[]",
        export_data_json="[]",
        ssis_js="",
        informatica_js="",
        datastage_js="",
        data_lineage_js="",
        anti_patterns_js="",
        workload_insights_javascript="",
        data_migration_js="",
        testing_js="",
        exclusion_category_js="",
        dynamic_sql_pattern_js="",
        effort_overrides_js="",
    )
    # Page file -> the pane it carries and the script data that pane reads.
    pages = {
        "discovery": (
            dict(
                discovery_html=discovery_html,
                data_lineage_js=data_lineage_js,
                anti_patterns_js=anti_patterns_js,
                workload_insights_javascript=workload_insights_javascript,
            ),
        ),
        "business-use-cases": (dict(business_use_cases_html=business_use_cases_html),),
        "overview": (
            dict(overview_html=overview_html, effort_overrides_js=effort_overrides_js),
        ),
        "effort-estimates": (
            dict(effort_tab_html=effort_tab_html, effort_overrides_js=effort_overrides_js),
        ),
        "conversion-issues": (dict(conversion_issues_html=conversion_issues_html),),
        "waves": (dict(waves_html=waves_html, waves_js=waves_js),),
        "exclusion": (
            dict(
                exclusion_html=exclusion_html,
                exclusion_category_js=exclusion_category_js,
                export_data_json=json_data_exclusion,
            ),
        ),
        "dynamic-sql": (
            dict(
                dynamic_sql_html=dynamic_sql_html,
                dynamic_sql_pattern_js=dynamic_sql_pattern_js,
                json_data_dynamic=json_data_dynamic,
            ),
        ),
        "etl": (
            dict(
                etl_tab_content=etl_tab_content,
                ssis_js=ssis_js,
                informatica_js=informatica_js,
                datastage_js=datastage_js,
            ),
        ),
        "data-migration": (
            dict(data_migration_html=data_migration_html, data_migration_js=data_migration_js),
        ),
        "testing": (dict(testing_html=testing_html, testing_js=testing_js),),
    }
    if virtualization_html:
        pages["virtualization"] = (dict(virtualization_html=virtualization_html),)
    if not has_exclusion:
        pages.pop("exclusion")

    if not output_file:
        return _compose(**{**blank, "journey_overview_html": journey_overview_html})

    from report_pages import PRINT_HTML_NAME, SECTION_FILES, clear_stale_section_pages

    report_dir = Path(output_file).parent
    keep = {SECTION_FILES[tab] for tab in pages}
    keep.add(PRINT_HTML_NAME)
    keep.add(Path(output_file).name)
    clear_stale_section_pages(report_dir, keep)
    for tab, (panes,) in pages.items():
        for key, value in panes.items():
            if isinstance(value, str) and not value.strip() and key.endswith("_html"):
                panes[key] = blank[key]
        (report_dir / SECTION_FILES[tab]).write_text(
            _compose(**{**blank, **panes, "initial_active_tab": tab}),
            encoding="utf-8",
        )
    # One file for headless --print-to-pdf. Screen pages stay split so Chrome can
    # open them; this sibling keeps every pane in one document the way the print
    # stylesheet expects. All Objects JS stays off: that table is print-omit.
    print_html = _compose(
        **{
            **blank,
            "journey_overview_html": journey_overview_html,
            "discovery_html": discovery_html,
            "business_use_cases_html": business_use_cases_html,
            "overview_html": overview_html,
            "conversion_issues_html": conversion_issues_html,
            "effort_tab_html": effort_tab_html,
            "exclusion_html": exclusion_html,
            "dynamic_sql_html": dynamic_sql_html,
            "waves_html": waves_html,
            "etl_tab_content": etl_tab_content,
            "data_migration_html": data_migration_html,
            "testing_html": testing_html,
            "virtualization_html": virtualization_html or blank["virtualization_html"],
            "json_data_dynamic": json_data_dynamic,
            "export_data_json": json_data_exclusion,
            "ssis_js": ssis_js,
            "informatica_js": informatica_js,
            "datastage_js": datastage_js,
            "data_lineage_js": data_lineage_js,
            "anti_patterns_js": anti_patterns_js,
            "workload_insights_javascript": workload_insights_javascript,
            "data_migration_js": data_migration_js,
            "testing_js": testing_js,
            "exclusion_category_js": exclusion_category_js,
            "dynamic_sql_pattern_js": dynamic_sql_pattern_js,
            "effort_overrides_js": effort_overrides_js,
        }
    )
    print_path = report_dir / PRINT_HTML_NAME
    print_path.write_text(print_html, encoding="utf-8")
    print(
        f"  {PRINT_HTML_NAME}: {print_path.stat().st_size:,} bytes",
        flush=True,
    )
    return _compose(**{**blank, "journey_overview_html": journey_overview_html})


def print_usage():
    """Print usage information"""
    print("Generate Multi-Tab HTML Report for Migration Assessment")
    print("\nUsage:")
    print("  python generate_multi_report.py [OPTIONS]")
    print("\nOptions:")
    print("  --exclusion-json PATH           Path to object exclusion JSON file")
    print("  --dynamic-sql-json PATH         Path to dynamic SQL analysis JSON file")
    print("  --waves-json PATH               Path to waves_analysis_*.json produced by `scai assessment waves`")
    print("  --snowconvert-reports-dir PATH  Path to SnowConvert reports directory (optional, for waves data)")
    print("  --output PATH                   Output path for HTML report (required)")
    print("\nExamples:")
    print("  # Generate report with all three data sources")
    print("  python generate_multi_report.py \\")
    print("      --exclusion-json data/object_exclusion.json \\")
    print("      --dynamic-sql-json data/sql_dynamic_analysis.json \\")
    print("      --waves-json path/to/waves_analysis_20241204_162225.json \\")
    print("      --output report.html")
    print("\n  # Generate report with only waves data")
    print("  python generate_multi_report.py \\")
    print("      --waves-json path/to/waves_analysis_20241204_162225.json \\")
    print("      --output report.html")


_SSIS_ETL_NAV_LINKS = (
    ("#executive-summary", "AI Summary"),
    ("#metrics", "Key Metrics"),
    ("#package-summary", "Package Classification"),
    ("#not-supported", "Component Conversion Breakdown"),
)
_INFORMATICA_ETL_NAV_LINKS = (
    ("#informatica-executive-summary", "AI Summary"),
    ("#informatica-metrics", "Key Metrics"),
    ("#informatica-workflow-classification", "Workflow Classification"),
    ("#informatica-component-breakdown", "Component Breakdown"),
)


def _etl_nav_sublinks(links: Tuple[Tuple[str, str], ...]) -> str:
    return "".join(
        f'<a href="etl.html{anchor}" class="nav-sublink">{label}</a>'
        for anchor, label in links
    )


_DATASTAGE_ETL_NAV_LINKS = (
    ("#datastage-executive-summary", "AI Summary"),
    ("#datastage-metrics", "Key Metrics"),
    ("#datastage-job-classification", "Job Classification"),
    ("#datastage-stage-breakdown", "Stage Breakdown"),
)


def build_etl_nav_sublist(*, has_ssis: bool, has_informatica: bool, has_datastage: bool = False) -> str:
    platforms = [
        (label, links)
        for label, links, present in (
            ("SSIS", _SSIS_ETL_NAV_LINKS, has_ssis),
            ("Informatica", _INFORMATICA_ETL_NAV_LINKS, has_informatica),
            ("DataStage", _DATASTAGE_ETL_NAV_LINKS, has_datastage),
        )
        if present
    ]
    if not platforms:
        return ""
    if len(platforms) == 1:
        inner = _etl_nav_sublinks(platforms[0][1])
    else:
        inner = "".join(
            f'<div class="nav-subhead">{label}</div>' + _etl_nav_sublinks(links)
            for label, links in platforms
        )
    return f'<div v-if="activeTab === \'etl\'" class="nav-sublist">{inner}</div>'


def _discover_etl_json(
    project_dir: Path, *, artifact_glob: str, legacy_name: str, legacy_folder: str
) -> Optional[Path]:
    """Newest timestamped artifact under artifacts/assessment/etl/, else a legacy assessment/ path."""
    etl_dir = project_dir / "artifacts" / "assessment" / "etl"
    if etl_dir.is_dir():
        matches = [p for p in etl_dir.glob(artifact_glob) if p.is_file()]
        if matches:
            matches.sort(key=lambda p: p.name, reverse=True)
            return matches[0]
    for candidate in (
        project_dir / "assessment" / legacy_folder / legacy_name,
        project_dir / "assessment" / legacy_name,
    ):
        if candidate.is_file():
            return candidate
    return None


def discover_ssis_json(project_dir: Path) -> Optional[Path]:
    """The SSIS assessment JSON that `scai assessment etl generate` wrote last."""
    return _discover_etl_json(
        project_dir,
        artifact_glob="etl_assessment_analysis_*.json",
        legacy_name="etl_assessment_analysis.json",
        legacy_folder="ssis",
    )


def discover_informatica_json(project_dir: Path) -> Optional[Path]:
    """The Informatica assessment JSON that `scai assessment etl generate` wrote last."""
    return _discover_etl_json(
        project_dir,
        artifact_glob="informatica_assessment_analysis_*.json",
        legacy_name="informatica_assessment_analysis.json",
        legacy_folder="informatica",
    )


def discover_datastage_json(project_dir: Path) -> Optional[Path]:
    """The DataStage assessment JSON that `scai assessment etl generate` wrote last."""
    return _discover_etl_json(
        project_dir,
        artifact_glob="datastage_assessment_analysis_*.json",
        legacy_name="datastage_assessment_analysis.json",
        legacy_folder="datastage",
    )


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(
        description='Generate Multi-Tab HTML Report for Migration Assessment',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    
    parser.add_argument(
        '--exclusion-json',
        type=Path,
        help='Path to object exclusion JSON file'
    )
    
    parser.add_argument(
        '--dynamic-sql-json',
        type=Path,
        help='Path to dynamic SQL analysis JSON file'
    )
    
    parser.add_argument(
        '--waves-json',
        type=Path,
        help='Path to waves_analysis_*.json produced by `scai assessment waves`.',
    )
    
    parser.add_argument(
        '--snowconvert-reports-dir',
        type=Path,
        help='Path to SnowConvert reports directory (optional, for waves data)'
    )
    
    parser.add_argument(
        '--ssis-json',
        type=Path,
        help='Path to SSIS assessment JSON file'
    )

    parser.add_argument(
        '--anti-patterns-json',
        type=Path,
        help='Path to anti-patterns assessment JSON file'
    )

    parser.add_argument(
        '--informatica-json',
        type=Path,
        help='Path to Informatica Power Center assessment JSON file'
    )

    parser.add_argument(
        '--informatica-source-dir',
        type=Path,
        help='Path to Informatica XML source directory (enables interactive DAG generation with connector edges)'
    )

    parser.add_argument(
        '--datastage-json',
        type=Path,
        help='Path to IBM DataStage assessment JSON file'
    )

    parser.add_argument(
        '--registry-dir',
        type=Path,
        help='Path to SnowConvert registry directory (JSON files, preferred over CSV)'
    )

    parser.add_argument(
        '--project-dir',
        type=Path,
        help='Path to the scai project root. When provided, --registry-dir defaults to <project-dir>/registry and --snowconvert-reports-dir searches <project-dir>/.scai/reports before legacy report locations.'
    )

    parser.add_argument(
        '--effort-estimates-json',
        type=Path,
        help='Path to effort-estimates JSON produced by `scai assessment effort-estimate`.'
    )

    parser.add_argument(
        '--workload-insights-json',
        type=Path,
        help='Path to workload-insights JSON produced by `scai assessment workload-insights`.'
    )

    parser.add_argument(
        '--data-lineage-json',
        type=Path,
        help='Path to data-lineage.json produced by `scai assessment data-lineage`.'
    )

    parser.add_argument(
        '--use-cases-dir',
        type=Path,
        help='Directory with candidates.json and review.json from the agentic use-case discovery '
             '(artifacts/assessment/use-cases).'
    )

    parser.add_argument(
        '--conversion-issues-json',
        type=Path,
        help='Path to conversion-issues.json produced by `scai assessment conversion-issues`.'
    )

    parser.add_argument(
        '--plugin-version',
        help='Migration plugin version scai was given (its global --plugin-version). '
             'The journey hero shows it as "AIM Plugin version {version}" when AIM_APP_VERSION is unset.'
    )

    parser.add_argument(
        '--output',
        type=Path,
        required=True,
        help='Output path for HTML report'
    )

    args = parser.parse_args()
    explicit_effort_estimates_json = args.effort_estimates_json
    explicit_workload_insights_json = args.workload_insights_json
    explicit_data_lineage_json = args.data_lineage_json

    # --project-dir auto-discovery: fill in registry-dir and snowconvert-reports-dir
    # from the conventional layout if they weren't set explicitly.
    if args.project_dir:
        if not args.project_dir.exists() or not args.project_dir.is_dir():
            print(f"Error: project directory not found: {args.project_dir}", file=sys.stderr)
            sys.exit(1)
        if not args.registry_dir:
            candidate = args.project_dir / "registry"
            if candidate.is_dir():
                args.registry_dir = candidate
                print(f"Using registry dir: {candidate}", file=sys.stderr)
            else:
                print(f"Warning: no registry dir found at {candidate}", file=sys.stderr)
        if not args.snowconvert_reports_dir:
            candidates = [
                args.project_dir / ".scai" / "reports",
                args.project_dir / "reports",
                args.project_dir / "Reports",
            ]
            for candidate in candidates:
                snowconvert_dir = candidate / "SnowConvert"
                if snowconvert_dir.is_dir() and any(
                    path.is_file() for path in snowconvert_dir.iterdir()
                ):
                    args.snowconvert_reports_dir = candidate
                    print(f"Using SnowConvert reports dir: {candidate}", file=sys.stderr)
                    break
        if not args.exclusion_json:
            matches = sorted((args.project_dir / "artifacts" / "assessment").glob("object_exclusion_analysis_*.json"))
            if matches:
                args.exclusion_json = matches[-1]  # latest by timestamp
                print(f"Using exclusion JSON: {args.exclusion_json}", file=sys.stderr)
        if not args.dynamic_sql_json:
            candidate = args.project_dir / "assessment" / "json" / "sql_dynamic_analysis.json"
            if candidate.is_file():
                args.dynamic_sql_json = candidate
                print(f"Using dynamic SQL JSON: {candidate}", file=sys.stderr)
        if not args.waves_json:
            matches = sorted((args.project_dir / "assessment").glob("waves_analysis_*.json"))
            if matches:
                args.waves_json = matches[-1]  # latest by timestamp
                print(f"Using waves JSON: {args.waves_json}", file=sys.stderr)
        if not args.ssis_json:
            discovered = discover_ssis_json(args.project_dir)
            if discovered:
                args.ssis_json = discovered
                print(f"Using SSIS JSON: {args.ssis_json}", file=sys.stderr)
        if not args.anti_patterns_json:
            ap_dir = args.project_dir / "artifacts" / "assessment"
            if ap_dir.is_dir():
                ap_candidates = sorted(ap_dir.glob("anti-patterns-*.json"))
                if ap_candidates:
                    args.anti_patterns_json = ap_candidates[-1]
                    print(f"Using anti-patterns JSON: {args.anti_patterns_json}", file=sys.stderr)
        if not args.data_lineage_json:
            # Stable filename, not globbed/timestamped like the artifacts above.
            candidate = args.project_dir / "artifacts" / "assessment" / "data-lineage.json"
            if candidate.is_file():
                args.data_lineage_json = candidate
                print(f"Using data lineage JSON: {candidate}", file=sys.stderr)
        if not args.use_cases_dir:
            candidate = args.project_dir / USE_CASES_DIR
            if (candidate / "review.json").is_file():
                args.use_cases_dir = candidate
                print(f"Using business use cases from: {candidate}", file=sys.stderr)
        if not args.effort_estimates_json:
            effort_dir = args.project_dir / "artifacts" / "assessment"
            if effort_dir.is_dir():
                effort_candidates = sorted(
                    effort_dir.glob("effort-estimates-*.json")
                )
                if effort_candidates:
                    args.effort_estimates_json = effort_candidates[-1]
                    print(
                        f"Using effort estimates JSON: {args.effort_estimates_json}",
                        file=sys.stderr,
                    )
        if not args.workload_insights_json:
            workload_dir = args.project_dir / "artifacts" / "assessment"
            if workload_dir.is_dir():
                workload_candidates = sorted(
                    workload_dir.glob("workload-insights-*.json")
                )
                if workload_candidates:
                    args.workload_insights_json = workload_candidates[-1]
                    print(
                        f"Using workload insights JSON: {args.workload_insights_json}",
                        file=sys.stderr,
                    )
        if not args.informatica_json:
            args.informatica_json = discover_informatica_json(args.project_dir)
            if args.informatica_json:
                print(f"Using Informatica JSON: {args.informatica_json}", file=sys.stderr)
        if not args.datastage_json:
            args.datastage_json = discover_datastage_json(args.project_dir)
            if args.datastage_json:
                print(f"Using DataStage JSON: {args.datastage_json}", file=sys.stderr)

    if not args.exclusion_json and not args.dynamic_sql_json and not args.waves_json and not args.ssis_json and not args.informatica_json and not args.datastage_json and not args.anti_patterns_json and not args.effort_estimates_json and not args.workload_insights_json and not args.data_lineage_json and not args.use_cases_dir and not args.registry_dir:
        print("Error: At least one data source (--exclusion-json, --dynamic-sql-json, --waves-json, --ssis-json, --informatica-json, --datastage-json, --anti-patterns-json, --effort-estimates-json, --workload-insights-json, --data-lineage-json, --use-cases-dir, --registry-dir, or --project-dir) must be provided", file=sys.stderr)
        print_usage()
        sys.exit(1)

    if args.exclusion_json and not args.exclusion_json.exists():
        print(f"Error: Exclusion JSON file not found: {args.exclusion_json}", file=sys.stderr)
        sys.exit(1)

    if args.dynamic_sql_json and not args.dynamic_sql_json.exists():
        print(f"Error: Dynamic SQL JSON file not found: {args.dynamic_sql_json}", file=sys.stderr)
        sys.exit(1)

    if args.waves_json and not args.waves_json.exists():
        print(f"Error: waves JSON not found: {args.waves_json}", file=sys.stderr)
        sys.exit(1)

    if args.ssis_json and not args.ssis_json.exists():
        print(f"Error: SSIS JSON file not found: {args.ssis_json}", file=sys.stderr)
        sys.exit(1)

    if args.anti_patterns_json and not args.anti_patterns_json.exists():
        print(f"Error: Anti-Patterns JSON file not found: {args.anti_patterns_json}", file=sys.stderr)
        sys.exit(1)

    if (
        explicit_effort_estimates_json
        and not explicit_effort_estimates_json.exists()
    ):
        print(
            f"Error: Effort estimates JSON file not found: {explicit_effort_estimates_json}",
            file=sys.stderr,
        )
        sys.exit(1)

    if (
        explicit_workload_insights_json
        and not explicit_workload_insights_json.exists()
    ):
        print(
            f"Error: Workload insights JSON file not found: {explicit_workload_insights_json}",
            file=sys.stderr,
        )
        sys.exit(1)

    if (
        explicit_data_lineage_json
        and not explicit_data_lineage_json.exists()
    ):
        print(
            f"Error: Data Lineage JSON file not found: {explicit_data_lineage_json}",
            file=sys.stderr,
        )
        sys.exit(1)

    # Registry-driven waves data. Two modes:
    # 1. --registry-dir + --waves-json: synthesize intrinsic data from registry,
    #    overlay algorithmic data (partitions, cycles, excluded_edges, is_picked_scc,
    #    transitive counts) from the real `scai assessment waves` JSON.
    # 2. --registry-dir only: synthesize a mock waves JSON with placeholder
    #    partition assignments.
    synthesized_waves_path = None
    if args.registry_dir:
        if not args.registry_dir.exists():
            print(f"Error: Registry directory not found: {args.registry_dir}", file=sys.stderr)
            sys.exit(1)
        if not WAVES_SUPPORT:
            print("Error: Waves modules unavailable; cannot synthesize from registry.", file=sys.stderr)
            sys.exit(1)
        from snowconvert_reports.loaders.waves_from_registry import (
            write_synthesized_waves_json,
            write_merged_waves_json,
        )

        synthesized_waves_path = Path(tempfile.mkstemp(
            suffix=".json", prefix="waves_from_registry_"
        )[1])

        if args.waves_json:
            print(
                f"Merging registry ({args.registry_dir}) with waves JSON ({args.waves_json})\n"
                f"  → {synthesized_waves_path}",
                file=sys.stderr,
            )
            write_merged_waves_json(
                args.registry_dir, args.waves_json, synthesized_waves_path
            )
        else:
            print(
                f"No --waves-json given; synthesizing from registry at {args.registry_dir}\n"
                f"  → {synthesized_waves_path}\n"
                f"  NOTE: partition_number / is_picked_scc / transitive counts are MOCKED.\n"
                f"        Provide --waves-json to overlay the real `scai assessment waves` output.",
                file=sys.stderr,
            )
            write_synthesized_waves_json(args.registry_dir, synthesized_waves_path)
        args.waves_json = synthesized_waves_path

    if args.informatica_json and not args.informatica_json.exists():
        print(f"Error: Informatica JSON file not found: {args.informatica_json}", file=sys.stderr)
        sys.exit(1)
    if args.datastage_json and not args.datastage_json.exists():
        print(f"Error: DataStage JSON file not found: {args.datastage_json}", file=sys.stderr)
        sys.exit(1)
    try:
            generate_multi_report(
                output_file=args.output,
                exclusion_json=args.exclusion_json,
                dynamic_sql_json=args.dynamic_sql_json,
                waves_json=args.waves_json,
                snowconvert_reports_dir=args.snowconvert_reports_dir,
                registry_dir=args.registry_dir,
                ssis_json=args.ssis_json,
                anti_patterns_json=args.anti_patterns_json,
                informatica_json=args.informatica_json,
                informatica_source_dir=getattr(args, 'informatica_source_dir', None),
                datastage_json=getattr(args, 'datastage_json', None),
                effort_estimates_json=getattr(args, 'effort_estimates_json', None),
                workload_insights_json=getattr(args, 'workload_insights_json', None),
                data_lineage_json=getattr(args, 'data_lineage_json', None),
                use_cases_dir=getattr(args, 'use_cases_dir', None),
                conversion_issues_json=getattr(args, 'conversion_issues_json', None),
                project_dir=getattr(args, 'project_dir', None),
                plugin_version=args.plugin_version,
            )
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        traceback.print_exc()
        sys.exit(1)
    finally:
        if synthesized_waves_path and synthesized_waves_path.exists():
            try:
                synthesized_waves_path.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    main()
