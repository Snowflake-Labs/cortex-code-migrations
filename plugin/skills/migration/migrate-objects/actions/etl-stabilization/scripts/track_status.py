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

"""Track ETL fixer session status across elements.

Essential commands (always used):
    python track_status.py init <scan.json>
    python track_status.py update <session_status.json> <element_name> --status <status> [--reason <reason>]
    python track_status.py batch-update <session_status.json> --updates-file <path>
    python track_status.py set-test-env <session_status.json> <database> <schema>
    python track_status.py init-roadmap <session_status.json> --phases-json '<json>'
    python track_status.py init-roadmap <session_status.json> --phases-file <path>
    python track_status.py start-phase <session_status.json> <phase_num>
    python track_status.py assign-phases <session_status.json> --phase <N> --elements <csv>  --strategy <strategy>
    python track_status.py assign-phases <session_status.json> --phase <N> --elements-file <path> --strategy <strategy>
    python track_status.py batch-assign-phases <session_status.json> --assignments-file <path>
    python track_status.py update-state <session_status.json> --current-phase <N> --phase-status <text> --next-action <text>
    python track_status.py complete-phase <session_status.json> <phase_num>
    python track_status.py validate-phase <session_status.json> <phase_num> [--list-test-files]

Situational commands (error recovery, dbt):
    python track_status.py add-phase <session_status.json> --phase <N> --name <name> --goal <goal> --scope <scope>
    python track_status.py add-decision <session_status.json> --phase <N> --decision <text>
    python track_status.py update-dbt <session_status.json> <project_name> --status <status> [--reason <reason>]
    python track_status.py init-dbt <session_status.json> <project_name> <dbt_project_path>
    python track_status.py assign-dbt-phase <session_status.json> --phase <N> --project <name>
    python track_status.py close-unit <session_status.json>
    python track_status.py update-dbt-node <session_status.json> <project_name> <node_name> --status <status> [--reason <reason>]
    python track_status.py check-complete <session_status.json>
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

# fcntl is POSIX-only. Importing it at module scope crashes Windows before
# any command runs (ModuleNotFoundError: No module named 'fcntl').
if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

from check_sync_leaks import check_file
from dispositions import dbt_residual, entry_class, primary_class
from path_resolver import (
    fix_log_path,
    phase_dir_candidates,
    planning_dir,
    report_path,
    resolve_phase_dir,
    roadmap_path,
    stabilization_root,
    tests_dir,
)

VALID_STATUSES = {"pending", "in_progress", "fixed", "skipped", "needs-user", "failed", "no-fix-needed", "orch-tested", "proc-tested", "test-passed", "test-failed", "auto-fixed-needs-review", "return-to-convert", "residual"}

TERMINAL_STATUSES = {
    "fixed", "test-passed", "test-failed", "no-fix-needed",
    "skipped", "needs-user", "auto-fixed-needs-review", "failed",
    "return-to-convert", "residual",
}

# "fixed" is deliberately excluded: it means a fix was applied but never
# (re-)validated by tests (fixed -> test-passed|test-failed is the expected next
# transition -- see reference/protocols/element-statuses.md). Treating it as
# completion-eligible would let close-unit/check-complete/generate_report.py claim a
# correctness result nobody actually checked. residual and return-to-convert are
# terminal but not in the completion-eligible list in element-statuses.md.
COMPLETION_ELIGIBLE_STATUSES = TERMINAL_STATUSES - {"needs-user", "test-failed", "failed", "fixed", "residual", "return-to-convert"}

VALID_SKIP_REASONS = {"disabled-in-source", "container-only", "file-io-noop", "dbt-dependency", "external-dependency"}

VALID_DBT_STATUSES = {"pending", "in_progress", "dbt-fixed", "dbt-failed", "dbt-tested", "skipped", "test-passed", "test-failed"}

# "unverified": the node compiled but its source-derived semantic tests could not be run
# (no warehouse available). Deliberately distinct from "fixed" -- a compile-only pass is not
# evidence of correctness. See dbt-fixer/SKILL.md Step 2.3.
VALID_DBT_NODE_STATUSES = {"pending", "passing", "fixed", "failed", "skipped", "test-passed", "test-failed", "unverified"}

VALID_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"in_progress", "fixed", "skipped", "needs-user", "failed", "no-fix-needed", "orch-tested", "proc-tested", "test-passed", "test-failed", "auto-fixed-needs-review", "return-to-convert", "residual"},
    "in_progress": {"fixed", "skipped", "needs-user", "failed", "no-fix-needed", "orch-tested", "proc-tested", "test-passed", "test-failed", "auto-fixed-needs-review", "return-to-convert", "residual"},
    "orch-tested": {"fixed", "failed", "needs-user", "no-fix-needed", "test-passed", "test-failed", "auto-fixed-needs-review", "in_progress", "residual"},
    "proc-tested": {"fixed", "failed", "needs-user", "no-fix-needed", "test-passed", "test-failed", "auto-fixed-needs-review", "in_progress", "residual"},
    "fixed": {"test-passed", "test-failed", "in_progress"},
    "test-passed": {"in_progress"},
    "test-failed": {"in_progress", "fixed", "needs-user", "residual"},
    "needs-user": {"in_progress", "fixed", "skipped", "auto-fixed-needs-review", "residual", "return-to-convert"},
    "auto-fixed-needs-review": {"in_progress", "test-passed", "test-failed", "needs-user", "residual"},
    "failed": {"in_progress", "fixed"},
    "skipped": {"in_progress"},
    "no-fix-needed": {"test-passed", "in_progress"},
    "residual": {"in_progress", "needs-user", "test-passed", "test-failed"},
    "return-to-convert": {"in_progress"},
}


def load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: dict) -> None:
    """Write JSON atomically: temp file + os.replace prevents corruption."""
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(
            dir=str(path.parent), suffix=".tmp", prefix=path.stem
        )
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, str(path))
    except BaseException:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise


@contextlib.contextmanager
def _locked(status_path: Path):
    """Exclusive lock around a session_status.json update.

    POSIX keeps fcntl.flock on the lock file. Windows has no fcntl module,
    so msvcrt.locking locks the first byte and blocks until that byte is free.
    """
    lock_path = status_path.with_suffix(status_path.suffix + ".lock")
    # "w" truncates. A Windows byte lock rejects truncate while held, so
    # open for update there and lock one byte instead of the whole file.
    mode = "a+b" if sys.platform == "win32" else "w"
    with open(lock_path, mode) as lf:
        if sys.platform == "win32":
            try:
                lf.seek(0)
                if lf.read(1) == b"":
                    lf.write(b"\0")
                    lf.flush()
            except OSError:
                pass
            lf.seek(0)
            msvcrt.locking(lf.fileno(), msvcrt.LK_LOCK, 1)
        else:
            fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if sys.platform == "win32":
                lf.seek(0)
                msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lf, fcntl.LOCK_UN)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_int(value: str, label: str) -> int:
    try:
        return int(value)
    except ValueError:
        print(f"Error: {label} must be an integer, got '{value}'", file=sys.stderr)
        sys.exit(1)


def _file_hash(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------
# Stage-0 prepass gate (SNOW-4572888)
# ---------------------------------------------------------------------------

def _prepass_receipt_path_for_scan(scan_path: Path) -> Path:
    return scan_path.parent / "prepass_receipt.json"


def _prepass_receipt_path_for_session(session: dict, status_path: Path) -> Path:
    unit = session.get("migration_object_path")
    if unit:
        return planning_dir(unit) / "prepass_receipt.json"
    # session under …/stabilization/tracking/session_status.json
    return status_path.parent.parent / "planning" / "prepass_receipt.json"


def require_prepass_receipt(
    receipt_path: Path,
    *,
    allow_no_prepass: bool = False,
    refuse_early_exit: bool = False,
) -> dict | None:
    """Require Stage-0 prepass_receipt.json before planning/execution commands.

    Returns the loaded receipt, or None when --allow-no-prepass skipped the check.
    """
    if allow_no_prepass:
        print(
            "Warning: --allow-no-prepass set; skipping Stage-0 receipt gate "
            f"(path={receipt_path})",
            file=sys.stderr,
        )
        return None
    if not receipt_path.is_file():
        print(
            "Error: Stage-0 prepass_receipt.json is required before this command.\n"
            f"  Missing: {receipt_path}\n"
            "  Run: uv run --project <etl-stabilization-skill-dir> "
            "python <etl-stabilization-skill-dir>/scripts/stabilize_prepass.py <UNIT>\n"
            "  Resume-only escape hatch: --allow-no-prepass",
            file=sys.stderr,
        )
        sys.exit(1)
    try:
        receipt = load_json(receipt_path)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Error: cannot read prepass receipt '{receipt_path}': {exc}", file=sys.stderr)
        sys.exit(1)
    if refuse_early_exit and receipt.get("early_exit") is True:
        print(
            "Error: prepass receipt has early_exit=true — no ROADMAP/agent phases.\n"
            "  Mark pending elements no-fix-needed and proceed to Final Validation / close.",
            file=sys.stderr,
        )
        sys.exit(1)
    return receipt


def _pop_allow_no_prepass(argv: list[str]) -> bool:
    if "--allow-no-prepass" in argv:
        argv.remove("--allow-no-prepass")
        return True
    return False


# ---------------------------------------------------------------------------

def _apply_prepass_dispositions(elements: list[dict], receipt: dict | None) -> None:
    """Seed element statuses from Stage-0 residual list (SNOW-4572885).

    Cleared work becomes no-fix-needed; only residual markers stay pending.
    Never overwrites terminal statuses other than pending.

    Gate-only receipts (hard-gate satisfied, no Stage-0 disposition) omit the
    ``residual`` key — leave statuses untouched so init behaves as before Wave-2
    residual seeding. Real Stage-0 receipts always include ``residual`` (possibly
    empty when everything was cleared).
    """
    if receipt is None:
        return
    if receipt.get("early_exit"):
        for el in elements:
            if el.get("status") == "pending":
                el["status"] = "no-fix-needed"
                el["prepass_disposition"] = "early_exit"
        return
    if "residual" not in receipt:
        return

    residual_entries = receipt.get("residual") or []
    residual_files = {
        str(e.get("file", "")).replace("\\", "/")
        for e in residual_entries
        if e.get("file")
    }
    residual_codes: set[str] = set()
    for e in residual_entries:
        for code in e.get("codes") or []:
            residual_codes.add(code)

    for el in elements:
        if el.get("status") != "pending":
            continue
        el_codes = {
            iss.get("code")
            for iss in el.get("initial_issues") or []
            if iss.get("code")
        }
        path = str(el.get("path") or "").replace("\\", "/")
        stmt = str(el.get("statement") or el.get("name") or "")
        matched_files: set[str] = set()
        if path and path in residual_files:
            matched_files.add(path)
        else:
            for rf in residual_files:
                stem = Path(rf).stem
                if stmt and (stmt in rf or stem == stmt or stem in stmt or stmt in stem):
                    matched_files.add(rf)
        overlap = el_codes & residual_codes
        if matched_files or overlap:
            el["status"] = "pending"
            el["prepass_disposition"] = "residual"
            if overlap:
                el["residual_codes"] = sorted(overlap)
            classes = {
                entry_class(e)
                for e in residual_entries
                if str(e.get("file", "")).replace("\\", "/") in matched_files
                or overlap & set(e.get("codes") or [])
            }
            if classes:
                el["residual_class"] = primary_class(classes)
                el["residual_classes"] = sorted(classes)
        else:
            el["status"] = "no-fix-needed"
            el["prepass_disposition"] = "cleared_by_stage0"


def _annotate_dbt_projects(dbt_projects: list[dict], receipt: dict, unit_path: Path) -> None:
    """Record Stage-0 residual markers on each dbt project. Status is never changed.

    A project can still need bootstrap work (profile, schema values) even with no
    residual markers, so this only labels. A receipt written before ``dbt_residual``
    existed is regrouped from its ``residual`` list, so an old receipt never makes
    a project with markers look clean.
    """

    def project_rel(proj: dict) -> str:
        try:
            return Path(proj["path"]).resolve().relative_to(unit_path.resolve()).as_posix()
        except (ValueError, OSError):
            return str(proj["path"]).replace("\\", "/")

    rels = {id(proj): project_rel(proj) for proj in dbt_projects}
    by_project = receipt.get("dbt_residual")
    if by_project is None:
        by_project = dbt_residual(receipt.get("residual") or [], list(rels.values()))
    for proj in dbt_projects:
        info = by_project.get(rels[id(proj)])
        if info:
            proj["prepass_disposition"] = "residual"
            proj["residual_markers"] = info["markers"]
            proj["residual_files"] = info["files"]
            proj["residual_codes"] = sorted(info["codes"])
            proj["residual_class"] = primary_class(info["classes"])
        else:
            proj["prepass_disposition"] = "no_residual_markers"


def cmd_init(scan_path: Path, *, allow_no_prepass: bool = False) -> None:
    receipt = require_prepass_receipt(
        _prepass_receipt_path_for_scan(scan_path),
        allow_no_prepass=allow_no_prepass,
    )
    scan = load_json(scan_path)

    elements: list[dict] = []
    for stmt in scan["statements"]:
        if stmt["elements"]:
            for el in stmt["elements"]:
                entry: dict = {
                    "name": el["name"],
                    "statement": stmt["name"],
                    "status": "pending",
                    "initial_issues": [
                        {"code": iss["code"], "description": iss.get("description", "")}
                        for iss in el.get("issues", [])
                    ],
                    "has_dbt_project": el.get("has_dbt_project", False),
                }
                entry["phase"] = None
                entry["test_strategy"] = None
                if el.get("linked_dbt_project"):
                    entry["linked_dbt_project"] = el["linked_dbt_project"]
                elements.append(entry)
        else:
            stmt_issues = [
                {"code": iss["code"], "description": iss.get("description", "")}
                for iss in stmt.get("issues", [])
            ]
            elements.append({
                "name": stmt["name"],
                "statement": stmt["name"],
                "status": "pending",
                "is_statement_level": True,
                "initial_issues": stmt_issues,
                "has_dbt_project": stmt.get("has_dbt_project", False),
                "phase": None,
                "test_strategy": None,
            })

    existing_names = {el["name"] for el in elements}
    for mp in scan.get("mapping_procs", []):
        mp_name = mp["name"]
        if mp_name in existing_names:
            continue
        elements.append({
            "name": mp_name,
            "statement": mp.get("proc_name") or mp_name,
            "status": "pending",
            "is_mapping_procedure": True,
            "path": mp.get("path"),
            "initial_issues": [
                {"code": code, "description": ""} for code in mp.get("ewi_codes", [])
            ],
            "has_dbt_project": False,
            "phase": None,
            "test_strategy": None,
        })
        existing_names.add(mp_name)

    _apply_prepass_dispositions(elements, receipt)

    dbt_projects = [
        {"name": p["name"], "path": p["path"], "status": "pending"}
        for p in scan.get("dbt_projects", [])
    ]
    if receipt is not None and receipt.get("early_exit"):
        for proj in dbt_projects:
            proj["status"] = "no-fix-needed"
            proj["prepass_disposition"] = "early_exit"
    elif receipt is not None and "residual" in receipt:
        _annotate_dbt_projects(dbt_projects, receipt, Path(scan["unit_path"]))

    orch_file = scan.get("orchestration_file")
    orch_hash = None
    if orch_file:
        orch_path = Path(orch_file)
        if orch_path.is_file():
            orch_hash = _file_hash(orch_path)

    source_file_path = scan.get("source_file_path")
    platform_id = scan.get("platform_id")
    if platform_id is None and "platform_id" not in scan:
        # Backward compat: old scan results created before multi-platform support
        platform_id = "ssis"

    ts = now_iso()
    session = {
        "migration_object": scan["unit_name"],
        "migration_object_path": scan["unit_path"],
        "orchestration_file": orch_file,
        "orchestration_file_hash": orch_hash,
        "source_file_path": source_file_path,
        "platform_id": platform_id,
        "started_at": ts,
        "last_updated": ts,
        "elements": elements,
        "dbt_projects": dbt_projects,
    }
    if "platform_selection" in scan:
        session["platform_selection"] = scan["platform_selection"]
    if "unsupported_brief_status" in scan:
        session["unsupported_brief_status"] = scan["unsupported_brief_status"]

    out_dir = scan_path.parent.parent / "tracking"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "session_status.json"
    save_json(out_path, session)
    print(f"Session initialized: {out_path}")
    mapping_proc_count = sum(1 for el in elements if el.get("is_mapping_procedure"))
    print(f"  Elements: {len(elements)}")
    if mapping_proc_count:
        print(f"  Mapping procedures: {mapping_proc_count}")
    if receipt is not None:
        cleared = sum(1 for el in elements if el.get("prepass_disposition") == "cleared_by_stage0")
        residual_n = sum(1 for el in elements if el.get("prepass_disposition") == "residual")
        early = sum(1 for el in elements if el.get("prepass_disposition") == "early_exit")
        print(
            f"  Prepass seed: residual={residual_n} cleared={cleared}"
            + (f" early_exit={early}" if early else "")
        )
        try:
            from timing import write_timing

            unit_path = Path(scan["unit_path"])
            write_timing(
                unit_path,
                "planning-init",
                wall_ms=0.0,
                markers_in=int(receipt.get("markers_in") or 0),
                markers_out=int(receipt.get("markers_out") or 0),
                agent_count=0,
                extra={
                    "residual_elements": residual_n,
                    "cleared_elements": cleared,
                    "early_exit": bool(receipt.get("early_exit")),
                },
            )
        except Exception as exc:  # noqa: BLE001 — telemetry must not fail init
            print(f"  Warning: planning-init timing not written: {exc}", file=sys.stderr)
    print(f"  dbt projects: {len(dbt_projects)}")


# ---------------------------------------------------------------------------
# update
# ---------------------------------------------------------------------------

def cmd_update(status_path: Path, element_name: str, status: str, reason: str | None) -> None:
    if status not in VALID_STATUSES:
        print(f"Error: invalid status '{status}'. Valid: {', '.join(sorted(VALID_STATUSES))}", file=sys.stderr)
        sys.exit(1)

    with _locked(status_path):
        session = load_json(status_path)
        found = None
        for el in session["elements"]:
            if el["name"] == element_name:
                found = el
                break

        if found is None:
            print(f"Error: element '{element_name}' not found", file=sys.stderr)
            sys.exit(1)

        current = found["status"]
        allowed = VALID_TRANSITIONS.get(current)
        if allowed and status not in allowed:
            print(f"Warning: unusual transition '{current}' -> '{status}' for '{element_name}'", file=sys.stderr)

        # Validate needs-user requires reason
        if status in ("return-to-convert", "residual") and reason is None:
            print(f"Error: '{status}' status requires --reason", file=sys.stderr)
            sys.exit(1)
        if status == "needs-user" and reason is None:
            print("Error: 'needs-user' status requires --reason documenting prior fix attempts", file=sys.stderr)
            sys.exit(1)

        # Validate skipped requires valid reason
        if status == "skipped":
            if reason is None:
                print("Error: 'skipped' status requires --reason. Valid: " + ", ".join(sorted(VALID_SKIP_REASONS)), file=sys.stderr)
                sys.exit(1)
            if reason not in VALID_SKIP_REASONS:
                print(f"Error: invalid skip reason '{reason}'. Valid skip reasons: " + ", ".join(sorted(VALID_SKIP_REASONS)), file=sys.stderr)
                sys.exit(1)

        found["status"] = status
        if reason is not None:
            found["reason"] = reason
        elif "reason" in found and status not in ("skipped", "failed", "needs-user", "test-failed", "orch-tested", "return-to-convert", "residual"):
            del found["reason"]

        session["last_updated"] = now_iso()
        save_json(status_path, session)
        _refresh_state_md(session, status_path)
    print(f"Updated '{element_name}' -> {status}")


# ---------------------------------------------------------------------------
# batch-update  (performance-improvement-proposal)
# ---------------------------------------------------------------------------

def cmd_batch_update(status_path: Path, updates: list[dict]) -> None:
    """Apply many element status updates under one lock / one STATE rewrite.

    updates: list of {"name": str, "status": str, "reason": str | None}
    """
    if not updates:
        print("No updates")
        return

    with _locked(status_path):
        session = load_json(status_path)
        by_name = {el["name"]: el for el in session["elements"]}
        applied = 0
        for item in updates:
            element_name = item["name"]
            status = item["status"]
            reason = item.get("reason")
            if status not in VALID_STATUSES:
                print(f"Error: invalid status '{status}' for '{element_name}'", file=sys.stderr)
                sys.exit(1)
            found = by_name.get(element_name)
            if found is None:
                print(f"Error: element '{element_name}' not found", file=sys.stderr)
                sys.exit(1)
            current = found["status"]
            allowed = VALID_TRANSITIONS.get(current)
            if allowed and status not in allowed:
                print(f"Warning: unusual transition '{current}' -> '{status}' for '{element_name}'", file=sys.stderr)
            if status in ("return-to-convert", "residual") and reason is None:
                print(f"Error: '{status}' status requires --reason", file=sys.stderr)
                sys.exit(1)
            if status == "needs-user" and reason is None:
                print("Error: 'needs-user' status requires --reason documenting prior fix attempts", file=sys.stderr)
                sys.exit(1)
            if status == "skipped":
                if reason is None:
                    print("Error: 'skipped' status requires --reason. Valid: " + ", ".join(sorted(VALID_SKIP_REASONS)), file=sys.stderr)
                    sys.exit(1)
                if reason not in VALID_SKIP_REASONS:
                    print(f"Error: invalid skip reason '{reason}'. Valid skip reasons: " + ", ".join(sorted(VALID_SKIP_REASONS)), file=sys.stderr)
                    sys.exit(1)
            found["status"] = status
            if reason is not None:
                found["reason"] = reason
            elif "reason" in found and status not in ("skipped", "failed", "needs-user", "test-failed", "orch-tested", "return-to-convert", "residual"):
                del found["reason"]
            applied += 1
        session["last_updated"] = now_iso()
        save_json(status_path, session)
        _refresh_state_md(session, status_path)
    print(f"Batch-updated {applied} element(s)")



# ---------------------------------------------------------------------------
# set-test-env
# ---------------------------------------------------------------------------

def cmd_set_test_env(status_path: Path, database: str, schema: str) -> None:
    session = load_json(status_path)
    session["test_environment"] = {
        "database": database,
        "schema": schema,
    }
    session["last_updated"] = now_iso()
    save_json(status_path, session)
    print(f"Test environment set: {database}.{schema}")


# ---------------------------------------------------------------------------
# init-roadmap
# ---------------------------------------------------------------------------

def cmd_init_roadmap(
    status_path: Path,
    phases_json: str,
    *,
    allow_no_prepass: bool = False,
) -> None:
    session = load_json(status_path)
    require_prepass_receipt(
        _prepass_receipt_path_for_session(session, status_path),
        allow_no_prepass=allow_no_prepass,
        refuse_early_exit=True,
    )
    if "roadmap" in session:
        print("Error: roadmap already exists in session. Use complete-phase or add-decision to update.", file=sys.stderr)
        sys.exit(1)

    phases = json.loads(phases_json)
    roadmap_phases = []
    for p in phases:
        phase_data = {
            "phase": p["phase"],
            "name": p["name"],
            "goal": p["goal"],
            "scope": p["scope"],
            "status": "pending",
            "decisions": [],
            "parallel_safe": p.get("parallel_safe", False),
            "depends_on": p.get("depends_on", []),
        }
        roadmap_phases.append(phase_data)

    session["roadmap"] = {
        "phases": roadmap_phases,
        "created_at": now_iso(),
    }
    session["last_updated"] = now_iso()
    save_json(status_path, session)

    print(f"Roadmap initialized with {len(roadmap_phases)} phases")


# ---------------------------------------------------------------------------
# complete-phase
# ---------------------------------------------------------------------------

def _phase_has_rglob(pkg_path: str, phase_num: int, pattern: str) -> bool:
    return any(
        path.is_dir() and any(path.rglob(pattern))
        for path in phase_dir_candidates(pkg_path, phase_num)
    )


def _validate_orch_artifacts(session: dict, phase_num: int, pkg_path: str) -> list[str]:
    """Return a list of validation errors for an orchestration phase.

    Batch-agent filenames (`baseline_batch_*.md`, `batch_*.md`,
    `learnings_batch_*.md`, `apply_report.md`) are one valid layout, not a
    required one: a main-session run writes `tracking/fix-log.md` instead.
    Phase dirs may be `phase-{N}` or `phase_{N}`.
    """
    errors: list[str] = []

    if pkg_path:
        has_batch_layout = (
            _phase_has_rglob(pkg_path, phase_num, "baseline_batch_*.md")
            or _phase_has_rglob(pkg_path, phase_num, "batch_*.md")
            or _phase_has_rglob(pkg_path, phase_num, "learnings_batch_*.md")
            or _phase_has_rglob(pkg_path, phase_num, "apply_report.md")
        )
        has_fix_log = fix_log_path(pkg_path).is_file()
        if not has_batch_layout and not has_fix_log:
            phase_directory = resolve_phase_dir(pkg_path, phase_num)
            errors.append(
                f"Missing phase artifacts: no batch reports under {phase_directory} "
                f"and {fix_log_path(pkg_path)} not found"
            )
    else:
        errors.append("Missing artifact: migration_object_path not set in session; cannot locate phase artifacts")

    phase_elements = [el for el in session["elements"] if el.get("phase") == phase_num]
    non_terminal = [el["name"] for el in phase_elements if el["status"] not in TERMINAL_STATUSES]
    if non_terminal:
        errors.append(
            f"Elements not in terminal status ({', '.join(non_terminal)}): "
            f"all elements must be resolved before completing phase"
        )

    return errors


def _dbt_project_dir(session: dict, pkg_path: str, project: str) -> Path | None:
    """Resolve a dbt project directory from session `dbt_projects[].path`."""
    rel = None
    for proj in session.get("dbt_projects", []):
        if proj.get("name") == project:
            rel = proj.get("path")
            break
    if not rel:
        rel = project
    path = Path(rel)
    if path.is_absolute():
        return path
    if pkg_path:
        return Path(pkg_path) / rel
    return None


def _top_level_yaml_scalar(text: str, key: str) -> str | None:
    prefix = f"{key}:"
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        if indent != 0:
            continue
        content = line.strip()
        if content.startswith(prefix):
            value = content[len(prefix):].strip().strip("'\"")
            return value or None
    return None


def _first_level_yaml_mapping_keys(text: str, section: str) -> list[str]:
    keys: list[str] = []
    in_section = False
    child_indent: int | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        content = line.strip()
        if indent == 0:
            in_section = content == f"{section}:" or content.startswith(f"{section}:")
            child_indent = None
            continue
        if not in_section:
            continue
        if child_indent is None:
            child_indent = indent
        if indent < child_indent:
            in_section = False
            continue
        if indent != child_indent:
            continue
        if ":" not in content:
            continue
        key = content.split(":", 1)[0].strip().strip("'\"")
        if not key or key.startswith("+"):
            continue
        keys.append(key)
    return keys


def _check_dbt_project_yml_sanity(project_path: Path) -> list[str]:
    """Structural sanity checks independent of placeholder-scanning (scan_unit.py's job).

    Catches a specific, deterministic class of incomplete-bootstrap bug: the `models:`
    block's key must match the project's own `name:` — if not, +materialized config
    for the real project silently never applies to any model.
    """
    errors: list[str] = []
    dbt_project_yml = project_path / "dbt_project.yml"
    if not dbt_project_yml.is_file():
        return errors
    try:
        text = dbt_project_yml.read_text(encoding="utf-8")
    except OSError:
        return errors
    name = _top_level_yaml_scalar(text, "name")
    models_keys = _first_level_yaml_mapping_keys(text, "models")
    if name and models_keys and name not in models_keys:
        errors.append(
            f"{dbt_project_yml}: models: key(s) {models_keys} do not match name: '{name}' "
            f"— placeholder rename incomplete (expected a 'models: {name}:' block)"
        )
    return errors


def _dbt_project_yml_sanity_errors(session: dict, phase_num: int, pkg_path: str) -> list[str]:
    dbt_nodes = session.get("dbt_nodes", [])
    projects = sorted({
        node.get("project")
        for node in dbt_nodes
        if node.get("phase") == phase_num and node.get("project")
    })
    errors: list[str] = []
    for project in projects:
        project_dir = _dbt_project_dir(session, pkg_path, project)
        if project_dir:
            errors.extend(_check_dbt_project_yml_sanity(project_dir))
    return errors


def _validate_dbt_artifacts(session: dict, phase_num: int, pkg_path: str) -> list[str]:
    """Return a list of validation errors for a dbt phase.

    Checks per dbt project assigned to this phase:
    - stabilization/tests/dbt/{PROJECT}/seeds/ has at least 1 .csv
    - stabilization/tests/dbt/{PROJECT}/tests/ has at least 1 .sql
    - stabilization/tests/dbt/{PROJECT}/test_report.md exists
    - dbt_learnings_{project}.md exists in phase dir
    - All dbt nodes assigned to this phase have terminal status
    - dbt_project.yml `models:` top-level key matches `name:` (incomplete bootstrap)
    """
    errors: list[str] = []

    dbt_nodes = session.get("dbt_nodes", [])
    projects = {node.get("project") for node in dbt_nodes if node.get("phase") == phase_num and node.get("project")}

    if not projects:
        errors.append(f"No dbt projects found assigned to phase {phase_num}")
        return errors

    for project in sorted(projects):
        if pkg_path:
            stab_tests_dir = tests_dir(pkg_path)
            seeds_directory = stab_tests_dir / "dbt" / project / "seeds"
            tests_directory = stab_tests_dir / "dbt" / project / "tests"
            report_file = stab_tests_dir / "dbt" / project / "test_report.md"
            learnings_name = f"dbt_learnings_{project}.md"
            learnings_file = next(
                (
                    candidate / learnings_name
                    for candidate in phase_dir_candidates(pkg_path, phase_num)
                    if (candidate / learnings_name).is_file()
                ),
                resolve_phase_dir(pkg_path, phase_num) / learnings_name,
            )

            if not seeds_directory.is_dir() or not any(seeds_directory.glob("*.csv")):
                errors.append(f"Missing dbt artifact: {seeds_directory} has no .csv seed files")
            if not tests_directory.is_dir() or not any(tests_directory.glob("*.sql")):
                errors.append(f"Missing dbt artifact: {tests_directory} has no .sql test files")
            if not report_file.is_file():
                errors.append(f"Missing dbt artifact: {report_file} not found")
            if not learnings_file.is_file() and not fix_log_path(pkg_path).is_file():
                errors.append(f"Missing dbt artifact: {learnings_file} not found")
            project_dir = _dbt_project_dir(session, pkg_path, project)
            if project_dir:
                errors.extend(_check_dbt_project_yml_sanity(project_dir))
        else:
            errors.append("Missing artifact: migration_object_path not set in session; cannot locate dbt test artifacts")

    node_terminal_statuses = TERMINAL_STATUSES | {"passing", "unverified"}
    non_terminal_nodes = [
        node["name"]
        for node in dbt_nodes
        if node.get("phase") == phase_num and node.get("status") not in node_terminal_statuses
    ]
    if non_terminal_nodes:
        errors.append(
            f"dbt nodes not in terminal status ({', '.join(non_terminal_nodes)}): "
            f"all dbt nodes must be resolved before completing phase"
        )

    return errors


def _validate_dataflow_proc_artifacts(session: dict, phase_num: int, pkg_path: str) -> list[str]:
    """Return a list of validation errors for a dataflow-proc (Snowflake Scripting) phase.

    A converted mapping procedure assigned to this phase is tracked as an element.
    Checks per procedure:
    - stabilization/tests/proc/{PROC}/test_report.md exists
    - All procedures assigned to this phase have terminal status
    """
    errors: list[str] = []

    phase_elements = [el for el in session["elements"] if el.get("phase") == phase_num]
    if not phase_elements:
        errors.append(f"No mapping procedures found assigned to phase {phase_num}")
        return errors

    if pkg_path:
        stab_tests_dir = tests_dir(pkg_path)
        for el in phase_elements:
            report_file = stab_tests_dir / "proc" / el["name"] / "test_report.md"
            if not report_file.is_file():
                errors.append(f"Missing proc artifact: {report_file} not found")
    else:
        errors.append("Missing artifact: migration_object_path not set in session; cannot locate proc test artifacts")

    non_terminal = [el["name"] for el in phase_elements if el["status"] not in TERMINAL_STATUSES]
    if non_terminal:
        errors.append(
            f"Mapping procedures not in terminal status ({', '.join(non_terminal)}): "
            f"all procedures must be resolved before completing phase"
        )

    return errors


_ROADMAP_PHASE_HEADER_RE = re.compile(r"^##\s+Phase\s+(\d+)\b")
_ROADMAP_CHECKBOX_RE = re.compile(r"^-\s+\[([ xX])\]")


def _roadmap_phase_checkbox_counts(roadmap_text: str) -> dict[int, tuple[int, int]]:
    """Parse `## Phase N` sections of ROADMAP.md into {phase_num: (checked, total)}.

    SNOW-4221307: the ledger (`session_status.json` + on-disk artifacts), not these
    checkboxes, is the resume source of truth -- the checkboxes are a human-readable
    mirror of it. This is the other half: final validation fails loudly when the two
    disagree, instead of either side being silently trusted.
    """
    counts: dict[int, tuple[int, int]] = {}
    current_phase: int | None = None
    checked = total = 0

    def _flush() -> None:
        if current_phase is not None:
            prev_checked, prev_total = counts.get(current_phase, (0, 0))
            counts[current_phase] = (prev_checked + checked, prev_total + total)

    for raw in roadmap_text.splitlines():
        line = raw.strip()
        header = _ROADMAP_PHASE_HEADER_RE.match(line)
        if header:
            _flush()
            current_phase = int(header.group(1))
            checked = total = 0
            continue
        box = _ROADMAP_CHECKBOX_RE.match(line)
        if box and current_phase is not None:
            total += 1
            if box.group(1).lower() == "x":
                checked += 1
    _flush()
    return counts


def _roadmap_checkbox_errors(session: dict, pkg_path: str) -> list[str]:
    """Flag a completed-in-ledger phase whose ROADMAP.md steps are not all checked."""
    if not pkg_path:
        return []
    roadmap_file = roadmap_path(pkg_path)
    if not roadmap_file.is_file():
        return []
    counts = _roadmap_phase_checkbox_counts(roadmap_file.read_text(encoding="utf-8", errors="replace"))
    errors: list[str] = []
    for phase in session.get("roadmap", {}).get("phases", []):
        if phase.get("status") != "completed":
            continue
        checked, total = counts.get(phase["phase"], (0, 0))
        if total and checked < total:
            errors.append(
                f"ROADMAP checkbox state disagrees with ledger: Phase {phase['phase']} is marked "
                f"completed in session_status.json but {total - checked} of {total} step "
                f"checkbox(es) in ROADMAP.md are still unchecked"
            )
    return errors


# ---------------------------------------------------------------------------
# fix-log.md validation -- SNOW-4221308
# ---------------------------------------------------------------------------

VALID_FIX_LOG_CLASSIFICATIONS = {
    "engine-defect", "conversion-improvement", "intentional-decline", "context-dependent",
}

# A fix-log entry whose SQL actually changed must carry this machine-readable marker
# (see reference/templates/fix-log-format.md) -- the markdown table around it is for
# humans; this is the one line a validator can parse without a markdown table parser.
_FIX_LOG_ENTRY_RE = re.compile(r"<!--\s*fix-log-entry:\s*(.*?)\s*-->")
_FIX_LOG_FIELD_RE = re.compile(r'(\w+)=("[^"]*"|\S+)')


def _parse_fix_log_entries(text: str) -> list[dict]:
    entries: list[dict] = []
    for m in _FIX_LOG_ENTRY_RE.finditer(text):
        fields: dict = {}
        for fm in _FIX_LOG_FIELD_RE.finditer(m.group(1)):
            fields[fm.group(1)] = fm.group(2).strip('"')
        entries.append(fields)
    return entries


# Statuses that mean the element's SQL was actually touched by a fix -- these are the
# ones a fix-log entry is required for. `no-fix-needed`/`skipped` never changed SQL,
# so they are not held to this bar.
_FIX_LOG_REQUIRED_STATUSES = {"fixed", "test-passed", "auto-fixed-needs-review"}


def _fix_log_errors(session: dict, pkg_path: str) -> list[str]:
    """Require a valid fix-log.md entry for every element whose SQL changed.

    "Valid" means: a file anchor, a classification in VALID_FIX_LOG_CLASSIFICATIONS,
    and a numeric assertion count. Also used by close-unit (SNOW-4221313).
    """
    if not pkg_path:
        return []
    changed_elements = [
        el["name"] for el in session.get("elements", [])
        if el.get("status") in _FIX_LOG_REQUIRED_STATUSES
    ]
    if not changed_elements:
        return []

    log_file = fix_log_path(pkg_path)
    entries_by_element: dict[str, list[dict]] = {}
    if log_file.is_file():
        for entry in _parse_fix_log_entries(log_file.read_text(encoding="utf-8", errors="replace")):
            name = entry.get("element")
            if name:
                entries_by_element.setdefault(name, []).append(entry)

    errors: list[str] = []
    for name in changed_elements:
        records = entries_by_element.get(name)
        if not records:
            errors.append(
                f"Fix log: element '{name}' changed SQL but has no entry in {log_file} "
                f"-- see reference/templates/fix-log-format.md"
            )
            continue
        for rec in records:
            if not rec.get("file"):
                errors.append(f"Fix log: entry for '{name}' is missing a file anchor")
            classification = rec.get("classification")
            if classification not in VALID_FIX_LOG_CLASSIFICATIONS:
                errors.append(
                    f"Fix log: entry for '{name}' has unknown classification "
                    f"'{classification}' (valid: {', '.join(sorted(VALID_FIX_LOG_CLASSIFICATIONS))})"
                )
            if not (rec.get("assertions") or "").isdigit():
                errors.append(f"Fix log: entry for '{name}' is missing a numeric assertion count")
    return errors


def _phase_scope(session: dict, phase_num: int) -> str:
    phases = session.get("roadmap", {}).get("phases", [])
    phase_data = next((p for p in phases if p["phase"] == phase_num), None)
    explicit_scope = (phase_data or {}).get("scope")
    if explicit_scope:
        return explicit_scope

    if any(node.get("phase") == phase_num for node in session.get("dbt_nodes", [])):
        return "dbt"

    return "orchestration"


def _validate_phase_artifacts(session: dict, phase_num: int) -> list[str]:
    """Return validation errors for a phase based on its scope.

    Dispatches to the appropriate validator:
    - orchestration (default) → _validate_orch_artifacts
    - dbt → _validate_dbt_artifacts
    - dataflow-proc → _validate_dataflow_proc_artifacts
    - final-validation → checks all elements terminal + artifacts/report.html
    """
    scope = _phase_scope(session, phase_num)
    pkg_path = session.get("migration_object_path", "")

    if scope == "dbt":
        return _validate_dbt_artifacts(session, phase_num, pkg_path)

    if scope == "dataflow-proc":
        return _validate_dataflow_proc_artifacts(session, phase_num, pkg_path)

    if scope in ("final-validation", "validation"):
        errors: list[str] = []
        unresolved = [
            el["name"] for el in session["elements"]
            if el["status"] not in COMPLETION_ELIGIBLE_STATUSES
        ]
        if unresolved:
            errors.append(
                f"Elements not resolved ({', '.join(unresolved)}): final-validation requires every "
                f"element to reach a completion-eligible status -- needs-user/test-failed/failed must "
                f"be answered or re-fixed first, not just left terminal"
            )
        if pkg_path:
            report = report_path(pkg_path)
            if not report.is_file():
                errors.append(f"Missing artifact: {report} not found")
        else:
            errors.append("Missing artifact: migration_object_path not set; cannot locate report.html")
        errors.extend(_roadmap_checkbox_errors(session, pkg_path))
        errors.extend(_fix_log_errors(session, pkg_path))
        return errors

    # Default: orchestration
    return _validate_orch_artifacts(session, phase_num, pkg_path)


def _phase_sql_files(session: dict, phase_num: int, pkg_path: str, scope: str) -> list[Path]:
    """SQL files this phase wrote to, for the sync-back leak gate.

    Orchestration phases share one file; dataflow-proc phases are one file per
    assigned mapping-procedure element (`el["path"]`, recorded by `init` -- see
    SNOW-4221299). Other scopes don't write SQL back and are not gated.
    """
    if not pkg_path:
        return []
    if scope == "orchestration":
        orch_file = session.get("orchestration_file")
        return [Path(orch_file)] if orch_file else []
    if scope == "dataflow-proc":
        unit_root = Path(pkg_path)
        return [
            unit_root / el["path"]
            for el in session["elements"]
            if el.get("phase") == phase_num and el.get("path")
        ]
    return []


def _leak_gate_errors(session: dict, phase_num: int, pkg_path: str) -> list[str]:
    """Run the sync-back leak gate on this phase's SQL files.

    SQL-touching scopes fail closed. A dataflow-proc phase whose elements have no
    recorded path, an orchestration phase with no file, and a phase with no stored
    test schema cannot complete: there is nothing to prove the test schema stayed
    out of the synced SQL.
    """
    scope = _phase_scope(session, phase_num)
    if scope not in ("orchestration", "dataflow-proc"):
        return []

    files = _phase_sql_files(session, phase_num, pkg_path, scope)
    if scope == "dataflow-proc":
        unnamed = [
            el.get("name") or "unnamed"
            for el in session.get("elements", [])
            if el.get("phase") == phase_num and not el.get("path")
        ]
        if unnamed or not files:
            shown = ", ".join(unnamed) if unnamed else "none recorded"
            return [
                f"Leak gate: dataflow-proc phase {phase_num} has no SQL path to scan "
                f"({shown}). A mapping-procedure phase cannot complete until each "
                f"procedure's path is recorded."
            ]
    elif not files:
        return [
            f"Leak gate: orchestration phase {phase_num} has no orchestration file to scan"
        ]

    test_env = session.get("test_environment")
    if test_env is None:
        return [
            "Leak gate: test_environment is not set -- run set-test-env before completing "
            "a phase that touches SQL"
        ]

    schema = (test_env.get("schema") or "").strip()
    database = (test_env.get("database") or "").strip()
    if not schema or schema.strip('"').upper() == "PUBLIC":
        reason = "empty" if not schema else "'PUBLIC'"
        return [
            f"Leak gate: test_environment.schema is {reason} -- run set-test-env with an "
            f"isolated test schema before completing a phase that touches SQL"
        ]

    errors: list[str] = []
    for f in files:
        if not f.is_file():
            errors.append(f"Leak gate: {f} is not a file -- cannot scan it")
            continue
        for line_no, token in check_file(f, database, schema):
            errors.append(
                f"Leak gate: {f}:{line_no} matched '{token}' -- remove the test-environment "
                f"value from the synced file before completing this phase"
            )
    return errors

def _leak_gate_errors_all_phases(session: dict, pkg_path: str) -> list[str]:
    """Leak-gate every phase's SQL at once -- used by close-unit, which has no
    single "current phase" to scope to the way complete-phase does."""
    phases = session.get("roadmap", {}).get("phases", [])
    if not phases:
        if not session.get("orchestration_file"):
            return []
        faux = dict(session)
        faux["roadmap"] = {"phases": [{"phase": 0, "scope": "orchestration"}]}
        return _leak_gate_errors(faux, 0, pkg_path)
    errors: list[str] = []
    seen: set[str] = set()
    for phase in phases:
        for err in _leak_gate_errors(session, phase["phase"], pkg_path):
            if err not in seen:
                seen.add(err)
                errors.append(err)
    return errors

def cmd_complete_phase(status_path: Path, phase_num: int) -> None:
    session = load_json(status_path)
    if "roadmap" not in session:
        print("Error: no roadmap in session. Run init-roadmap first.", file=sys.stderr)
        sys.exit(1)

    found = None
    for phase in session["roadmap"]["phases"]:
        if phase["phase"] == phase_num:
            found = phase
            break

    if found is None:
        print(f"Error: phase {phase_num} not found in roadmap", file=sys.stderr)
        sys.exit(1)

    if found["status"] == "completed":
        print(f"Error: phase {phase_num} is already completed", file=sys.stderr)
        sys.exit(1)

    pkg_path = session.get("migration_object_path", "")
    errors = _validate_phase_artifacts(session, phase_num) + _leak_gate_errors(session, phase_num, pkg_path)
    if errors:
        for err in errors:
            print(f"Error: {err}", file=sys.stderr)
        sys.exit(1)

    found["status"] = "completed"
    found["completed_at"] = now_iso()
    session["last_updated"] = now_iso()
    save_json(status_path, session)

    print(f"Phase {phase_num} marked as completed")


# ---------------------------------------------------------------------------
# start-phase
# ---------------------------------------------------------------------------

def cmd_start_phase(
    status_path: Path,
    phase_num: int,
    *,
    allow_no_prepass: bool = False,
) -> None:
    session = load_json(status_path)
    require_prepass_receipt(
        _prepass_receipt_path_for_session(session, status_path),
        allow_no_prepass=allow_no_prepass,
        refuse_early_exit=True,
    )
    if "roadmap" not in session:
        print("Error: no roadmap in session. Run init-roadmap first.", file=sys.stderr)
        sys.exit(1)

    found = None
    for phase in session["roadmap"]["phases"]:
        if phase["phase"] == phase_num:
            found = phase
            break

    if found is None:
        print(f"Error: phase {phase_num} not found in roadmap", file=sys.stderr)
        sys.exit(1)

    found["started_at"] = now_iso()
    found["status"] = "in_progress"
    session["last_updated"] = now_iso()
    save_json(status_path, session)
    print(f"Phase {phase_num} started")


# ---------------------------------------------------------------------------
# update-state
# ---------------------------------------------------------------------------

def _normalize_phase_status(phase_status: str) -> str:
    """Collapse free-form phase-status text to the canonical STATE.md vocabulary.

    SNOW-4221307: STATE.md's `Status:` line previously echoed whatever free text a
    caller passed ("Ready to execute", "Phase 1 completed", "complete", ...). Narrow
    it to `ready | in_progress | complete` so a resuming agent can branch on it
    without re-parsing prose.
    """
    text = phase_status.strip().lower()
    words = set(re.findall(r"[a-z]+", text))
    if words & {"not"} and (words & {"complete", "completed", "ready", "finished"}):
        return "in_progress"
    if words & {"complete", "completed", "finished"}:
        return "complete"
    if "ready" in words:
        return "ready"
    return "in_progress"


# Counts toward the progress percent: assertions actually ran and passed
# (`test-passed`), or there was genuinely nothing to assert (`no-fix-needed`,
# `skipped`). `fixed` is deliberately excluded -- it means a fix was applied and
# is awaiting post-apply validation (`fixed -> test-passed|test-failed`), not that
# assertions passed. See SNOW-4221307 and NOTES.md.
STATE_PROGRESS_STATUSES = {"test-passed", "no-fix-needed", "skipped"}


def _progress_percent(session: dict) -> int:
    """The STATE.md progress-bar percentage, recomputed live from `elements`.

    Shared by `_generate_state_md` and `check-complete` so the two can never disagree
    on what "100%" means.
    """
    total_elements = len(session.get("elements", []))
    if total_elements == 0:
        return 0
    completed_count = sum(1 for el in session["elements"] if el["status"] in STATE_PROGRESS_STATUSES)
    return int(completed_count / total_elements * 100)


def _generate_state_md(session: dict, current_phase: int, phase_status: str, next_action: str) -> str:
    roadmap = session.get("roadmap", {})
    phases = roadmap.get("phases", [])
    total_phases = len(phases)
    current_phase_name = ""
    for p in phases:
        if p["phase"] == current_phase:
            current_phase_name = p["name"]
            break

    total_elements = len(session["elements"])
    pct = _progress_percent(session)
    filled = pct // 10
    bar = "\u2588" * filled + "\u2591" * (10 - filled)

    ewi_count = sum(1 for el in session["elements"] if el.get("initial_issues"))
    clean_count = total_elements - ewi_count
    dbt_count = len(session.get("dbt_projects", []))

    decisions = []
    for p in phases:
        for d in p.get("decisions", []):
            decisions.append(f"- Phase {p['phase']}: {d}")

    blockers = session.get("blockers", [])

    normalized_status = _normalize_phase_status(phase_status)
    status_line = (
        f"Status: {normalized_status}"
        if normalized_status == phase_status.strip().lower()
        else f"Status: {normalized_status} ({phase_status})"
    )

    lines = [
        f"# State: {session['migration_object']}",
        "",
        "## Current Position",
        f"Phase: {current_phase} of {total_phases} ({current_phase_name})",
        status_line,
        f"Last activity: {session['last_updated'][:10]}",
        "",
        f"Progress: [{bar}] {pct}%",
        "",
        "## Migration Unit",
        f"{total_elements} elements ({ewi_count} EWI, {clean_count} clean) | {dbt_count} dbt projects",
        "",
        "## Decisions",
    ]
    if decisions:
        lines.extend(decisions)
    else:
        lines.append("(none yet)")
    lines.append("")
    lines.append("## Blockers")
    if blockers:
        for b in blockers:
            lines.append(f"- {b}")
    else:
        lines.append("(none)")
    lines.append("")
    lines.append("## Session Continuity")
    lines.append(f"Last session: {now_iso()[:19]}")
    lines.append(f"Next action: {next_action}")
    lines.append("")

    return "\n".join(lines)


def _write_state_md(session: dict, status_path: Path, current_phase: int, phase_status: str, next_action: str) -> Path:
    """Record the (phase, status, next-action) that produced STATE.md and write it.

    `state_meta` is the only place that triple is remembered, so a later element/dbt-node
    update (`_refresh_state_md`) can regenerate the progress bar without guessing a phase
    or next action of its own.
    """
    session["state_meta"] = {
        "current_phase": current_phase,
        "phase_status": phase_status,
        "next_action": next_action,
    }
    state_md = _generate_state_md(session, current_phase, phase_status, next_action)
    state_path = status_path.parent / "STATE.md"
    state_path.write_text(state_md, encoding="utf-8")
    return state_path


def _refresh_state_md(session: dict, status_path: Path) -> None:
    """Regenerate STATE.md's progress bar after an element or dbt-node status write.

    No-op before the first `update-state` call -- `state_meta` (and STATE.md itself)
    does not exist yet during planning, and there is no phase/next-action to preserve.
    SNOW-4221307: previously only `update-state` ever touched STATE.md, so it went
    stale the moment any element changed status mid-phase.
    """
    meta = session.get("state_meta")
    if not meta:
        return
    _write_state_md(session, status_path, meta["current_phase"], meta["phase_status"], meta["next_action"])

def cmd_update_state(status_path: Path, current_phase: int, phase_status: str, next_action: str) -> None:
    with _locked(status_path):
        session = load_json(status_path)
        if "roadmap" not in session:
            print("Error: no roadmap in session. Run init-roadmap first.", file=sys.stderr)
            sys.exit(1)
        session["last_updated"] = now_iso()
        if "planning_completed_at" not in session:
            session["planning_completed_at"] = now_iso()
        state_path = _write_state_md(session, status_path, current_phase, phase_status, next_action)
        save_json(status_path, session)

    print(f"STATE.md generated: {state_path}")


# ---------------------------------------------------------------------------
# add-phase
# ---------------------------------------------------------------------------

def cmd_add_phase(status_path: Path, phase_num: int, name: str, goal: str, scope: str,
                   parallel_safe: bool = False, depends_on: list[int] | None = None) -> None:
    session = load_json(status_path)
    if "roadmap" not in session:
        print("Error: no roadmap in session. Run init-roadmap first.", file=sys.stderr)
        sys.exit(1)

    for phase in session["roadmap"]["phases"]:
        if phase["phase"] == phase_num:
            print(f"Error: phase {phase_num} already exists in roadmap", file=sys.stderr)
            sys.exit(1)

    session["roadmap"]["phases"].append({
        "phase": phase_num,
        "name": name,
        "goal": goal,
        "scope": scope,
        "status": "pending",
        "decisions": [],
        "parallel_safe": parallel_safe,
        "depends_on": depends_on or [],
    })
    session["roadmap"]["phases"].sort(key=lambda p: p["phase"])

    session["last_updated"] = now_iso()
    save_json(status_path, session)

    print(f"Phase {phase_num} ({name}) added to roadmap")


# ---------------------------------------------------------------------------
# add-decision
# ---------------------------------------------------------------------------

def cmd_add_decision(status_path: Path, phase_num: int, decision: str) -> None:
    session = load_json(status_path)
    if "roadmap" not in session:
        print("Error: no roadmap in session. Run init-roadmap first.", file=sys.stderr)
        sys.exit(1)

    found = None
    for phase in session["roadmap"]["phases"]:
        if phase["phase"] == phase_num:
            found = phase
            break

    if found is None:
        print(f"Error: phase {phase_num} not found in roadmap", file=sys.stderr)
        sys.exit(1)

    found["decisions"].append(decision)
    session["last_updated"] = now_iso()
    save_json(status_path, session)

    print(f"Decision added to phase {phase_num}")


# ---------------------------------------------------------------------------
# assign-phases
# ---------------------------------------------------------------------------

def cmd_assign_phases(status_path: Path, phase: int, element_names: list[str], strategy: str) -> None:
    with _locked(status_path):
        session = load_json(status_path)
        updated = 0
        for el in session["elements"]:
            if el["name"] in element_names:
                el["phase"] = phase
                el["test_strategy"] = strategy
                updated += 1

        if updated == 0:
            print("Warning: no elements matched the provided names", file=sys.stderr)
            sys.exit(1)

        session["last_updated"] = now_iso()
        save_json(status_path, session)

    print(f"Assigned {updated} elements to phase {phase} with strategy '{strategy}'")


# ---------------------------------------------------------------------------
# assign-dbt-phase
# ---------------------------------------------------------------------------

def cmd_assign_dbt_phase(status_path: Path, phase: int, project: str) -> None:
    with _locked(status_path):
        session = load_json(status_path)
        updated = 0
        for node in session.get("dbt_nodes", []):
            if node.get("project") == project:
                node["phase"] = phase
                updated += 1

        if updated == 0:
            print(f"Warning: no dbt_nodes found for project '{project}'", file=sys.stderr)
            sys.exit(1)

        session["last_updated"] = now_iso()
        save_json(status_path, session)
    print(f"Assigned {updated} dbt nodes in project '{project}' to phase {phase}")


# ---------------------------------------------------------------------------
# batch-assign-phases
# ---------------------------------------------------------------------------

def cmd_batch_assign_phases(status_path: Path, assignments_json: str) -> None:
    """Assign elements to multiple phases in a single atomic operation."""
    try:
        assignments = json.loads(assignments_json)
    except json.JSONDecodeError as exc:
        print(f"Error: invalid JSON in assignments: {exc}", file=sys.stderr)
        sys.exit(1)

    if not isinstance(assignments, list):
        print("Error: assignments must be a JSON array", file=sys.stderr)
        sys.exit(1)

    for i, entry in enumerate(assignments):
        for key in ("phase", "elements", "strategy"):
            if key not in entry:
                print(f"Error: assignment[{i}] missing required key '{key}'", file=sys.stderr)
                sys.exit(1)

    with _locked(status_path):
        session = load_json(status_path)

        roadmap_phases = {p["phase"] for p in session.get("roadmap", {}).get("phases", [])}
        if roadmap_phases:
            for i, entry in enumerate(assignments):
                if entry["phase"] not in roadmap_phases:
                    print(f"Warning: assignment[{i}] references phase {entry['phase']} which does not exist in roadmap (available: {sorted(roadmap_phases)})", file=sys.stderr)

        total_updated = 0
        for entry in assignments:
            phase = entry["phase"]
            element_set = set(entry["elements"])
            strategy = entry["strategy"]
            for el in session["elements"]:
                if el["name"] in element_set:
                    el["phase"] = phase
                    el["test_strategy"] = strategy
                    total_updated += 1

        if total_updated == 0:
            print("Warning: no elements matched any provided names", file=sys.stderr)
            sys.exit(1)

        session["last_updated"] = now_iso()
        save_json(status_path, session)

    print(f"Batch-assigned {total_updated} elements across {len(assignments)} phases")


# ---------------------------------------------------------------------------
# validate-phase
# ---------------------------------------------------------------------------

def cmd_validate_phase(status_path: Path, phase_num: int, list_test_files: bool = False) -> None:
    session = load_json(status_path)

    scope = _phase_scope(session, phase_num)

    if scope == "dbt":
        _validate_dbt_phase(session, status_path, phase_num, list_test_files)
        return

    phase_els = [e for e in session["elements"] if e.get("phase") == phase_num]
    if not phase_els:
        print(f"Error: no elements assigned to phase {phase_num}", file=sys.stderr)
        sys.exit(1)

    ewi_count = 0
    line_count = 0
    orch_file = session.get("orchestration_file")
    if orch_file and Path(orch_file).is_file():
        content = Path(orch_file).read_text(encoding="utf-8", errors="replace")
        ewi_count = len(re.findall(r"!!!RESOLVE EWI!!!", content))
        line_count = len(content.splitlines())

    status_counts: dict[str, int] = {}
    for el in phase_els:
        s = el["status"]
        status_counts[s] = status_counts.get(s, 0) + 1

    fixed = status_counts.get("fixed", 0) + status_counts.get("test-passed", 0) + status_counts.get("no-fix-needed", 0)
    needs_user = status_counts.get("needs-user", 0) + status_counts.get("auto-fixed-needs-review", 0)
    failed = status_counts.get("failed", 0) + status_counts.get("test-failed", 0)
    pending = status_counts.get("pending", 0) + status_counts.get("in_progress", 0)
    skipped = status_counts.get("skipped", 0)

    print(f"=== Phase {phase_num} Validation ===")
    print(f"Orchestration file: {line_count} lines, {ewi_count} EWI markers (file-wide, not phase-scoped)")
    print(f"Elements: {len(phase_els)} total")
    print(f"  Fixed/passed: {fixed}")
    print(f"  Needs-user:   {needs_user}")
    print(f"  Failed:       {failed}")
    print(f"  Pending:      {pending}")
    print(f"  Skipped:      {skipped}")

    if list_test_files:
        pkg_path = session.get("migration_object_path", "")
        found: list[str] = []
        if scope == "dataflow-proc":
            # Mapping procedures are tested under tests/proc/{PROC}/, not tests/orchestration/.
            proc_root = tests_dir(pkg_path) / "proc" if pkg_path else None
            for el in phase_els:
                report_file = (proc_root / el["name"] / "test_report.md") if proc_root else None
                if report_file is None:
                    continue
                found.append(str(report_file) if report_file.is_file() else f"{el['name']}: (not found)")
        else:
            test_directory = (tests_dir(pkg_path) / "orchestration") if pkg_path else None
            seen: set[str] = set()
            for el in phase_els:
                strategy = el.get("test_strategy") or ""
                if strategy.startswith("grouped:"):
                    group_name = strategy.split(":", 1)[1]
                    short_name = f"grouped_{group_name}"
                else:
                    short_name = el["name"].rsplit(".", 1)[-1]
                fname = f"{short_name}.sql"
                if fname in seen:
                    continue
                seen.add(fname)
                if test_directory:
                    matches = sorted(test_directory.rglob(fname))
                    if not matches:
                        found.append(f"{fname}: (not found)")
                    elif len(matches) == 1:
                        found.append(str(matches[0]))
                    else:
                        found.append(
                            f"{fname}: {len(matches)} candidates — "
                            f"{', '.join(str(m) for m in matches)} (verify)"
                        )
        print(f"\nTest files ({len(found)}):")
        for f in found:
            print(f"  {f}")

    ok = failed == 0 and pending == 0
    if ok:
        print("PASS: All elements resolved.")
    else:
        reasons = []
        if pending > 0:
            reasons.append(f"{pending} elements still pending")
        if failed > 0:
            reasons.append(f"{failed} elements failed")
        print(f"FAIL: {'; '.join(reasons)}")
        sys.exit(1)


def _validate_dbt_phase(session: dict, status_path: Path, phase_num: int, list_test_files: bool) -> None:
    pkg_path = session.get("migration_object_path", "")
    dbt_nodes = [n for n in session.get("dbt_nodes", []) if n.get("phase") == phase_num]
    if not dbt_nodes:
        print(f"Error: no dbt nodes assigned to phase {phase_num}", file=sys.stderr)
        sys.exit(1)

    status_counts: dict[str, int] = {}
    for node in dbt_nodes:
        s = node["status"]
        status_counts[s] = status_counts.get(s, 0) + 1

    fixed = (
        status_counts.get("fixed", 0)
        + status_counts.get("test-passed", 0)
        + status_counts.get("no-fix-needed", 0)
        + status_counts.get("passing", 0)
        + status_counts.get("unverified", 0)
    )
    needs_user = status_counts.get("needs-user", 0) + status_counts.get("auto-fixed-needs-review", 0)
    failed = status_counts.get("failed", 0) + status_counts.get("test-failed", 0)
    pending = status_counts.get("pending", 0) + status_counts.get("in_progress", 0)

    print(f"=== Phase {phase_num} Validation (dbt) ===")
    print(f"dbt nodes: {len(dbt_nodes)} total")
    print(f"  Fixed/passed: {fixed}")
    print(f"  Needs-user:   {needs_user}")
    print(f"  Failed:       {failed}")
    print(f"  Pending:      {pending}")

    if list_test_files:
        projects = sorted({n.get("project") for n in dbt_nodes if n.get("project")})
        stab_tests_dir = tests_dir(pkg_path) if pkg_path else None
        for project in projects:
            if stab_tests_dir:
                project_tests = stab_tests_dir / "dbt" / project / "tests"
                for f in sorted(project_tests.glob("*.sql")) if project_tests.is_dir() else []:
                    print(f"  {f}")

    yml_errors = _dbt_project_yml_sanity_errors(session, phase_num, pkg_path) if pkg_path else []
    for err in yml_errors:
        print(f"Error: {err}", file=sys.stderr)

    ok = failed == 0 and pending == 0 and not yml_errors
    if ok:
        print("PASS: All dbt nodes resolved.")
    else:
        reasons = []
        if pending > 0:
            reasons.append(f"{pending} nodes still pending")
        if failed > 0:
            reasons.append(f"{failed} nodes failed")
        if yml_errors:
            reasons.append(f"{len(yml_errors)} dbt_project.yml sanity error(s)")
        print(f"FAIL: {'; '.join(reasons)}")
        sys.exit(1)


# ---------------------------------------------------------------------------
# update-dbt
# ---------------------------------------------------------------------------

def cmd_update_dbt(status_path: Path, project_name: str, status: str, reason: str | None) -> None:
    if status not in VALID_DBT_STATUSES:
        print(f"Error: invalid dbt status '{status}'. Valid: {', '.join(sorted(VALID_DBT_STATUSES))}", file=sys.stderr)
        sys.exit(1)

    with _locked(status_path):
        session = load_json(status_path)
        dbt_projects = session.get("dbt_projects", [])

        found = None
        for proj in dbt_projects:
            if proj["name"] == project_name:
                found = proj
                break

        if found is None:
            print(f"Error: dbt project '{project_name}' not found", file=sys.stderr)
            sys.exit(1)

        found["status"] = status
        if reason is not None:
            found["reason"] = reason
        elif "reason" in found and status not in ("dbt-failed", "skipped"):
            del found["reason"]

        session["last_updated"] = now_iso()
        save_json(status_path, session)
    print(f"Updated dbt project '{project_name}' -> {status}")


# ---------------------------------------------------------------------------
# init-dbt
# ---------------------------------------------------------------------------

def cmd_init_dbt(status_path: Path, project_name: str, dbt_project_path: Path) -> None:
    with _locked(status_path):
        session = load_json(status_path)
        dbt_projects = session.get("dbt_projects", [])

        found = None
        for proj in dbt_projects:
            if proj["name"] == project_name:
                found = proj
                break

        if found is None:
            print(f"Error: dbt project '{project_name}' not found in session", file=sys.stderr)
            sys.exit(1)

        models_dir = dbt_project_path / "models"
        nodes: list[dict] = []
        if models_dir.is_dir():
            for sql_file in sorted(models_dir.rglob("*.sql")):
                rel = str(sql_file.relative_to(dbt_project_path))
                node_name = sql_file.stem
                nodes.append({
                    "name": node_name,
                    "path": rel,
                    "status": "pending",
                })

        found["nodes"] = nodes
        # Also populate top-level dbt_nodes for validation queries
        top_nodes = session.setdefault("dbt_nodes", [])
        # Remove existing nodes for this project (idempotent)
        top_nodes[:] = [n for n in top_nodes if n.get("project") != project_name]
        for node in nodes:
            top_nodes.append({
                "name": node["name"],
                "path": node["path"],
                "status": node["status"],
                "project": project_name,
                "phase": None,
            })
        session["last_updated"] = now_iso()
        save_json(status_path, session)
    print(f"Initialized {len(nodes)} dbt nodes for project '{project_name}'")


# ---------------------------------------------------------------------------
# update-dbt-node
# ---------------------------------------------------------------------------

def cmd_update_dbt_node(status_path: Path, project_name: str, node_name: str, status: str, reason: str | None) -> None:
    if status not in VALID_DBT_NODE_STATUSES:
        print(f"Error: invalid dbt node status '{status}'. Valid: {', '.join(sorted(VALID_DBT_NODE_STATUSES))}", file=sys.stderr)
        sys.exit(1)

    with _locked(status_path):
        session = load_json(status_path)
        proj = None
        for p in session.get("dbt_projects", []):
            if p["name"] == project_name:
                proj = p
                break
        if proj is None:
            print(f"Error: dbt project '{project_name}' not found", file=sys.stderr)
            sys.exit(1)

        nodes = proj.get("nodes", [])
        found = None
        for node in nodes:
            if node["name"] == node_name:
                found = node
                break
        if found is None:
            print(f"Error: node '{node_name}' not found in project '{project_name}'", file=sys.stderr)
            sys.exit(1)

        found["status"] = status
        if reason is not None:
            found["reason"] = reason
        elif "reason" in found and status not in ("failed", "skipped", "unverified"):
            del found["reason"]

        for top_node in session.get("dbt_nodes", []):
            if top_node.get("project") == project_name and top_node.get("name") == node_name:
                top_node["status"] = status
                if reason is not None:
                    top_node["reason"] = reason
                elif "reason" in top_node and status not in ("failed", "skipped", "unverified"):
                    del top_node["reason"]
                break

        session["last_updated"] = now_iso()
        save_json(status_path, session)
        _refresh_state_md(session, status_path)
    print(f"Updated node '{node_name}' in '{project_name}' -> {status}")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

# See the COMPLETION_ELIGIBLE_STATUSES comment above -- "fixed" is pre-test here too.
DBT_NODE_COMPLETION_ELIGIBLE_STATUSES = VALID_DBT_NODE_STATUSES - {"pending", "failed", "test-failed", "fixed"}


def cmd_close_unit(status_path: Path) -> None:
    """Close a unit whose elements (and dbt nodes) are all resolved, with no agent.

    Reuses the same gates execution already relies on: COMPLETION_ELIGIBLE_STATUSES
    (SNOW-4221306/4221307 -- needs-user/test-failed/failed cannot close), the fix-log
    rule (SNOW-4221308), and the sync-back leak gate (SNOW-4221302/4221312) across
    every phase's SQL. Regenerates STATE.md and report.html. Never deploys or CALLs a
    procedure -- this is pure local file bookkeeping. See SNOW-4221313.
    """
    import generate_report  # local import: only this command touches the HTML renderer

    with _locked(status_path):
        session = load_json(status_path)
        pkg_path = session.get("migration_object_path", "")

        non_closable = [
            el["name"] for el in session["elements"]
            if el["status"] not in COMPLETION_ELIGIBLE_STATUSES
        ]
        if non_closable:
            print(
                f"Error: cannot close unit -- elements not completion-eligible "
                f"({', '.join(non_closable)}): needs-user/test-failed/failed must be "
                f"resolved first; pending/in_progress must finish",
                file=sys.stderr,
            )
            sys.exit(1)

        non_closable_nodes = [
            node["name"] for node in session.get("dbt_nodes", [])
            if node.get("status") not in DBT_NODE_COMPLETION_ELIGIBLE_STATUSES
        ]
        if non_closable_nodes:
            print(
                f"Error: cannot close unit -- dbt nodes not completion-eligible "
                f"({', '.join(non_closable_nodes)})",
                file=sys.stderr,
            )
            sys.exit(1)

        pct = _progress_percent(session)
        if pct != 100:
            print(
                f"Error: cannot close unit -- progress is {pct}%, not 100%. "
                f"auto-fixed-needs-review, return-to-convert, and residual do not count",
                file=sys.stderr,
            )
            sys.exit(1)

        errors = _fix_log_errors(session, pkg_path) + _leak_gate_errors_all_phases(session, pkg_path)
        if errors:
            for err in errors:
                print(f"Error: {err}", file=sys.stderr)
            sys.exit(1)

        phases = session.get("roadmap", {}).get("phases", [])
        last_phase = max((p["phase"] for p in phases), default=1)
        state_path = _write_state_md(
            session, status_path, last_phase, "complete", "Unit closed -- review report.html"
        )
        session["last_updated"] = now_iso()
        session["closed_at"] = now_iso()
        save_json(status_path, session)

    report = None
    if pkg_path:
        skill_dir = Path(__file__).resolve().parent.parent
        template_path = skill_dir / "reference" / "templates" / "report-template.html"
        report = generate_report.generate_report(Path(pkg_path), template_path)

    print(f"Unit closed. STATE.md: {state_path}")
    if report:
        print(f"Report: {report}")


# ---------------------------------------------------------------------------
# check-complete
# ---------------------------------------------------------------------------

def cmd_check_complete(status_path: Path) -> None:
    """Read-only completion check for a parent/headless caller.

    A one-shot orchestrator's turn ending is not evidence of anything -- it may have
    stalled, been killed, or legitimately paused mid-phase. This is the explicit,
    machine-checkable alternative: it never writes STATE.md, report.html, or
    session_status.json, and only exits 0 when all four completion conditions hold:
    report.html exists, every element and dbt node is completion-eligible, STATE.md's
    own Status line says complete, and progress is 100%.
    """
    session = load_json(status_path)
    pkg_path = session.get("migration_object_path", "")
    errors: list[str] = []

    non_eligible = [
        el["name"] for el in session["elements"]
        if el["status"] not in COMPLETION_ELIGIBLE_STATUSES
    ]
    if non_eligible:
        errors.append(f"Elements not completion-eligible: {', '.join(non_eligible)}")

    non_eligible_nodes = [
        node["name"] for node in session.get("dbt_nodes", [])
        if node.get("status") not in DBT_NODE_COMPLETION_ELIGIBLE_STATUSES
    ]
    if non_eligible_nodes:
        errors.append(f"dbt nodes not completion-eligible: {', '.join(non_eligible_nodes)}")

    if pkg_path:
        report = report_path(pkg_path)
        if not report.is_file():
            errors.append(f"Missing report: {report} not found")
    else:
        errors.append("migration_object_path not set in session; cannot locate report.html")

    state_file = status_path.parent / "STATE.md"
    if not state_file.is_file():
        errors.append(f"Missing STATE.md: {state_file} not found")
    elif not re.search(
        r"^Status:\s*complete\s*$",
        state_file.read_text(encoding="utf-8", errors="replace"),
        flags=re.MULTILINE,
    ):
        errors.append(f"{state_file} does not report an exact 'Status: complete' line")

    pct = _progress_percent(session)
    if pct != 100:
        errors.append(f"Progress is {pct}%, not 100%")

    if errors:
        for err in errors:
            print(f"Error: {err}", file=sys.stderr)
        print("Unit is NOT complete.", file=sys.stderr)
        sys.exit(1)

    print("Unit is complete.")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__.strip(), file=sys.stderr)
        sys.exit(1)

    command = sys.argv[1]

    if command == "init":
        args = sys.argv[2:]
        allow_no_prepass = _pop_allow_no_prepass(args)
        if len(args) < 1:
            print(
                "Usage: python track_status.py init <scan.json> [--allow-no-prepass]",
                file=sys.stderr,
            )
            sys.exit(1)
        scan_path = Path(args[0])
        if not scan_path.is_file():
            print(f"Error: '{scan_path}' not found", file=sys.stderr)
            sys.exit(1)
        cmd_init(scan_path, allow_no_prepass=allow_no_prepass)

    elif command == "update":
        if len(sys.argv) < 4:
            print("Usage: python track_status.py update <session_status.json> <element_name> --status <status> [--reason <reason>]", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)
        element_name = sys.argv[3]

        status = None
        reason = None
        i = 4
        while i < len(sys.argv):
            if sys.argv[i] == "--status" and i + 1 < len(sys.argv):
                status = sys.argv[i + 1]
                i += 2
            elif sys.argv[i] == "--reason" and i + 1 < len(sys.argv):
                reason = sys.argv[i + 1]
                i += 2
            else:
                print(f"Error: unexpected argument '{sys.argv[i]}'", file=sys.stderr)
                sys.exit(1)

        if status is None:
            print("Error: --status is required", file=sys.stderr)
            sys.exit(1)

        cmd_update(status_path, element_name, status, reason)

    elif command == "batch-update":
        if len(sys.argv) < 3:
            print("Usage: python track_status.py batch-update <session_status.json> --updates-file <path>", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)
        updates_file = None
        i = 3
        while i < len(sys.argv):
            if sys.argv[i] == "--updates-file" and i + 1 < len(sys.argv):
                updates_file = Path(sys.argv[i + 1])
                i += 2
            else:
                print(f"Error: unexpected argument '{sys.argv[i]}'", file=sys.stderr)
                sys.exit(1)
        if updates_file is None or not updates_file.is_file():
            print("Error: --updates-file is required and must exist", file=sys.stderr)
            sys.exit(1)
        payload = json.loads(updates_file.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "updates" in payload:
            updates = payload["updates"]
        elif isinstance(payload, list):
            updates = payload
        else:
            print("Error: updates file must be a list or {\"updates\": [...]}", file=sys.stderr)
            sys.exit(1)
        cmd_batch_update(status_path, updates)


    elif command == "set-test-env":
        if len(sys.argv) < 5:
            print("Usage: python track_status.py set-test-env <session_status.json> <database> <schema>", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)
        cmd_set_test_env(status_path, sys.argv[3], sys.argv[4])

    elif command == "init-roadmap":
        args = sys.argv[2:]
        allow_no_prepass = _pop_allow_no_prepass(args)
        if len(args) < 1:
            print(
                "Usage: python track_status.py init-roadmap <session_status.json> "
                "--phases-json '<json>' | --phases-file <path> [--allow-no-prepass]",
                file=sys.stderr,
            )
            sys.exit(1)
        status_path = Path(args[0])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)

        phases_json = None
        i = 1
        while i < len(args):
            if args[i] == "--phases-json" and i + 1 < len(args):
                phases_json = args[i + 1]
                i += 2
            elif args[i] == "--phases-file" and i + 1 < len(args):
                phases_file = Path(args[i + 1])
                if not phases_file.is_file():
                    print(f"Error: phases file '{phases_file}' not found", file=sys.stderr)
                    sys.exit(1)
                phases_json = phases_file.read_text(encoding="utf-8").strip()
                i += 2
            else:
                print(f"Error: unexpected argument '{args[i]}'", file=sys.stderr)
                sys.exit(1)

        if phases_json is None:
            print("Error: --phases-json or --phases-file is required", file=sys.stderr)
            sys.exit(1)

        cmd_init_roadmap(status_path, phases_json, allow_no_prepass=allow_no_prepass)

    elif command == "assign-phases":
        if len(sys.argv) < 3:
            print("Usage: python track_status.py assign-phases <session_status.json> --phase <N> --elements <csv> --strategy <strategy>", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)

        phase = None
        element_names: list[str] = []
        strategy = None
        i = 3
        while i < len(sys.argv):
            if sys.argv[i] == "--phase" and i + 1 < len(sys.argv):
                phase = parse_int(sys.argv[i + 1], "phase")
                i += 2
            elif sys.argv[i] == "--elements" and i + 1 < len(sys.argv):
                element_names = [n.strip() for n in sys.argv[i + 1].split(",") if n.strip()]
                i += 2
            elif sys.argv[i] == "--elements-file" and i + 1 < len(sys.argv):
                elements_file = Path(sys.argv[i + 1])
                if not elements_file.is_file():
                    print(f"Error: elements file '{elements_file}' not found", file=sys.stderr)
                    sys.exit(1)
                element_names = [n.strip() for n in elements_file.read_text(encoding="utf-8").splitlines() if n.strip()]
                i += 2
            elif sys.argv[i] == "--strategy" and i + 1 < len(sys.argv):
                strategy = sys.argv[i + 1]
                i += 2
            else:
                print(f"Error: unexpected argument '{sys.argv[i]}'", file=sys.stderr)
                sys.exit(1)

        if phase is None:
            print("Error: --phase is required", file=sys.stderr)
            sys.exit(1)
        if not element_names:
            print("Error: --elements or --elements-file is required", file=sys.stderr)
            sys.exit(1)
        if strategy is None:
            print("Error: --strategy is required", file=sys.stderr)
            sys.exit(1)

        cmd_assign_phases(status_path, phase, element_names, strategy)

    elif command == "assign-dbt-phase":
        if len(sys.argv) < 3:
            print("Usage: python track_status.py assign-dbt-phase <session_status.json> --phase <N> --project <name>", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)

        phase = None
        project = None
        i = 3
        while i < len(sys.argv):
            if sys.argv[i] == "--phase" and i + 1 < len(sys.argv):
                phase = parse_int(sys.argv[i + 1], "phase")
                i += 2
            elif sys.argv[i] == "--project" and i + 1 < len(sys.argv):
                project = sys.argv[i + 1]
                i += 2
            else:
                print(f"Error: unexpected argument '{sys.argv[i]}'", file=sys.stderr)
                sys.exit(1)

        if phase is None or project is None:
            print("Error: --phase and --project are required", file=sys.stderr)
            sys.exit(1)

        cmd_assign_dbt_phase(status_path, phase, project)

    elif command == "batch-assign-phases":
        if len(sys.argv) < 3:
            print("Usage: python track_status.py batch-assign-phases <session_status.json> --assignments-file <path> | --assignments-json '<json>'", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)

        assignments_json = None
        i = 3
        while i < len(sys.argv):
            if sys.argv[i] == "--assignments-file" and i + 1 < len(sys.argv):
                assignments_file = Path(sys.argv[i + 1])
                if not assignments_file.is_file():
                    print(f"Error: assignments file '{assignments_file}' not found", file=sys.stderr)
                    sys.exit(1)
                assignments_json = assignments_file.read_text(encoding="utf-8").strip()
                i += 2
            elif sys.argv[i] == "--assignments-json" and i + 1 < len(sys.argv):
                assignments_json = sys.argv[i + 1]
                i += 2
            else:
                print(f"Error: unexpected argument '{sys.argv[i]}'", file=sys.stderr)
                sys.exit(1)

        if assignments_json is None:
            print("Error: --assignments-file or --assignments-json is required", file=sys.stderr)
            sys.exit(1)

        cmd_batch_assign_phases(status_path, assignments_json)

    elif command == "update-state":
        if len(sys.argv) < 3:
            print("Usage: python track_status.py update-state <session_status.json> --current-phase <N> --phase-status <text> --next-action <text>", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)

        current_phase = None
        phase_status = None
        next_action = None
        i = 3
        while i < len(sys.argv):
            if sys.argv[i] == "--current-phase" and i + 1 < len(sys.argv):
                current_phase = parse_int(sys.argv[i + 1], "current-phase")
                i += 2
            elif sys.argv[i] == "--phase-status" and i + 1 < len(sys.argv):
                phase_status = sys.argv[i + 1]
                i += 2
            elif sys.argv[i] == "--next-action" and i + 1 < len(sys.argv):
                next_action = sys.argv[i + 1]
                i += 2
            else:
                print(f"Error: unexpected argument '{sys.argv[i]}'", file=sys.stderr)
                sys.exit(1)

        if current_phase is None or phase_status is None or next_action is None:
            print("Error: --current-phase, --phase-status, and --next-action are all required", file=sys.stderr)
            sys.exit(1)

        cmd_update_state(status_path, current_phase, phase_status, next_action)

    elif command == "start-phase":
        args = sys.argv[2:]
        allow_no_prepass = _pop_allow_no_prepass(args)
        if len(args) < 2:
            print(
                "Usage: python track_status.py start-phase <session_status.json> "
                "<phase_num> [--allow-no-prepass]",
                file=sys.stderr,
            )
            sys.exit(1)
        status_path = Path(args[0])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)
        phase_num = parse_int(args[1], "phase_num")
        cmd_start_phase(status_path, phase_num, allow_no_prepass=allow_no_prepass)

    elif command == "complete-phase":
        if len(sys.argv) < 4:
            print("Usage: python track_status.py complete-phase <session_status.json> <phase_num>", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)
        phase_num = parse_int(sys.argv[3], "phase_num")
        cmd_complete_phase(status_path, phase_num)

    elif command == "validate-phase":
        if len(sys.argv) < 4:
            print("Usage: python track_status.py validate-phase <session_status.json> <phase_num> [--list-test-files]", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)
        phase_num = parse_int(sys.argv[3], "phase_num")
        list_test_files = "--list-test-files" in sys.argv[4:]
        cmd_validate_phase(status_path, phase_num, list_test_files=list_test_files)

    elif command == "add-phase":
        if len(sys.argv) < 3:
            print("Usage: python track_status.py add-phase <session_status.json> --phase <N> --name <name> --goal <goal> --scope <scope> [--parallel-safe] [--depends-on <csv>]", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)

        phase_num = None
        name = None
        goal = None
        scope = None
        parallel_safe = False
        depends_on: list[int] = []
        i = 3
        while i < len(sys.argv):
            if sys.argv[i] == "--phase" and i + 1 < len(sys.argv):
                phase_num = parse_int(sys.argv[i + 1], "phase")
                i += 2
            elif sys.argv[i] == "--name" and i + 1 < len(sys.argv):
                name = sys.argv[i + 1]
                i += 2
            elif sys.argv[i] == "--goal" and i + 1 < len(sys.argv):
                goal = sys.argv[i + 1]
                i += 2
            elif sys.argv[i] == "--scope" and i + 1 < len(sys.argv):
                scope = sys.argv[i + 1]
                i += 2
            elif sys.argv[i] == "--parallel-safe":
                parallel_safe = True
                i += 1
            elif sys.argv[i] == "--depends-on" and i + 1 < len(sys.argv):
                depends_on = [int(x.strip()) for x in sys.argv[i + 1].split(",") if x.strip()]
                i += 2
            else:
                print(f"Error: unexpected argument '{sys.argv[i]}'", file=sys.stderr)
                sys.exit(1)

        if phase_num is None or name is None or goal is None or scope is None:
            print("Error: --phase, --name, --goal, and --scope are all required", file=sys.stderr)
            sys.exit(1)

        cmd_add_phase(status_path, phase_num, name, goal, scope, parallel_safe, depends_on)

    elif command == "add-decision":
        if len(sys.argv) < 3:
            print("Usage: python track_status.py add-decision <session_status.json> --phase <N> --decision <text>", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)

        phase_num = None
        decision = None
        i = 3
        while i < len(sys.argv):
            if sys.argv[i] == "--phase" and i + 1 < len(sys.argv):
                phase_num = parse_int(sys.argv[i + 1], "phase")
                i += 2
            elif sys.argv[i] == "--decision" and i + 1 < len(sys.argv):
                decision = sys.argv[i + 1]
                i += 2
            else:
                print(f"Error: unexpected argument '{sys.argv[i]}'", file=sys.stderr)
                sys.exit(1)

        if phase_num is None or decision is None:
            print("Error: --phase and --decision are required", file=sys.stderr)
            sys.exit(1)

        cmd_add_decision(status_path, phase_num, decision)

    elif command == "update-dbt":
        if len(sys.argv) < 4:
            print("Usage: python track_status.py update-dbt <session_status.json> <project_name> --status <status> [--reason <reason>]", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)
        project_name = sys.argv[3]

        status = None
        reason = None
        i = 4
        while i < len(sys.argv):
            if sys.argv[i] == "--status" and i + 1 < len(sys.argv):
                status = sys.argv[i + 1]
                i += 2
            elif sys.argv[i] == "--reason" and i + 1 < len(sys.argv):
                reason = sys.argv[i + 1]
                i += 2
            else:
                print(f"Error: unexpected argument '{sys.argv[i]}'", file=sys.stderr)
                sys.exit(1)

        if status is None:
            print("Error: --status is required", file=sys.stderr)
            sys.exit(1)

        cmd_update_dbt(status_path, project_name, status, reason)

    elif command == "init-dbt":
        if len(sys.argv) < 5:
            print("Usage: python track_status.py init-dbt <session_status.json> <project_name> <dbt_project_path>", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)
        cmd_init_dbt(status_path, sys.argv[3], Path(sys.argv[4]))

    elif command == "update-dbt-node":
        if len(sys.argv) < 5:
            print("Usage: python track_status.py update-dbt-node <session_status.json> <project_name> <node_name> --status <status> [--reason <reason>]", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)
        project_name = sys.argv[3]
        node_name = sys.argv[4]

        status = None
        reason = None
        i = 5
        while i < len(sys.argv):
            if sys.argv[i] == "--status" and i + 1 < len(sys.argv):
                status = sys.argv[i + 1]
                i += 2
            elif sys.argv[i] == "--reason" and i + 1 < len(sys.argv):
                reason = sys.argv[i + 1]
                i += 2
            else:
                print(f"Error: unexpected argument '{sys.argv[i]}'", file=sys.stderr)
                sys.exit(1)

        if status is None:
            print("Error: --status is required", file=sys.stderr)
            sys.exit(1)

        cmd_update_dbt_node(status_path, project_name, node_name, status, reason)

    elif command == "close-unit":
        if len(sys.argv) < 3:
            print("Usage: python track_status.py close-unit <session_status.json>", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)
        cmd_close_unit(status_path)

    elif command == "check-complete":
        if len(sys.argv) < 3:
            print("Usage: python track_status.py check-complete <session_status.json>", file=sys.stderr)
            sys.exit(1)
        status_path = Path(sys.argv[2])
        if not status_path.is_file():
            print(f"Error: '{status_path}' not found", file=sys.stderr)
            sys.exit(1)
        cmd_check_complete(status_path)

    else:
        print(f"Error: unknown command '{command}'", file=sys.stderr)
        print(f"Run without arguments to see usage.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
