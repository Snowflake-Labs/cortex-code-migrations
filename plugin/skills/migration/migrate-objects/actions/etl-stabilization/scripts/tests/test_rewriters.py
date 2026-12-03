"""Golden tests for etl-stabilization rewriters."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))
from rewriters import (  # noqa: E402
    ENABLED_REWRITERS,
    apply_rewriters,
    residual_codes,
    rewrite_ssis0046_system_vars,
)

GOLDENS = SCRIPTS_DIR / "rewriters" / "goldens"


class TestRewriterGoldens(unittest.TestCase):
    def test_ssis0046_not_in_enabled_rewriters(self) -> None:
        # Review gate: Stage-0 must leave SSC-EWI-SSIS0046 markers for the engine.
        self.assertNotIn(rewrite_ssis0046_system_vars, ENABLED_REWRITERS)
        self.assertEqual(ENABLED_REWRITERS, ())

    def test_each_before_sql_matches_after_sql(self) -> None:
        befores = sorted(GOLDENS.glob("*.before.sql"))
        self.assertTrue(befores, "expected rewriter goldens")
        for before in befores:
            after = GOLDENS / before.name.replace(".before.sql", ".after.sql")
            with self.subTest(golden=before.name):
                self.assertTrue(after.is_file(), f"missing {after.name}")
                before_text = before.read_text(encoding="utf-8")
                after_text = after.read_text(encoding="utf-8")
                if before.name.startswith("ssis0046_"):
                    # Library reference goldens: function shape is correct, but
                    # apply_rewriters must not delete markers while disabled.
                    out, applied = rewrite_ssis0046_system_vars(before_text)
                    self.assertEqual(out, after_text)
                    self.assertTrue(applied)
                    with tempfile.TemporaryDirectory() as tmp:
                        unit = Path(tmp)
                        sql = unit / "pkg.sql"
                        sql.write_text(before_text, encoding="utf-8")
                        result = apply_rewriters(unit)
                        self.assertEqual(sql.read_text(encoding="utf-8"), before_text)
                        self.assertEqual(result["applied"], [])
                        self.assertTrue(result["residual"])
                    continue
                with tempfile.TemporaryDirectory() as tmp:
                    unit = Path(tmp)
                    sql = unit / "pkg.sql"
                    sql.write_text(before_text, encoding="utf-8")
                    result = apply_rewriters(unit)
                    self.assertEqual(sql.read_text(encoding="utf-8"), after_text)
                    if "!!!RESOLVE EWI!!!" in after_text:
                        # Reference residual goldens (not enabled).
                        self.assertEqual(result["applied"], [])
                        self.assertTrue(result["residual"])
                    else:
                        self.assertTrue(result["applied"])
                        self.assertFalse(result["residual"])

    def test_ssis0046_start_time_rewrites(self) -> None:
        before = (GOLDENS / "ssis0046_starttime.before.sql").read_text(encoding="utf-8")
        out, applied = rewrite_ssis0046_system_vars(before)
        self.assertNotIn("!!!RESOLVE EWI!!!", out)
        self.assertIn("CURRENT_TASK_GRAPH_ORIGINAL_SCHEDULED_TIMESTAMP", out)
        self.assertEqual(applied[0]["code"], "SSC-EWI-SSIS0046")
        with tempfile.TemporaryDirectory() as tmp:
            unit = Path(tmp)
            (unit / "pkg.sql").write_text(before, encoding="utf-8")
            result = apply_rewriters(unit)
            self.assertEqual(result["applied"], [])
            self.assertIn("!!!RESOLVE EWI!!!", (unit / "pkg.sql").read_text(encoding="utf-8"))

    def test_ssis0013_and_ssis0002_stay_residual(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            unit = Path(tmp)
            text = (GOLDENS / "ssis0013_simple.before.sql").read_text(encoding="utf-8")
            (unit / "pkg.sql").write_text(text, encoding="utf-8")
            result = apply_rewriters(unit)
            self.assertIn("SSC-EWI-SSIS0013", result["residual"][0]["codes"])
            self.assertIn("!!!RESOLVE EWI!!!", (unit / "pkg.sql").read_text(encoding="utf-8"))

    def test_residual_codes_ignore_rewriter_comments(self) -> None:
        text = (
            "-- [stabilize-rewriter] SSC-EWI-SSIS0013 simple var expand\n"
            "EXECUTE IMMEDIATE :User_sLogBeginning;\n"
            "!!!RESOLVE EWI!!! /*** SSC-EWI-SSIS0053 - leftover ***/!!!\n"
        )
        self.assertEqual(residual_codes(text), ["SSC-EWI-SSIS0053"])


if __name__ == "__main__":
    unittest.main()
