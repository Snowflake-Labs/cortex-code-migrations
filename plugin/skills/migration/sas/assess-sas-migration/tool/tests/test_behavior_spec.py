"""Tests for the behavior-risk rule spec and its synthetic fixture (stdlib only, fast).

The fixture (fixtures/behavior_risk) is a SAS job over 8 rows that tie on the sort keys. Its
comments are deliberately neutral so a converter gets no hint; oracle/ holds the expected
findings and each output as SAS writes it, derived by hand (sampled omits the random columns).

Run from the tool dir:
    python3 -m unittest discover -s tests
"""

import json
import re
import sys
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOL))

from sas_analyzer import behavior  # noqa: E402

SPEC = TOOL.parents[1] / 'references' / 'behavior-risk-rules.md'
CASE = Path(__file__).resolve().parent / 'fixtures' / 'behavior_risk'

RULE_ROW = re.compile(r'^\| `([A-Z0-9_]+)` \| (ORD|NR|DEF) \| (SAS_DET|BOTH_NONDET) \|', re.M)


def spec_rules():
    """Rule ID -> (family, parity) from the spec's rules table."""
    return {m.group(1): (m.group(2), m.group(3)) for m in RULE_ROW.finditer(SPEC.read_text(encoding='utf-8'))}


class SpecTests(unittest.TestCase):
    def test_spec_lists_rules_with_family_prefix(self):
        rules = spec_rules()
        self.assertGreaterEqual(len(rules), 18)
        for rule, (family, _) in rules.items():
            self.assertTrue(rule.startswith(family + '_'), rule)

    def test_code_rules_match_spec(self):
        rules = spec_rules()
        self.assertEqual(set(behavior.RULES), set(rules))
        for rule, r in behavior.RULES.items():
            self.assertEqual(rules.get(rule), (r.family, r.parity), rule)
            self.assertLessEqual(len(r.directive), 160, rule)

    def test_fixture_findings_use_spec_rules_and_real_lines(self):
        expected = json.loads((CASE / 'oracle' / 'expected_findings.json').read_text(encoding='utf-8'))
        source = (CASE / 'fixture' / 'sas' / expected['file']).read_text(encoding='utf-8').split('\n')
        rules = spec_rules()
        for f in expected['present']:
            self.assertIn(f['rule'], rules)
            self.assertIn(f['severity'], ('HIGH', 'MEDIUM', 'LOW'))
            self.assertTrue(source[f['line'] - 1].strip(), f)
        for line in expected['absent_lines']:
            self.assertTrue(source[line - 1].strip(), line)

    def test_oracle_outputs_match_input_rows(self):
        rows = (CASE / 'fixture' / 'data' / 'txn.csv').read_text(encoding='utf-8').strip().split('\n')[1:]
        for name in ('reordered', 'prev_amt', 'banded', 'flagged', 'sampled', 'acct_counts'):
            out = (CASE / 'oracle' / 'expected' / f'{name}.csv').read_text(encoding='utf-8').strip().split('\n')
            self.assertEqual(len(out) - 1, len(rows), name)


if __name__ == '__main__':
    unittest.main()
