"""Artifact-bound verification evidence; generation is not parity or security proof."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..emit.artifacts import VALIDATION_SQL


def artifact_digest(root: Path) -> str:
    """Digest of what a deployment runs: deploy_all.sql, the validation checks and every semantic-view YAML."""
    digest = hashlib.sha256()
    for path in [root / "deploy_all.sql", root / VALIDATION_SQL, *sorted((root / "semantic_views").glob("*.yaml"))]:
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def evidence_state(root: Path) -> dict:
    path = root / "verification_evidence.json"
    if not path.exists():
        return {
            "generated": True,
            "data_checks": False,
            "deployment": False,
            "numerical_parity": False,
            "security": False,
            "current_artifacts": False,
        }
    evidence = json.loads(path.read_text(encoding="utf-8"))
    current = evidence.get("artifact_digest") == artifact_digest(root)
    checks = evidence.get("data_checks", {})
    deployment = evidence.get("deployment", {})
    security = evidence.get("security", {})
    required_objects = {
        entry["fqn"] for entry in json.loads((root / "manifest.json").read_text(encoding="utf-8"))["semantic_views"]
    }
    coverage = required_objects.issubset(set(deployment.get("objects", [])))
    required_checks = hashlib.sha256((root / VALIDATION_SQL).read_bytes()).hexdigest()
    return {
        "generated": True,
        "current_artifacts": current,
        "data_checks": current
        and checks.get("passed") is True
        and bool(checks.get("query_ids"))
        and checks.get("definition_digest") == required_checks,
        "deployment": current and coverage and deployment.get("passed") is True,
        # Parity needs a reviewed comparison against the source cube, which the converter cannot attest.
        "numerical_parity": False,
        "security": current
        and security.get("status") in ("migrated", "accepted_exclusion")
        and bool(security.get("reason")),
    }
