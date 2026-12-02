"""Write the output directory: the semantic-view YAML, the SQL rendered from it, gaps, reports and the manifest.

Every SQL file that defines a semantic view is rendered from the same model as the YAML under
`semantic_views/`, so the two always agree.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..compile.assemble import bridged_dimensions
from ..compile.compiler import Compilation, report_dict
from ..model.naming import sql_comment
from ..model.semantic import SemanticModel
from ..model.vocabulary import GapStatus, Status
from .ddl import render_ddl
from .yaml_io import dump_model

MANIFEST_VERSION = 5
YAML_DIR = "semantic_views"
VALIDATION_SQL = "validation.sql"
_TITLES = {"error": "Not converted", "warning": "Converted, review needed", "info": "Information"}


def _banner(status: str) -> str:
    if status == Status.COMPLETE:
        return ""
    return (
        f"-- WARNING: conversion status is {status}; see gaps.json. This script compiles and can be queried,\n"
        "-- but it is not a complete conversion.\n\n"
    )


def deploy_script(banner: str, views_sql: str, dependencies: list[str], semantic_ddl: str) -> str:
    """deploy_all.sql: views, then the family dependency views, then the semantic views."""
    return (
        banner
        + "-- Views, then semantic views. Run as one script.\n\n"
        + views_sql
        + "\n"
        + "".join(sql + "\n" for sql in dependencies)
        + semantic_ddl
    )


def render_report(report: dict, gaps: list[dict]) -> str:
    out = [*_report_summary(report), *_report_open_gaps(gaps)]
    for severity in ("error", "warning", "info"):
        out += _report_issues(report, severity)
    return "\n".join(out) + "\n"


def _cell(text: str) -> str:
    return text.replace("|", "/")


def _report_summary(report: dict) -> list[str]:
    out = [
        f"# Conversion report: SSAS cube [{report['cube']}]",
        "",
        f"Status: **{report['status']}**",
        "",
        "## Summary",
        "",
        "| Item | Count |",
        "|---|---|",
    ]
    for k, v in report["summary"].items():
        if isinstance(v, dict):
            v = ", ".join(f"{a}: {b}" for a, b in v.items()) or "0"
        out.append(f"| {k.replace('_', ' ')} | {v} |")
    return out


def _report_open_gaps(gaps: list[dict]) -> list[str]:
    open_gaps = [g for g in gaps if g["status"] == GapStatus.OPEN]
    if not open_gaps:
        return []
    out = ["", f"## Open gaps ({len(open_gaps)})", "", "| Gap | Who | Detail |", "|---|---|---|"]
    out += [f"| {_cell(g['id'])} | {g['resolvable_by']} | {_cell(g['message'])} |" for g in open_gaps]
    return out


def _report_issues(report: dict, severity: str) -> list[str]:
    items = [i for i in report["issues"] if i["severity"] == severity]
    if not items:
        return []
    out = ["", f"## {_TITLES[severity]} ({len(items)})", ""]
    by_category: dict[str, list[dict]] = {}
    for i in items:
        by_category.setdefault(i["category"], []).append(i)
    for category, rows in by_category.items():
        out += [f"### {category.replace('_', ' ')} ({len(rows)})", "", "| Object | Detail |", "|---|---|"]
        out += [f"| {_cell(r['object'])} | {_cell(r['message'])} |" for r in rows]
        out.append("")
    return out


def gap_counts(gaps: list[dict]) -> dict:
    counts: dict[str, dict[str, int]] = {}
    for g in gaps:
        bucket = counts.setdefault(g["status"], {})
        bucket[g["resolvable_by"]] = bucket.get(g["resolvable_by"], 0) + 1
    return counts


def bridged_views(c: Compilation) -> dict[str, list[str]]:
    """Dimensions each semantic view reaches through a many-to-many bridge; filter them IS NOT NULL for SSAS parity."""
    return {
        v.model.name: bridged_dimensions(c.state, v.tables) for v in c.views if bridged_dimensions(c.state, v.tables)
    }


def flattened_views(c: Compilation) -> list[dict]:
    """Where a semi-additive metric sliced by a bridged attribute is answered."""
    by_table = {v.fact: v.model for v in c.views if v.fact}
    return [
        {
            **f,
            "view": by_table[f["table"]].name,
            "fqn": by_table[f["table"]].fqn,
            "base_view": by_table[f["fact"]].name if f["fact"] in by_table else None,
        }
        for f in c.state.flattened
        if f["table"] in by_table
    ]


def build_manifest(c: Compilation, report: dict) -> dict:
    issues = report["issues"]
    return {
        "manifest_version": MANIFEST_VERSION,
        "cube": c.state.cube.name,
        "status": c.status,
        "snowflake_verified": False,
        "production_ready": False,
        "verification": {
            "generated": True,
            "data_checks": False,
            "deployment": False,
            "numerical_parity": False,
            "security": False,
            "current_artifacts": False,
        },
        "source": report["source"],
        "target": report["target"],
        "semantic_views": [
            {"name": model.name, "fqn": model.fqn, "yaml": f"{YAML_DIR}/{model.name}.yaml"} for model in _models(c)
        ],
        "gaps": c.gaps,
        "gap_counts": gap_counts(c.gaps),
        "issue_counts": {key: report["summary"]["issues"].get(key, 0) for key in ("error", "warning", "info")},
        "errors": [issue for issue in issues if issue["severity"] == "error"],
        "bridges": [bridge for bridge in c.state.bridge_plan if bridge["status"] != "resolved"],
        "flattened_views": flattened_views(c),
        "bridged_dimensions": bridged_views(c),
    }


def write_output(c: Compilation, out_dir: str, stub_tables: bool = False) -> dict:
    header, views_sql, models, yaml_texts = _sources(c)
    validation = _validation_sql(c, header)
    dependencies = []
    for family in (c.ytd_contributions, c.period_domains):
        if family and family.sql:
            dependencies.append(header + family.sql)
            validation += "\n" + "\n".join(check["sql"] + ";" for check in family.checks)
    semantic_ddl = header + "\n\n".join(render_ddl(model) for model in models) + "\n"
    files = {
        "deploy_all.sql": deploy_script(_banner(c.status), views_sql, dependencies, semantic_ddl),
        VALIDATION_SQL: validation,
    }
    if stub_tables:
        files["00_stub_tables.sql"] = c.stub_tables_sql
    report = report_dict(c)
    files["conversion_report.md"] = render_report(report, c.gaps)
    for model, text in zip(models, yaml_texts):
        files[f"{YAML_DIR}/{model.name}.yaml"] = text
    manifest = build_manifest(c, report)
    files["manifest.json"] = json.dumps(manifest, indent=2)
    _persist(out_dir, files)
    return manifest


def _sources(c: Compilation):
    state = c.state
    source = f"{state.o.source_database}.{state.o.source_schema or '<DSV schema>'}"
    header = (
        f"-- Generated from SSAS Multidimensional cube [{sql_comment(state.cube.name)}]\n"
        f"-- Source tables: {sql_comment(source)}\n\n"
    )
    views_sql = header + "\n\n".join(state.views.values()) + "\n"
    models = _models(c)
    return header, views_sql, models, [dump_model(model) for model in models]


def _models(c: Compilation) -> list[SemanticModel]:
    """Every semantic view, in deployment order: cube views, then YTD and prior-period families."""
    models = [view.model for view in c.views]
    if c.ytd_contributions:
        models.extend(c.ytd_contributions.models)
    if c.period_domains:
        models.extend(c.period_domains.models)
    return models


def _validation_sql(c: Compilation, header: str) -> str:
    return (
        header + "-- duplicate_keys and orphan_rows must be 0: a non-zero value means a "
        "relationship would\n-- fan out or drop rows and change metric values. case_collisions must be 0: a\n"
        "-- case-insensitive member still has two spellings. trailing_space_merges is information only:\n"
        "-- raw values SSAS trims into one member, as the semantic views do.\n\n"
        + "\n\n".join(c.state.validation)
        + "\n"
    )


def _persist(out_dir: str, files: dict) -> None:
    root = Path(out_dir)
    expected = {Path(name) for name in files}
    resolved_root = root.resolve()
    for name in files:
        if not (root / name).resolve().is_relative_to(resolved_root):
            raise ValueError(f"Refusing to write {name}: it resolves outside {out_dir}")
    semantic_dir = root / YAML_DIR
    if semantic_dir.exists():
        for path in semantic_dir.glob("*.yaml"):
            if path.relative_to(root) not in expected:
                path.unlink()
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
