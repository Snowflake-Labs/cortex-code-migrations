"""Stamp the manifest after the deployed semantic views were verified in Snowflake.

`validate` recomputes the status from the manifest's gaps and structural errors and records whether
the deployed semantic views were created and queried. The stamp is refused while the
status is `blocked`: that needs a fix and a re-run of `convert`, not a review.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ..compile.gaps import GAP_ERROR_CATEGORIES
from ..compile.gaps import status as gap_status
from ..emit.artifacts import gap_counts
from ..model.contracts import Issue
from ..model.vocabulary import Status
from .evidence import evidence_state


@dataclass
class ValidationResult:
    problems: list[str] = field(default_factory=list)
    manifest: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.problems


def _read_manifest(root: Path, out_dir: str) -> dict:
    path = root / "manifest.json"
    rerun = f"run convert --out {out_dir}"
    if not path.is_file():
        raise ValueError(f"{path} does not exist; {rerun} first")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not valid JSON ({exc}); {rerun} again") from exc
    missing = [key for key in ("gaps", "errors", "semantic_views") if key not in manifest]
    if missing:
        raise ValueError(f"{path} lacks {', '.join(missing)}; it was written by an older converter. {rerun} again")
    return manifest


def validate(out_dir: str, snowflake_verified: bool = False) -> ValidationResult:
    root = Path(out_dir)
    manifest = _read_manifest(root, out_dir)
    gaps = manifest["gaps"]
    current = gap_status(gaps, [Issue(**i) for i in manifest["errors"]])
    result = ValidationResult(manifest=manifest)
    if current == Status.BLOCKED:
        reasons = "; ".join(i["message"] for i in manifest["errors"] if i["category"] not in GAP_ERROR_CATEGORIES)
        if reasons:
            result.problems.append(f"status is blocked by structural errors: {reasons}; fix them and run convert again")
        else:
            result.problems.append("status is blocked: a gap can only be closed by running convert again")
    verified = bool(snowflake_verified and result.ok)
    evidence = evidence_state(root)
    manifest.update(
        status=current,
        gap_counts=gap_counts(gaps),
        verification=evidence,
        snowflake_verified=verified,
        production_ready=bool(verified and current == Status.COMPLETE and all(evidence.values())),
        validation={"ok": result.ok, "problems": result.problems},
    )
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return result
