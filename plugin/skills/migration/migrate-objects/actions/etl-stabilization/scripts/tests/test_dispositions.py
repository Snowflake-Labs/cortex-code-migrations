"""Tests for dispositions.py, disposition_report.py and their prepass/init wiring."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS_DIR, load_json, minimal_scan, run_track_status, write_json

sys.path.insert(0, str(SCRIPTS_DIR))
import dispositions as d  # noqa: E402
from disposition_report import build_report  # noqa: E402
from stabilize_prepass import HARD_RESIDUAL, run_prepass  # noqa: E402

# Every code seen in the benchmark sample and the wider population, with its expected class.
R1B_CODES = {
    "SSC-EWI-SSIS0001": d.AGENT_FIXABLE,
    "SSC-EWI-SSIS0046": d.CONVERTER_OWNED,
    "SSC-EWI-SSIS0053": d.AGENT_FIXABLE,
    "SSC-EWI-SSIS0004": d.AGENT_FIXABLE,
    "SSC-EWI-SSIS0049": d.AGENT_FIXABLE,
    "SSC-EWI-0073": d.AGENT_FIXABLE,
    "SSC-EWI-SSIS0011": d.AGENT_FIXABLE,
    "SSC-EWI-0021": d.AGENT_FIXABLE,
    "SSC-EWI-SSIS0002": d.AGENT_FIXABLE,
    "SSC-EWI-SSIS0013": d.AGENT_FIXABLE,
    "SSC-EWI-SSIS0050": d.NEEDS_BINDING,
    "SSC-EWI-SSIS0044": d.AGENT_FIXABLE,
    "SSC-FDM-TS0186": d.INFORMATIONAL,
    "SSC-PRF-TS0001": d.INFORMATIONAL,
    # Remaining codes seen across the wider population.
    **{
        code: d.AGENT_FIXABLE
        for code in (
            "SSC-EWI-0006", "SSC-EWI-0040", "SSC-EWI-TS0085", "SSC-EWI-TS0121",
            "SSC-EWI-SSIS0028", "SSC-EWI-SSIS0032", "SSC-EWI-SSIS0036",
            "SSC-EWI-SSIS0051", "SSC-EWI-SSIS0054",
        )
    },
}


def _sql(unit: Path, rel: str, text: str) -> None:
    p = unit / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _marker(code: str, text: str) -> str:
    return f"!!!RESOLVE EWI!!! /*** {code} - {text} ***/!!!\nSELECT 1;\n"


class TestClassification(unittest.TestCase):
    def test_every_r1b_code_is_classified(self) -> None:
        for code, expected in R1B_CODES.items():
            self.assertEqual(d.classify_code(code), expected, code)

    def test_unknown_only_for_unlisted_codes(self) -> None:
        self.assertEqual(d.classify_code("SSC-EWI-SSIS9999"), d.UNKNOWN)
        self.assertEqual(d.reason_for(["SSC-EWI-SSIS9999"]), "unknown")
        self.assertEqual(d.reason_for([]), "unknown")
        for code in R1B_CODES:
            self.assertNotEqual(d.reason_for([code]), "unknown", code)

    def test_mixed_marker_keeps_the_actionable_class(self) -> None:
        self.assertEqual(
            d.classify_codes(["SSC-FDM-TS0186", "SSC-EWI-SSIS0004"]), d.AGENT_FIXABLE
        )
        self.assertEqual(
            d.classify_codes(["SSC-EWI-SSIS0004", "SSC-EWI-SSIS0050"]), d.NEEDS_BINDING
        )

    def test_hard_residual_is_derived_from_the_table(self) -> None:
        self.assertEqual(HARD_RESIDUAL, set(d.hard_codes("ssis")))
        self.assertIn("SSC-EWI-SSIS0001", HARD_RESIDUAL)
        self.assertNotIn("SSC-FDM-TS0186", HARD_RESIDUAL)


class TestPatternsAndHashes(unittest.TestCase):
    def test_ssis0004_pattern_is_the_task_type(self) -> None:
        cases = {
            "SSIS CONTROL FLOW ELEMENT Microsoft.ScriptTask CANNOT BE CONVERTED TO SNOWFLAKE SCRIPTING.": "ssis0004:scripttask",
            "SSIS CONTROL FLOW ELEMENT Microsoft.ExecuteProcess CANNOT BE CONVERTED": "ssis0004:executeprocess",
            "SSIS CONTROL FLOW ELEMENT 'FOREACH ADO ENUMERATOR - cursor source variable: V. Replace.' CANNOT BE CONVERTED": "ssis0004:foreach_ado_enumerator",
        }
        for text, expected in cases.items():
            self.assertEqual(d.pattern_for(["SSC-EWI-SSIS0004"], text), expected)

    def test_other_codes_use_the_short_code(self) -> None:
        self.assertEqual(d.pattern_for(["SSC-EWI-SSIS0053"], "x"), "ssis0053")
        self.assertEqual(d.pattern_for(["UNKNOWN"], "x"), "unknown")

    def test_block_hash_ignores_whitespace_only(self) -> None:
        self.assertEqual(d.block_hash("a  b\n c"), d.block_hash("a b c"))
        self.assertNotEqual(d.block_hash("a b c"), d.block_hash("a b d"))

    def test_shape_hash_ignores_names_numbers_and_quoted_text(self) -> None:
        a = "SSC-EWI-SSIS0050 - PARAMETER 'User::A' AT POSITION 1 IS UNBOUND"
        b = "SSC-EWI-SSIS0050 - PARAMETER 'User::Other' AT POSITION 7 IS UNBOUND"
        c = "SSC-EWI-SSIS0050 - SOMETHING ELSE ENTIRELY"
        self.assertEqual(d.shape_hash(a), d.shape_hash(b))
        self.assertNotEqual(d.block_hash(a), d.block_hash(b))
        self.assertNotEqual(d.shape_hash(a), d.shape_hash(c))

    def test_entry_class_falls_back_for_receipts_written_before_classes(self) -> None:
        self.assertEqual(d.entry_class({"codes": ["SSC-EWI-SSIS0050"]}), d.NEEDS_BINDING)
        self.assertEqual(d.entry_class({"codes": ["SSC-EWI-SSIS0050"], "class": "x"}), "x")


class TestDbtResidual(unittest.TestCase):
    def test_markers_go_to_the_deepest_project(self) -> None:
        residual = [
            {"file": "dbt_a/models/m1.sql", "codes": ["SSC-EWI-SSIS0001"]},
            {"file": "dbt_a/nested/models/m2.sql", "codes": ["SSC-EWI-SSIS0049"]},
            {"file": "orch.sql", "codes": ["SSC-EWI-SSIS0004"]},
        ]
        out = d.dbt_residual(residual, ["dbt_a", "dbt_a/nested"])
        self.assertEqual(set(out), {"dbt_a", "dbt_a/nested"})
        self.assertEqual(out["dbt_a"]["markers"], 1)
        self.assertEqual(out["dbt_a/nested"]["files"], ["dbt_a/nested/models/m2.sql"])

    def test_root_project_takes_everything_not_nested(self) -> None:
        out = d.dbt_residual([{"file": "m.sql", "codes": ["SSC-EWI-SSIS0001"]}], ["."])
        self.assertEqual(out["."]["markers"], 1)

    def test_clean_project_is_omitted(self) -> None:
        self.assertEqual(d.dbt_residual([], ["dbt_a"]), {})


class TestPrepassReceipt(unittest.TestCase):
    def test_receipt_carries_class_hashes_summary_and_dbt_residual(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            unit = Path(tmp)
            _sql(unit, "orch.sql", _marker("SSC-EWI-SSIS0004", "SSIS CONTROL FLOW ELEMENT Microsoft.ScriptTask CANNOT BE CONVERTED"))
            _sql(unit, "dbt_a/dbt_project.yml", "name: dbt_a\n")
            _sql(unit, "dbt_a/models/m1.sql", _marker("SSC-EWI-SSIS0001", "COMPONENT 'A' 1 NOT SUPPORTED"))
            _sql(unit, "dbt_a/models/m2.sql", _marker("SSC-EWI-SSIS0001", "COMPONENT 'B' 2 NOT SUPPORTED"))
            _sql(unit, "dbt_a/models/m3.sql", _marker("SSC-EWI-SSIS9999", "NEW CODE"))
            r = run_prepass(unit, apply_library_entries=False)

            by_file = {e["file"]: e for e in r["residual"]}
            e = by_file["orch.sql"]
            self.assertEqual(e["class"], d.AGENT_FIXABLE)
            self.assertEqual(e["pattern"], "ssis0004:scripttask")
            self.assertEqual(len(e["block_hash"]), 12)
            self.assertEqual(e["reason"], "hard_ewi")
            self.assertEqual(by_file["dbt_a/models/m3.sql"]["reason"], "unknown")

            self.assertEqual(r["summary"]["by_code"]["SSC-EWI-SSIS0001"], 2)
            self.assertEqual(r["summary"]["by_class"][d.UNKNOWN], 1)
            dup = r["summary"]["duplicate_shapes"]
            self.assertEqual([x["count"] for x in dup], [2])
            self.assertEqual(dup[0]["code"], "SSC-EWI-SSIS0001")

            self.assertEqual(r["dbt_residual"]["dbt_a"]["markers"], 3)
            on_disk = json.loads((unit / "stabilization" / "planning" / "prepass_receipt.json").read_text())
            self.assertEqual(on_disk["summary"], r["summary"])

    def test_early_exit_receipt_has_empty_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            unit = Path(tmp)
            _sql(unit, "pkg.sql", "SELECT 1;\n")
            r = run_prepass(unit, apply_library_entries=False)
            self.assertEqual(r["summary"], {"by_code": {}, "by_class": {}, "duplicate_shapes": []})
            self.assertEqual(r["dbt_residual"], {})


class TestInitCarriesClass(unittest.TestCase):
    def _init(self, receipt: dict, scan: dict) -> dict:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        unit = Path(tmp.name)
        write_json(unit / "planning" / "scan.json", scan)
        write_json(unit / "planning" / "prepass_receipt.json", receipt)
        res = run_track_status("init", str(unit / "planning" / "scan.json"))
        self.assertEqual(res.returncode, 0, res.stderr)
        return load_json(unit / "tracking" / "session_status.json")

    def _scan(self) -> dict:
        scan = minimal_scan()
        scan["statements"] = [
            {
                "name": "public.wf_residual",
                "elements": [{"name": "el_residual", "issues": [{"code": "SSC-EWI-SSIS0050", "description": ""}]}],
            }
        ]
        return scan

    def test_old_receipt_without_class_still_gets_residual_class(self) -> None:
        receipt = {
            "early_exit": False,
            "markers_in": 1,
            "markers_out": 1,
            "residual": [{"file": "public/wf_residual.sql", "codes": ["SSC-EWI-SSIS0050"]}],
        }
        el = self._init(receipt, self._scan())["elements"][0]
        self.assertEqual(el["status"], "pending")
        self.assertEqual(el["residual_class"], d.NEEDS_BINDING)

    def test_receipt_class_is_used_and_status_is_unchanged(self) -> None:
        receipt = {
            "early_exit": False,
            "markers_in": 1,
            "markers_out": 1,
            "residual": [
                {"file": "public/wf_residual.sql", "codes": ["SSC-EWI-SSIS0050"], "class": d.CONVERTER_OWNED}
            ],
        }
        el = self._init(receipt, self._scan())["elements"][0]
        self.assertEqual(el["residual_class"], d.CONVERTER_OWNED)
        self.assertEqual(el["status"], "pending")

    def test_dbt_project_is_annotated_but_status_stays_pending(self) -> None:
        scan = minimal_scan()
        scan["dbt_projects"] = [
            {"name": "dirty", "path": "dbt_dirty"},
            {"name": "clean", "path": "dbt_clean"},
        ]
        receipt = {
            "early_exit": False,
            "markers_in": 2,
            "markers_out": 2,
            "residual": [{"file": "dbt_dirty/models/m.sql", "codes": ["SSC-EWI-SSIS0001"]}],
            "dbt_residual": {
                "dbt_dirty": {
                    "markers": 2,
                    "files": ["dbt_dirty/models/m.sql"],
                    "codes": {"SSC-EWI-SSIS0001": 2},
                    "classes": {d.AGENT_FIXABLE: 2},
                }
            },
        }
        projs = {p["name"]: p for p in self._init(receipt, scan)["dbt_projects"]}
        self.assertEqual(projs["dirty"]["status"], "pending")
        self.assertEqual(projs["dirty"]["prepass_disposition"], "residual")
        self.assertEqual(projs["dirty"]["residual_markers"], 2)
        self.assertEqual(projs["dirty"]["residual_codes"], ["SSC-EWI-SSIS0001"])
        self.assertEqual(projs["dirty"]["residual_class"], d.AGENT_FIXABLE)
        self.assertEqual(projs["clean"]["status"], "pending")
        self.assertEqual(projs["clean"]["prepass_disposition"], "no_residual_markers")

    def test_old_receipt_without_dbt_residual_is_regrouped_from_residual(self) -> None:
        scan = minimal_scan()
        scan["dbt_projects"] = [
            {"name": "dirty", "path": "dbt_dirty"},
            {"name": "clean", "path": "dbt_clean"},
        ]
        receipt = {
            "early_exit": False,
            "markers_in": 1,
            "markers_out": 1,
            "residual": [{"file": "dbt_dirty/models/m.sql", "codes": ["SSC-EWI-SSIS0001"]}],
        }
        projs = {p["name"]: p for p in self._init(receipt, scan)["dbt_projects"]}
        self.assertEqual(projs["dirty"]["prepass_disposition"], "residual")
        self.assertEqual(projs["dirty"]["residual_markers"], 1)
        self.assertEqual(projs["dirty"]["residual_class"], d.AGENT_FIXABLE)
        self.assertEqual(projs["clean"]["prepass_disposition"], "no_residual_markers")

    def test_gate_only_receipt_leaves_dbt_projects_untouched(self) -> None:
        proj = self._init({"early_exit": False}, minimal_scan())["dbt_projects"][0]
        self.assertNotIn("prepass_disposition", proj)


class TestDispositionReport(unittest.TestCase):
    def test_aggregates_receipts_across_units(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, texts in {
                "u1": [("SSC-EWI-SSIS0050", "PARAMETER 'A' 1")],
                "u2": [("SSC-EWI-SSIS0050", "PARAMETER 'B' 2"), ("SSC-EWI-SSIS9999", "NEW")],
                "u3": [],
            }.items():
                unit = root / name
                _sql(unit, "p.sql", "".join(_marker(c, t) for c, t in texts) or "SELECT 1;\n")
                run_prepass(unit, apply_library_entries=False)
            # a stale copy inside the snapshot must not be counted
            snap = root / "u1" / "stabilization" / "original" / "stabilization" / "planning"
            snap.mkdir(parents=True)
            (snap / "prepass_receipt.json").write_text("{\"residual\": [{\"codes\": [\"SSC-EWI-1\"]}]}")

            rep = build_report(root)
            self.assertEqual(rep["units"], 3)
            self.assertEqual(rep["early_exit_units"], 1)
            self.assertEqual(rep["residual_markers"], 3)
            self.assertEqual(rep["by_class"], {d.NEEDS_BINDING: 2, d.UNKNOWN: 1})
            self.assertAlmostEqual(rep["unknown_share"], 0.3333, places=3)
            top = rep["by_code"][0]
            self.assertEqual((top["code"], top["markers"], top["units"]), ("SSC-EWI-SSIS0050", 2, 2))
            self.assertEqual(rep["distinct_exact_blocks"], 3)
            self.assertEqual(rep["shapes_in_multiple_units"], 1)

    def test_by_code_class_is_the_class_of_the_code_not_of_the_marker(self) -> None:
        fdm, ewi = "SSC-FDM-TS0186", "SSC-EWI-SSIS0004"
        for order in ([fdm, ewi], [ewi, fdm]):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                receipt = {
                    "residual": [
                        {"file": "p.sql", "codes": order, "class": d.AGENT_FIXABLE},
                        {"file": "q.sql", "codes": [fdm], "class": d.INFORMATIONAL},
                    ]
                }
                write_json(root / "u1" / "stabilization" / "planning" / "prepass_receipt.json", receipt)
                classes = {row["code"]: row["class"] for row in build_report(root)["by_code"]}
                self.assertEqual(classes[fdm], d.INFORMATIONAL)
                self.assertEqual(classes[ewi], d.AGENT_FIXABLE)

    def test_empty_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rep = build_report(Path(tmp))
            self.assertEqual(rep["units"], 0)
            self.assertEqual(rep["unknown_share"], 0.0)


if __name__ == "__main__":
    unittest.main()
