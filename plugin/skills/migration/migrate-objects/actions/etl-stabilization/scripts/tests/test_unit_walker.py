"""Acceptance tests for unit_walker.py (SNOW-4572886 / PR C)."""
from __future__ import annotations

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from helpers import SCRIPTS_DIR

import importlib.util

_spec = importlib.util.spec_from_file_location(
    "unit_walker", SCRIPTS_DIR / "unit_walker.py"
)
assert _spec and _spec.loader
unit_walker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(unit_walker)


def _make_unit(root: Path, name: str) -> Path:
    unit = root / name
    unit.mkdir(parents=True)
    (unit / f"{name}.sql").write_text("SELECT 1;\n", encoding="utf-8")
    return unit


class TestUnitWalkerClaims(unittest.TestCase):
    def test_two_workers_never_claim_same_unit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            etl = Path(tmp)
            for i in range(4):
                _make_unit(etl, f"unit_{i}")

            def claim(worker: str) -> list[str]:
                _, claimed = unit_walker.claim_batch(
                    etl, max_units=2, worker=worker
                )
                return claimed

            with ThreadPoolExecutor(max_workers=2) as pool:
                a = pool.submit(claim, "worker-a")
                b = pool.submit(claim, "worker-b")
                claimed_a = a.result()
                claimed_b = b.result()

            overlap = set(claimed_a) & set(claimed_b)
            self.assertEqual(overlap, set())
            self.assertEqual(len(claimed_a) + len(claimed_b), 4)

    def test_done_unit_is_not_reclaimed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            etl = Path(tmp)
            unit = _make_unit(etl, "pkg_a")
            self.assertTrue(unit_walker.claim_unit(etl, unit, worker="w1"))
            unit_walker.release_unit(etl, unit, "w1", status="done")
            self.assertFalse(unit_walker.claim_unit(etl, unit, worker="w2"))
            data = unit_walker.load_claims(etl)
            self.assertEqual(data["claims"]["pkg_a"]["status"], "done")

    def test_unexpired_claim_blocks_same_worker_name(self) -> None:
        # Two agents that both defaulted to the same id must not double-claim.
        with tempfile.TemporaryDirectory() as tmp:
            etl = Path(tmp)
            unit = _make_unit(etl, "pkg_same")
            self.assertTrue(unit_walker.claim_unit(etl, unit, worker="same-user"))
            self.assertFalse(unit_walker.claim_unit(etl, unit, worker="same-user"))

    def test_resolve_worker_does_not_default_to_user_env(self) -> None:
        import os

        previous = os.environ.get("USER")
        os.environ["USER"] = "shared-login"
        try:
            a = unit_walker.resolve_worker(None)
            b = unit_walker.resolve_worker(None)
            self.assertNotEqual(a, "shared-login")
            self.assertNotEqual(b, "shared-login")
            self.assertTrue(a.startswith("walker-"))
            self.assertNotEqual(a, b)
            self.assertEqual(unit_walker.resolve_worker("explicit"), "explicit")
        finally:
            if previous is None:
                os.environ.pop("USER", None)
            else:
                os.environ["USER"] = previous

    def test_cli_claim_and_release(self) -> None:
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            etl = Path(tmp)
            _make_unit(etl, "pkg_b")
            walker = SCRIPTS_DIR / "unit_walker.py"
            claim = subprocess.run(
                [sys.executable, str(walker), str(etl), "--max-units", "1", "--worker", "cli"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(claim.returncode, 0, claim.stderr)
            payload = json.loads(claim.stdout)
            self.assertEqual(payload["worker"], "cli")
            self.assertEqual(len(payload["claimed"]), 1)
            release = subprocess.run(
                [
                    sys.executable,
                    str(walker),
                    str(etl),
                    "--release",
                    "pkg_b",
                    "--worker",
                    "cli",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(release.returncode, 0, release.stderr)
            data = unit_walker.load_claims(etl)
            self.assertEqual(data["claims"]["pkg_b"]["status"], "done")


if __name__ == "__main__":
    unittest.main()
