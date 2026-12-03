"""Tests for scan_unit.py placeholder detection in sources.yml (PR-3)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))
from unittest.mock import patch

from scan_unit import (  # noqa: E402
    PLACEHOLDER_VALUES,
    assess_dbt_health,
    find_dbt_projects,
    find_mapping_procs,
    find_reports_dir,
)
from stabilize_prepass import run_prepass  # noqa: E402


def _write_project(root: Path, *, dbt_project: str, sources: str | None) -> Path:
    (root / "models").mkdir(parents=True)
    (root / "dbt_project.yml").write_text(dbt_project, encoding="utf-8")
    if sources is not None:
        (root / "models" / "sources.yml").write_text(sources, encoding="utf-8")
    return root


class TestAssessDbtHealthSourcesPlaceholders(unittest.TestCase):
    def test_sources_yml_your_schema_your_db_sets_has_placeholder_config(self) -> None:
        self.assertIn("YOUR_SCHEMA", PLACEHOLDER_VALUES)
        self.assertIn("YOUR_DB", PLACEHOLDER_VALUES)

        with tempfile.TemporaryDirectory() as tmp:
            project = _write_project(
                Path(tmp) / "m_last_run_date",
                dbt_project=(
                    "name: m_last_run_date\n"
                    "profile: m_last_run_date\n"
                    "version: '1.0.0'\n"
                ),
                sources=(
                    "version: 2\n"
                    "sources:\n"
                    "  - name: raw\n"
                    "    schema: \"{{ var('m_last_run_date_schema', 'YOUR_SCHEMA') }}\"\n"
                    "    database: \"{{ var('m_last_run_date_database', 'YOUR_DB') }}\"\n"
                    "    tables:\n"
                    "      - name: BATCH_INSTANCE\n"
                ),
            )
            health = assess_dbt_health(project)
            self.assertTrue(health["has_placeholder_config"])
            issues = " ".join(health["health_issues"])
            self.assertIn("sources.yml", issues)
            self.assertTrue(
                "YOUR_SCHEMA" in issues or "YOUR_DB" in issues,
                health["health_issues"],
            )

    def test_clean_sources_yml_does_not_flag_placeholder_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _write_project(
                Path(tmp) / "m_clean",
                dbt_project="name: m_clean\nprofile: m_clean\nversion: '1.0.0'\n",
                sources=(
                    "version: 2\n"
                    "sources:\n"
                    "  - name: raw\n"
                    "    schema: ANALYTICS\n"
                    "    database: PROD_DB\n"
                    "    tables:\n"
                    "      - name: T\n"
                ),
            )
            health = assess_dbt_health(project)
            self.assertFalse(health["has_placeholder_config"])


class TestScanIgnoresStage0Snapshot(unittest.TestCase):
    """Stage-0 snapshots the unit into stabilization/original/ before scan_unit runs."""

    def _unit_with_dbt_and_proc(self, root: Path) -> Path:
        unit = root / "unit"
        _write_project(
            unit / "Loading_Dim",
            dbt_project="name: Loading_Dim\nprofile: p\nversion: '1.0.0'\n",
            sources=None,
        )
        (unit / "Loading_Dim" / "models" / "m.sql").write_text(
            "!!!RESOLVE EWI!!! /*** SSC-EWI-SSIS0001 - NOT SUPPORTED ***/!!!\nSELECT 1;\n",
            encoding="utf-8",
        )
        (unit / "public.m_load.sql").write_text(
            "CREATE OR REPLACE PROCEDURE public.m_load()\nRETURNS VARCHAR\nLANGUAGE SQL\n"
            "AS\n$$\nBEGIN\n  RETURN 'ok';\nEND;\n$$;\n",
            encoding="utf-8",
        )
        return unit

    def test_dbt_projects_are_not_reported_from_the_snapshot_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            unit = self._unit_with_dbt_and_proc(Path(tmp))
            run_prepass(unit, apply_library_entries=False)
            self.assertTrue((unit / "stabilization" / "original" / "Loading_Dim" / "dbt_project.yml").is_file())
            projects = find_dbt_projects(unit)
            self.assertEqual([p["path"] for p in projects], ["Loading_Dim"])

    def test_mapping_procs_are_not_reported_from_the_snapshot_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            unit = self._unit_with_dbt_and_proc(Path(tmp))
            before = [p["path"] for p in find_mapping_procs(unit)]
            run_prepass(unit, apply_library_entries=False)
            after = [p["path"] for p in find_mapping_procs(unit)]
            self.assertEqual(before, after)
            self.assertFalse([p for p in after if p.startswith("stabilization")])


class TestFindReportsDirUnreadableAncestor(unittest.TestCase):
    def test_unreadable_ancestor_is_skipped_not_fatal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            unit = Path(tmp).resolve() / "a" / "b" / "unit"
            unit.mkdir(parents=True)
            real_iterdir = Path.iterdir

            def guarded(self: Path):
                if self == unit.parent:
                    raise PermissionError(1, "Operation not permitted", str(self))
                return real_iterdir(self)

            with patch.object(Path, "iterdir", guarded):
                self.assertIsNone(find_reports_dir(unit))


if __name__ == "__main__":
    unittest.main()
