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

"""Owns ``{project_dir}/artifacts/assessment/assessment.json``.

That file carries the name displayed on a generated assessment report, so a
report shared outside the team identifies the engagement it came from.

Read paths return ``{}`` / ``""`` rather than raising: the name is an optional
display value, and a report must still generate when it is unavailable.
"""

import contextlib
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

from ..loaders.project_config import read_project_name

ASSESSMENT_METADATA_RELPATH = Path("artifacts") / "assessment" / "assessment.json"

# Two clean lines in the 248px sidebar, which leaves ~200px of text at 0.875rem.
# Bounds a paste accident; every realistic answer is far shorter.
MAX_VALUE_LENGTH = 60
LOCK_WAIT_SECONDS = 5.0

# The optional inputs a user can hand over besides the source code. The names are the
# dashboard's and the report's, so each renders the same row for the same input.
INPUT_KINDS = ("bi", "scheduler", "agentJobs", "usage")
PROVIDED_INPUTS_KEY = "providedInputs"


def read_assessment_metadata(project_dir: Optional[Path]) -> Dict[str, Any]:
    """Return the stored metadata, or ``{}`` if it cannot be read as an object."""
    if not project_dir:
        return {}
    path = Path(project_dir) / ASSESSMENT_METADATA_RELPATH
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def write_assessment_metadata(project_dir: Path, **fields: Any) -> None:
    """Merge ``fields`` into the stored metadata, creating the file if needed.

    Merges rather than overwrites so keys written by other steps survive — the
    file is expected to grow. Normalization lives here rather than in the CLI so
    an ``import`` gets the same guarantees a command-line call does.

    Note ``**fields`` maps keyword names straight to JSON keys, which is why
    callers pass ``assessmentName=`` — the artifacts in this skill are camelCase.
    """
    path = Path(project_dir) / ASSESSMENT_METADATA_RELPATH
    path.parent.mkdir(parents=True, exist_ok=True)
    with _locked(path):
        _merge_and_replace(project_dir, fields)


def _merge_and_replace(project_dir: Path, fields: Dict[str, Any]) -> None:
    """Merge ``fields`` into the stored metadata and replace the file; the caller holds the lock."""
    path = Path(project_dir) / ASSESSMENT_METADATA_RELPATH
    merged = read_assessment_metadata(project_dir)
    for key, value in fields.items():
        if isinstance(value, (list, tuple)):
            merged[key] = [str(item).strip() for item in value if str(item).strip()]
        else:
            merged[key] = (
                str(value).strip()[:MAX_VALUE_LENGTH] if value is not None else ""
            )
    # The dashboard and the report read this file while it is written, so it is
    # replaced whole: a reader sees the old file or the new one, never half of it.
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise


@contextlib.contextmanager
def _locked(path: Path):
    """Hold a lock file beside ``path`` so two writers merge one after the other.

    A lock that is still held after ``LOCK_WAIT_SECONDS`` is taken as left behind by a
    process that died, and the write goes ahead: a late write is better than none.
    """
    lock = path.with_name(f".{path.name}.lock")
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    held = False
    while not held:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            held = True
        except FileExistsError:
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
    try:
        yield
    finally:
        if held:
            with contextlib.suppress(OSError):
                lock.unlink()


def read_provided_inputs(project_dir: Optional[Path]) -> list[str]:
    """The optional inputs the user handed over, in ``INPUT_KINDS`` order; unknown names are ignored."""
    stored = read_assessment_metadata(project_dir).get(PROVIDED_INPUTS_KEY)
    names = {str(item) for item in stored} if isinstance(stored, list) else set()
    return [kind for kind in INPUT_KINDS if kind in names]


def add_provided_inputs(project_dir: Path, kinds: list[str]) -> list[str]:
    """Record that the user provided ``kinds``, keeping what was recorded; returns the whole set."""
    unknown = [kind for kind in kinds if kind not in INPUT_KINDS]
    if unknown:
        raise ValueError(f"unknown input kind: {', '.join(unknown)}")
    path = Path(project_dir) / ASSESSMENT_METADATA_RELPATH
    path.parent.mkdir(parents=True, exist_ok=True)
    # Read and write under one lock, so two calls add to each other's set instead of one losing.
    with _locked(path):
        wanted = set(read_provided_inputs(project_dir)) | set(kinds)
        merged = [kind for kind in INPUT_KINDS if kind in wanted]
        _merge_and_replace(project_dir, {PROVIDED_INPUTS_KEY: merged})
    return merged


def resolve_assessment_name(project_dir: Optional[Path]) -> str:
    """The name a report should display: stored name, else project name, else ``""``.

    The third step is not a branch — it is what falls out when both sources come
    up empty, which is what makes "generate without either value" succeed
    structurally rather than by wrapping call sites in ``try``/``except``.
    """
    stored = str(read_assessment_metadata(project_dir).get("assessmentName", "")).strip()
    if stored:
        return stored
    return read_project_name(project_dir)
