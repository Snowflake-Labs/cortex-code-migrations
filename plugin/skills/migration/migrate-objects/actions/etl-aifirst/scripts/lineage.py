#!/usr/bin/env python3
"""LINEAGE — surface the emitted project's cross-unit dependencies for the Code Unit Registry.

WHY THIS EXISTS. I-31 / `SNOW-3956440` Component 3: an AI-First-converted unit's registry entry
carries no `dependencies.dependsOn`, so the assessment reports built from the registry
(`ObjectReferences.*.csv`, missing-dependency analysis, ...) are silently incomplete for every unit
that took this path. `registry_loader.py::load_object_references_from_registry()` already
reconstructs those reports generically from any entry's `dependencies.dependsOn` array -- nothing
new is needed on that side once the array is populated. What's missing is the array itself.

WHY THIS IS A SEPARATE, READ-ONLY SCRIPT AND NOT A REGISTRY WRITE. Resolving a referenced table
name to the *other* unit's registry id is a name-matching problem this driver cannot do
deterministically: `emit_sources_yml.py` documents that the emitter never invents a database or
schema for a `source()` call (dbt resolves an undeclared source schema to the source's own name), so
a `source('raw', 'CUSTOMER')` call in the SQL is only ever a bare object name, not the bracketed
`[db].[schema].[name]` the registry's other entries carry. Matching that name to a registry id is
exactly the kind of ambiguous, sometimes-many-candidates lookup `query_registry` exists for and a
committed regex does not. So this script stops at the deterministic half -- which tables this
project's SQL actually reads, read off the bytes -- and leaves resolution + the `update_registry`
call to the agent driving the skill, the same division convert/etl-aifirst/SKILL.md Step 2 already
uses for the CUR-write decision itself.

SEQUENCES (only when a model draws from one; other reports are unchanged). A column drawn from a sequence reads `<schema>.<sequence>.NEXTVAL` in the model SQL. The
sequence is its own unit, so the draw is a dependency: a model deployed before its sequence exists
fails at run time. They are reported under `sequences` (`schema` is null for an unqualified draw), read
off the same bytes as the `source()` calls.

WHAT IT DOES NOT REPORT: `ref()` calls. This emitter names models after the source document's own
node ids (`remediation_brief.py` notes models are named like `int_m_5`), so a `ref()` between two
models of the SAME emitted project is intra-unit structure, not a dependency on another registered
code unit -- reporting it as one would put a unit's own sub-models into its `dependsOn` array.

Usage:  lineage.py <out-root> [report-path]
Exit:   0 wrote (or found nothing to write, which is a valid, reported state -- a project with no
          `source()` calls truly has no external dependencies)
        1 no emitted dbt project under <out-root> -- UNMEASURED, not "zero dependencies"
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dbt_sources  # noqa: E402
from gate_b import GateBError, find_project, parse_model  # noqa: E402
from source_sql import sequence_draws  # noqa: E402


def sequence_draw_pairs(sql_text: str) -> list[dict[str, str]]:
    """The `{"schema", "sequence"}` pairs a model draws from; see `source_sql.sequence_draws`."""
    return [{"schema": schema, "sequence": seq} for schema, seq in sequence_draws(sql_text)]


def declared_schemas(project_dir):
    """Map each source name to the schema our generated `models/sources.yml` declares for it.

    `emit_sources_yml.py` writes `schema:` only when the source document itself qualifies the
    table, so a declared schema is the document's fact, not a guess. A `sources.yml` the engine
    wrote (no SSC-AI-FIRST-GENERATED marker) is not read: its layout is not ours to parse. The file
    is read as YAML (dbt_sources), so a quoted scalar or a trailing comment means what dbt reads.
    """
    path = os.path.join(project_dir, "models", "sources.yml")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return {}
    if "SSC-AI-FIRST-GENERATED" not in text:
        return {}
    return {str(s["name"]): str(s["schema"]) for s in dbt_sources.load_sources(path) or ()
            if s.get("name") is not None and s.get("schema") is not None}


def collect_sources(project_dir):
    """Walk the emitted project's models/ and return the union of `source()` calls.

    Returns a sorted list of ``[schema, table]`` pairs plus, separately, the intra-project
    `ref()` names found, reported for visibility but not treated as dependencies. The schema is
    the one `sources.yml` declares for the source when it declares one (what dbt reads), else
    the `source()` name verbatim (dbt's own fallback). Nothing is resolved against a database.
    """
    declared = declared_schemas(project_dir)
    models_dir = os.path.join(project_dir, "models")
    sources = set()
    refs = set()
    per_model = {}
    for base, _dirs, files in sorted(os.walk(models_dir)):
        for f in sorted(files):
            if not f.endswith(".sql"):
                continue
            path = os.path.join(base, f)
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            facts = parse_model(text)
            model = os.path.splitext(f)[0]
            rel = os.path.relpath(path, project_dir)
            per_model[model] = {"sql_file": rel, "refs": facts["refs"], "sources": facts["sources"]}
            if draws := sequence_draw_pairs(text):
                per_model[model]["sequences"] = draws
            refs.update(facts["refs"])
            for s in facts["sources"]:
                name, table = s.split(".", 1)
                sources.add((declared.get(name, name), table))
    return sorted(sources), sorted(refs), per_model


def main(argv):
    if len(argv) not in (2, 3):
        print("usage: lineage.py <out-root> [report-path]", file=sys.stderr)
        return 1
    out_root = argv[1]
    report_path = argv[2] if len(argv) == 3 else os.path.join(
        out_root, "Reports", "AiFirstLineage", "lineage.json")

    try:
        project_dir, _others = find_project(out_root)
    except GateBError as exc:
        print("lineage        : UNMEASURED -- %s" % exc)
        return 1

    sources, intra_project_refs, per_model = collect_sources(project_dir)
    sequences = sorted({(d["schema"], d["sequence"]) for m in per_model.values() for d in m.get("sequences", [])},
                       key=lambda d: (d[0] or "", d[1]))
    report = {
        "project": os.path.relpath(project_dir, out_root),
        "sources": [{"schema": s, "table": t} for s, t in sources],
        "intra_project_refs": intra_project_refs,
        "models": per_model,
    }
    if sequences:
        report["sequences"] = [{"schema": s, "sequence": q} for s, q in sequences]
    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, sort_keys=True)
        fh.write("\n")

    sequence_note = f", {len(sequences)} sequence(s)" if sequences else ""
    print(f"lineage        : {len(sources)} external source(s){sequence_note} "
          f"across {len(per_model)} model(s) -> {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
