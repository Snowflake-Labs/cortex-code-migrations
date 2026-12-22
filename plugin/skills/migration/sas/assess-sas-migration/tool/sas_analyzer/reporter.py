import json
import re
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional
from collections import Counter
from .parser import SASScript
from .constants import iter_countable_blocks
from .behavior import TITLES as BEHAVIOR_TITLES

# Findings listed one by one in the Markdown section / snippets (the JSON keeps all).
BEHAVIOR_ROW_LIMIT = 50
BEHAVIOR_SECTION_FILE = 'behavior_section.md'
BEHAVIOR_QUESTIONS_FILE = 'behavior_open_questions.md'


class AssessmentReporter:

    def __init__(self, config: Dict = None):
        self.config = config or {}

    def generate_assessment(self, scripts: List[SASScript], scores: List[Dict],
                            classifications: List[Dict], graph: Dict,
                            file_analyses: Dict[str, Dict]) -> Dict:
        portfolio = self._build_portfolio_summary(scripts, scores, classifications)
        files = self._build_file_details(scripts, scores, classifications, file_analyses)

        return {
            'metadata': {
                'tool_version': '1.0.0',
                'generated_at': datetime.now().isoformat(),
                'total_files': len(scripts),
                'config': self.config,
            },
            'portfolio_summary': portfolio,
            'files': files,
            'dependency_graph': graph,
        }

    def _build_portfolio_summary(self, scripts: List[SASScript], scores: List[Dict],
                                  classifications: List[Dict]) -> Dict:
        total_lines = sum(s.total_lines for s in scripts)

        # All block counts use the ONE canonical countable-block set so the
        # portfolio total, per-file counts, and tier distribution reconcile.
        total_blocks = sum(1 for s in scripts for _ in iter_countable_blocks(s))

        complexity_dist = Counter(s['complexity_level'] for s in scores)
        volume_dist = Counter(s['volume_level'] for s in scores)
        tier_dist = Counter(c['primary_tier'] for c in classifications)

        block_type_dist = Counter()
        for s in scripts:
            for b in iter_countable_blocks(s):
                block_type_dist[b.block_type.value] += 1

        func_usage = self._get_function_usage(scripts)

        # PROCs with no specific rule (tiered Tier 1, review manually). One line in the report.
        unrecognised = Counter()
        for c in classifications:
            for b in c['block_classifications']:
                if b.get('unrecognised'):
                    unrecognised[b['reason'].split()[2]] += 1

        return {
            'total_lines': total_lines,
            'total_blocks': total_blocks,
            'complexity_distribution': dict(complexity_dist),
            'volume_distribution': dict(volume_dist),
            'tier_distribution': dict(tier_dist),
            'block_type_distribution': dict(block_type_dist),
            'function_usage': dict(sorted(func_usage.items(), key=lambda x: -x[1])[:20]),
            'unrecognised_procs': dict(sorted(unrecognised.items())),
            'external_includes': self._external_includes(scripts),
            'behavior_summary': self._behavior_summary(scripts),
        }

    @staticmethod
    def _behavior_summary(scripts: List[SASScript]) -> Dict:
        by_rule: Dict[str, Dict] = {}
        for s in scripts:
            for f in s.behavior_findings:
                r = by_rule.setdefault(f['rule'], {'family': f['family'], 'findings': 0, 'files': set(),
                                                   'by_severity': Counter()})
                r['findings'] += 1
                r['files'].add(s.filename)
                r['by_severity'][f['severity']] += 1
        rules = {k: {**v, 'files': len(v['files']), 'by_severity': dict(v['by_severity'])}
                 for k, v in sorted(by_rule.items())}
        return {
            'files_with_findings': sum(1 for s in scripts if s.behavior_findings),
            'high_findings': sum(1 for s in scripts for f in s.behavior_findings if f['severity'] == 'HIGH'),
            'suspected_defects': sum(1 for s in scripts for f in s.behavior_findings if f['family'] == 'DEF'),
            'rules': rules,
        }

    @staticmethod
    def _external_includes(scripts: List[SASScript]) -> List[Dict]:
        """Every ``%include``; ``in_scope`` when its file is among the assessed files."""
        assessed = {s.filename.lower() for s in scripts}
        return [{'file': s.filename, 'path': inc['path'], 'dynamic': inc['dynamic'],
                 'in_scope': re.split(r'[\\/]', inc['path'])[-1].lower() in assessed}
                for s in scripts for inc in s.includes]

    def _build_file_details(self, scripts: List[SASScript], scores: List[Dict],
                            classifications: List[Dict], file_analyses: Dict[str, Dict]) -> List[Dict]:
        files = []
        for script, score, classification in zip(scripts, scores, classifications):
            deps = file_analyses.get(script.filename, {'creates': [], 'reads': [], 'external_sources': []})
            off = script.line_offset
            files.append({
                'filename': script.filename,
                'lines': script.total_lines,
                'line_endings_normalised': script.line_endings_normalised,
                'blocks': sum(1 for _ in iter_countable_blocks(script)),
                'complexity_score': score['overall_score'],
                'complexity_level': score['complexity_level'],
                'volume_level': score['volume_level'],
                'primary_tier': classification['primary_tier'],
                'tier_distribution': classification['tier_distribution'],
                # [start_line, end_line, tier, block_type] per block: source of `-- SAS:` anchors
                'block_ranges': [[b['start_line'] + off, b['end_line'] + off, b['tier'], b['block_type']]
                                 for b in classification['block_classifications']],
                'is_boilerplate': score['is_boilerplate'],
                'dependencies': {
                    'creates': deps['creates'],
                    'reads': deps['reads'],
                },
                'external_sources': deps['external_sources'],
                'includes': script.includes,
                'behavior_score': score['behavior_score'],
                'behavior_risk': score['behavior_risk'],
                'behavior_findings': script.behavior_findings,
            })
        return files

    def _get_function_usage(self, scripts: List[SASScript]) -> Dict[str, int]:
        import re
        function_counts: Counter = Counter()
        common_functions = [
            'INPUT', 'PUT', 'SUBSTR', 'TRIM', 'COMPRESS', 'UPCASE', 'LOWCASE',
            'SUM', 'MEAN', 'COUNT', 'MAX', 'MIN', 'ROUND', 'ABS',
            'INTCK', 'INTNX', 'TODAY', 'DATETIME', 'YEAR', 'MONTH', 'DAY',
            'CAT', 'CATS', 'CATX', 'SCAN', 'INDEX', 'TRANWRD',
            'COALESCE', 'IFN', 'IFC', 'MISSING', 'MDY', 'DATEPART',
        ]
        for script in scripts:
            full_content = '\n'.join(b.content for b in script.blocks).upper()
            for func in common_functions:
                count = len(re.findall(rf'\b{func}\s*\(', full_content))
                if count > 0:
                    function_counts[func] += count
        return dict(function_counts)

    def write_json(self, assessment: Dict, output_path: str):
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(assessment, f, indent=2, default=str)

    def write_markdown(self, assessment: Dict, output_path: str):
        md = self._render_markdown(assessment)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(md)

    def write_mermaid_dag(self, mermaid_str: str, output_path: str):
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(mermaid_str)

    def write_html(self, assessment: Dict, mermaid_str: str, output_path: str):
        from .html_report import render_html
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(render_html(assessment, mermaid_str))

    def _render_markdown(self, assessment: Dict) -> str:
        meta = assessment['metadata']
        portfolio = assessment['portfolio_summary']
        files = assessment['files']

        lines = []
        lines.append('# SAS Migration Assessment Report')
        lines.append('')
        lines.append(f'**Generated:** {meta["generated_at"]}')
        lines.append(f'**Total Files:** {meta["total_files"]}')
        lines.append('')

        lines.append('## Portfolio Summary')
        lines.append('')
        lines.append(f'| Metric | Value |')
        lines.append(f'|--------|-------|')
        lines.append(f'| Total SAS Files | {meta["total_files"]} |')
        lines.append(f'| Total Lines | {portfolio["total_lines"]:,} |')
        lines.append(f'| Total Blocks | {portfolio["total_blocks"]:,} |')
        lines.append('')

        lines.append('## Complexity Distribution')
        lines.append('')
        lines.append('| Level | Count | Percentage |')
        lines.append('|-------|-------|------------|')
        total = meta['total_files']
        for level in ['LOW', 'MEDIUM', 'HIGH']:
            count = portfolio['complexity_distribution'].get(level, 0)
            pct = (count / total * 100) if total > 0 else 0
            lines.append(f'| {level} | {count} | {pct:.1f}% |')
        lines.append('')

        lines.append('## Volume Distribution')
        lines.append('')
        lines.append('| Level | Count | Percentage |')
        lines.append('|-------|-------|------------|')
        for level in ['LOW', 'MEDIUM', 'HIGH']:
            count = portfolio['volume_distribution'].get(level, 0)
            pct = (count / total * 100) if total > 0 else 0
            lines.append(f'| {level} | {count} | {pct:.1f}% |')
        lines.append('')

        lines.append('## Translation Tier Distribution')
        lines.append('')
        lines.append('_Translation tier is the migration approach per file (independent of the '
                     'complexity score above). A file is Tier 3 if it has any Tier-3 block, else '
                     'Tier 2 if any Tier-2 block, else Tier 1 — matching the conversion skill._')
        lines.append('')
        lines.append('| Tier | Count | Percentage | Approach |')
        lines.append('|------|-------|------------|----------|')
        tier_map = {
            'TIER_1_SQL': ('Tier 1', 'Pure SQL (CTAS + CTEs + Window Functions)'),
            'TIER_2_SP': ('Tier 2', 'Snowflake Stored Procedures'),
            'TIER_3_PYSPARK': ('Tier 3', 'PySpark/SCOS Notebook'),
        }
        for tier_key, (label, approach) in tier_map.items():
            count = portfolio['tier_distribution'].get(tier_key, 0)
            pct = (count / total * 100) if total > 0 else 0
            lines.append(f'| {label} | {count} | {pct:.1f}% | {approach} |')
        lines.append('')

        lines.append('## Block Type Distribution')
        lines.append('')
        lines.append('| Block Type | Count |')
        lines.append('|-----------|-------|')
        for btype, count in sorted(portfolio['block_type_distribution'].items(), key=lambda x: -x[1]):
            lines.append(f'| {btype} | {count} |')
        lines.append('')

        if portfolio.get('function_usage'):
            lines.append('## Top SAS Functions Used')
            lines.append('')
            lines.append('| Function | Occurrences |')
            lines.append('|----------|-------------|')
            for func, count in list(portfolio['function_usage'].items())[:15]:
                lines.append(f'| {func} | {count} |')
            lines.append('')

        lines.append('## Complexity x Volume Matrix')
        lines.append('')
        matrix = {}
        for f in files:
            key = (f['complexity_level'], f['volume_level'])
            matrix[key] = matrix.get(key, 0) + 1
        lines.append('|  | Low Volume | Medium Volume | High Volume |')
        lines.append('|--|-----------|---------------|-------------|')
        for cl in ['LOW', 'MEDIUM', 'HIGH']:
            row = f'| {cl} Complexity |'
            for vl in ['LOW', 'MEDIUM', 'HIGH']:
                row += f' {matrix.get((cl, vl), 0)} |'
            lines.append(row)
        lines.append('')

        lines.append('## Per-File Details')
        lines.append('')
        lines.append('| File | Lines | Blocks | Score | Complexity | Volume | Tier | Behavior risk |')
        lines.append('|------|-------|--------|-------|------------|--------|------|---------------|')
        sorted_files = sorted(files, key=lambda x: x['complexity_score'], reverse=True)
        for f in sorted_files:
            lines.append(
                f'| {f["filename"]} | {f["lines"]} | {f["blocks"]} | '
                f'{f["complexity_score"]} | {f["complexity_level"]} | {f["volume_level"]} | '
                f'{f["primary_tier"]} | {f.get("behavior_risk", "NONE")} |'
            )
        lines.append('')

        inventory = assessment['dependency_graph'].get('data_source_inventory', [])
        if inventory:
            lines.append('## Data Source Inventory')
            lines.append('')
            lines.append('External libraries the module reads from or writes to, aggregated by library '
                         '(local WORK, unqualified, and SAS dictionary datasets excluded):')
            lines.append('')
            lines.append('| Source | Engine / Type | Tables | Direction |')
            lines.append('|--------|---------------|-------:|-----------|')
            for row in inventory:
                lines.append(f'| {row["source"]} | {row["engine"]} | {row["tables"]} | {row["direction"]} |')
            lines.append('')

        ext_inputs = assessment['dependency_graph'].get('external_inputs', [])
        if ext_inputs:
            lines.append('## External Dependencies')
            lines.append('')
            lines.append('Tables referenced but not created by any file in scope:')
            lines.append('')
            for ext in ext_inputs[:30]:
                lines.append(f'- `{ext}`')
            lines.append('')

        graph = assessment['dependency_graph']
        if graph.get('edges'):
            lines.append('## Dependency DAG')
            lines.append('')
            lines.append('See `dependency_dag.mmd` for the full Mermaid diagram.')
            lines.append('')
            lines.append(f'- **Files:** {len(graph["nodes"])}')
            lines.append(f'- **Dependencies:** {len(graph["edges"])}')
            lines.append(f'- **External Inputs:** {len(graph.get("external_inputs", []))}')
            lines.append('')

        lines.extend(self._render_includes_markdown(portfolio.get('external_includes', [])))
        lines.extend(render_behavior_section(assessment))
        lines.extend(self._render_egp_markdown(assessment.get('egp_projects')))
        return '\n'.join(lines)

    def write_behavior_snippets(self, assessment: Dict, output_dir: Path):
        """Pre-rendered Markdown the skill copies into assessment_complete.md (Parts 4 and 6)."""
        for name, lines in ((BEHAVIOR_SECTION_FILE, render_behavior_section(assessment)),
                            (BEHAVIOR_QUESTIONS_FILE, render_behavior_questions(assessment))):
            (output_dir / name).write_text('\n'.join(lines) + '\n', encoding='utf-8')

    @staticmethod
    def _render_includes_markdown(includes: List[Dict]) -> List[str]:
        if not includes:
            return []
        lines = ['## Included Files (%INCLUDE)', '',
                 '_Files pulled in at run time. Out-of-scope ones are code this assessment did not see._', '',
                 '| File | Includes | In scope | Dynamic path |', '|---|---|---|---|']
        for inc in includes:
            lines.append(f"| {inc['file']} | `{inc['path']}` | {'yes' if inc['in_scope'] else 'no'} | "
                         f"{'yes' if inc['dynamic'] else 'no'} |")
        lines.append('')
        return lines

    @staticmethod
    def _render_egp_markdown(egp: Optional[Dict]) -> List[str]:
        if not egp:
            return []
        lines = ['## Enterprise Guide Projects', '',
                 '_Extracted from `.egp` inputs. Per-project detail: '
                 '`egp_extracted/<project>/egp_manifest.json` and `egp_flow.mmd`._', '',
                 '| Project | EG version | Flows | Tasks | Code tasks | No-code tasks | Stale ZIP code | Warnings |',
                 '|---|---|---|---|---|---|---|---|']
        for p in egp['projects']:
            s = p['summary']
            version = p['eg_versions'][-1] if p['eg_versions'] else 'unknown'
            lines.append(f"| {Path(p['source']).name} | {version} | {s['flows']} | {s['tasks']} | "
                         f"{s['code_tasks']} | {s['no_code_tasks']} | {s['orphaned_zip_code']} | {s['warnings']} |")
        lines.append('')

        review = [(Path(p['source']).name, t) for p in egp['projects'] for t in p['tasks']
                  if t['code_source'] == 'none']
        if review:
            lines += ['### Tasks without code (manual review)', '',
                      '_These tasks produce no SAS code in the project file (e.g. exports, '
                      'wizard outputs). Recreate them in the target pipeline._', '',
                      '| Project | Task | Type | Output hints |', '|---|---|---|---|']
            for project, t in review:
                hints = '; '.join(f'{k}={v}' for k, v in t['output_hints'].items()) or '-'
                lines.append(f"| {project} | {t['label']} | {t['element_type']} | {hints.replace('|', '/')} |")
            lines.append('')

        cmp = egp.get('flow_vs_inferred') or {}
        if cmp:
            lines += ['### Process flow vs. inferred dataset dependencies', '',
                      f"- Agreed: {cmp.get('agreed', 0)}",
                      f"- Declared in flow only: {len(cmp.get('flow_only', []))}",
                      f"- Inferred from shared datasets only (not linked in the flow): "
                      f"{len(cmp.get('inferred_only', []))}", '']
        for failure in egp.get('failed', []):
            lines.append(f"- **Could not extract** `{Path(failure['source']).name}`: {failure['error']}")
        if egp.get('failed'):
            lines.append('')
        return lines


_SEVERITY_ORDER = {'HIGH': 0, 'MEDIUM': 1, 'LOW': 2}


def _cell(text: str, limit: int = 90) -> str:
    text = ' '.join(str(text).split()).replace('|', '/')
    return text if len(text) <= limit else text[:limit - 3] + '...'


def _all_findings(assessment: Dict) -> List[Dict]:
    return [{**f, 'file': fd['filename']} for fd in assessment['files'] for f in fd.get('behavior_findings', [])]


def render_behavior_section(assessment: Dict) -> List[str]:
    """Markdown 'Behavior & determinism risks' section; empty when nothing was found."""
    summary = assessment['portfolio_summary'].get('behavior_summary') or {}
    if not summary.get('rules'):
        return []
    lines = ['## Behavior & Determinism Risks', '',
             "_SAS reads rows in a fixed physical order; Snowflake tables have none. These constructs give "
             "results that depend on row order, on values Snowflake cannot reproduce, or on implicit DATA step "
             "behavior that may hide a SAS defect. Rules: `references/behavior-risk-rules.md`._", '',
             f"- Files with findings: {summary['files_with_findings']} of {assessment['metadata']['total_files']}",
             f"- HIGH findings: {summary['high_findings']}",
             f"- Suspected SAS defects (customer to confirm): {summary['suspected_defects']}", '',
             '| Rule | Construct | Findings | Files | HIGH | MEDIUM | LOW |',
             '|---|---|---:|---:|---:|---:|---:|']
    for rule, r in sorted(summary['rules'].items(),
                          key=lambda kv: (-kv[1]['by_severity'].get('HIGH', 0), -kv[1]['findings'])):
        sev = r['by_severity']
        lines.append(f"| `{rule}` | {BEHAVIOR_TITLES.get(rule, '')} | {r['findings']} | {r['files']} | "
                     f"{sev.get('HIGH', 0)} | {sev.get('MEDIUM', 0)} | {sev.get('LOW', 0)} |")
    rows = sorted((f for f in _all_findings(assessment) if f['severity'] != 'LOW' or f['family'] == 'DEF'),
                  key=lambda f: (f['family'] != 'DEF', _SEVERITY_ORDER[f['severity']], f['file'], f['line']))
    if rows:
        lines += ['', '### Findings to resolve (HIGH, MEDIUM and suspected defects)', '',
                  '| File | Line | Rule | Severity | SAS parity | Statement | Why |',
                  '|---|---:|---|---|---|---|---|']
        for f in rows[:BEHAVIOR_ROW_LIMIT]:
            lines.append(f"| {f['file']} | {f['line']} | `{f['rule']}` | {f['severity']} | {f['parity']} | "
                         f"`{_cell(f['statement'], 70)}` | {_cell(f['evidence'])} |")
        if len(rows) > BEHAVIOR_ROW_LIMIT:
            lines.append(f"\n_... and {len(rows) - BEHAVIOR_ROW_LIMIT} more in `assessment.json` "
                         "(`files[].behavior_findings`)._")
    lines.append('')
    return lines


def render_behavior_questions(assessment: Dict) -> List[str]:
    """Open-question rows for Part 6: one per suspected defect, one per file with HIGH tie risk."""
    findings = _all_findings(assessment)
    defects = [f for f in findings if f['family'] == 'DEF']
    ties: Dict[str, List[Dict]] = {}
    for f in findings:
        if f['family'] == 'ORD' and f['severity'] == 'HIGH' and f['parity'] == 'SAS_DET':
            ties.setdefault(f['file'], []).append(f)
    if not defects and not ties:
        return []
    lines = ['### Behavior Questions (from the assessment CLI)', '',
             '| # | Question | Why it matters | Blocks | Owner |', '|---|---|---|---|---|']
    n = 0
    for f in sorted(defects, key=lambda f: (f['file'], f['line']))[:BEHAVIOR_ROW_LIMIT]:
        n += 1
        lines.append(f"| {n} | `{f['file']}` line {f['line']}: {_cell(f['evidence'], 120)}. Intended, or a defect "
                     f"to fix after migration? | The conversion reproduces SAS exactly, including this | "
                     f"Sign-off | Customer |")
    for file, fs in sorted(ties.items()):
        n += 1
        where = ', '.join(str(f['line']) for f in fs[:8]) + (' ...' if len(fs) > 8 else '')
        lines.append(f"| {n} | `{file}` lines {where}: can the source tables keep their SAS row order "
                     f"(a row-number column), or which column makes these rows unique? | SAS breaks ties by "
                     f"row order; without it Snowflake may keep a different row | Validation | Customer |")
    lines.append('')
    return lines
