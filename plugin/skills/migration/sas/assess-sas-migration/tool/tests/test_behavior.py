"""Unit tests for behavior.py (stdlib only, fast).

Run from the tool dir:
    python3 -m unittest discover -s tests
"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sas_analyzer import behavior  # noqa: E402
from sas_analyzer.behavior import split_statements  # noqa: E402


def found(src):
    return [(f.rule, f.severity, f.line) for f in behavior.analyze(src)]


def rules(src):
    return [f.rule for f in behavior.analyze(src)]


class StatementTests(unittest.TestCase):
    def test_comments_and_strings_do_not_split_or_match(self):
        stmts = split_statements("/* proc sort nodupkey; */\nx = 'a;b';\n* star; y = 1;\n")
        self.assertEqual([(s.line, s.text) for s in stmts], [(2, "x = '___'"), (3, 'y = 1')])

    def test_datalines_are_skipped(self):
        stmts = split_statements("data a; input x; datalines;\n1;2\n;\nrun;\n")
        self.assertEqual([s.text for s in stmts], ['data a', 'input x', 'datalines', 'run'])


class NodupkeyTests(unittest.TestCase):
    def test_source_input_is_high(self):
        self.assertEqual(found("proc sort data=lib.t out=a nodupkey; by k; run;"),
                         [('ORD_NODUPKEY', 'HIGH', 1)])

    def test_inherited_inner_key_is_medium(self):
        src = "proc sort data=lib.t out=a; by k d; run;\nproc sort data=a out=b nodupkey; by k; run;"
        self.assertEqual(found(src), [('ORD_NODUPKEY', 'MEDIUM', 2)])

    def test_keep_only_by_vars_is_low(self):
        self.assertEqual(found("proc sort data=lib.t out=a(keep=k) nodupkey; by k; run;"),
                         [('ORD_NODUPKEY', 'LOW', 1)])

    def test_noequals_and_sql_input_are_both_nondet(self):
        f = behavior.analyze("proc sort data=lib.t out=a nodupkey noequals; by k; run;")[0]
        self.assertEqual(f.parity, 'BOTH_NONDET')
        f = behavior.analyze("proc sql; create table s as select * from lib.t; quit;\n"
                             "proc sort data=s out=a nodupkey; by k; run;")[0]
        self.assertEqual((f.parity, f.severity), ('BOTH_NONDET', 'HIGH'))

    def test_global_nosortequals(self):
        f = behavior.analyze("options nosortequals;\nproc sort data=lib.t out=a nodupkey; by k; run;")[0]
        self.assertEqual(f.parity, 'BOTH_NONDET')

    def test_unknown_work_input_is_medium(self):
        self.assertEqual(found("proc sort data=made_elsewhere nodupkey; by k; run;"),
                         [('ORD_NODUPKEY', 'MEDIUM', 1)])

    def test_plain_sort_has_no_finding(self):
        self.assertEqual(found("proc sort data=lib.t out=a; by k; run;"), [])


class NoduprecTests(unittest.TestCase):
    def test_noduprecs(self):
        self.assertEqual(rules("proc sort data=lib.t noduprecs; by k; run;"), ['ORD_NODUPREC'])
        self.assertEqual(rules("proc sort data=lib.t nodup; by k; run;"), ['ORD_NODUPREC'])

    def test_by_all_is_distinct(self):
        self.assertEqual(rules("proc sort data=lib.t nodup; by _all_; run;"), [])


class FirstLastTests(unittest.TestCase):
    def test_sorted_only_by_by_var_is_high(self):
        src = ("proc sort data=lib.t out=s; by k; run;\n"
               "data o; set s; by k; if last.k; run;")
        self.assertEqual(found(src), [('ORD_FIRST_LAST', 'HIGH', 2)])

    def test_inner_by_key_is_low(self):
        src = ("proc sort data=lib.t out=s; by k descending ts; run;\n"
               "data o; set s; by k descending ts; if first.k; run;")
        self.assertEqual(found(src), [('ORD_FIRST_LAST', 'LOW', 2)])

    def test_inner_sort_key_is_low(self):
        src = ("proc sort data=lib.t out=s; by k ts; run;\n"
               "data o; set s; by k; if first.k; run;")
        self.assertEqual(found(src), [('ORD_FIRST_LAST', 'LOW', 2)])

    def test_sql_order_by_is_provenance(self):
        src = ("proc sql; create table s as select * from lib.t order by a.k, a.ts; quit;\n"
               "data o; set s; by k; if first.k; run;")
        self.assertEqual(found(src), [('ORD_FIRST_LAST', 'LOW', 2)])

    def test_unknown_input_is_medium(self):
        self.assertEqual(found("data o; set elsewhere; by k; if first.k; run;"),
                         [('ORD_FIRST_LAST', 'MEDIUM', 1)])

    def test_one_finding_per_step(self):
        src = "data o; set lib.t; by k; if first.k then c = 0; if last.k; run;"
        self.assertEqual(rules(src), ['ORD_FIRST_LAST'])


class CarryAndRowposTests(unittest.TestCase):
    def test_sum_statement_lag_and_valued_retain(self):
        self.assertEqual(rules("data o; set lib.t; total + amt; run;"), ['ORD_CARRY'])
        self.assertEqual(rules("data o; set lib.t; p = lag(x); run;"), ['ORD_CARRY'])
        self.assertEqual(rules("data o; retain n 0; set lib.t; n = n + 1; run;"), ['ORD_CARRY'])

    def test_column_order_retain_is_not_carry(self):
        self.assertEqual(rules("data o; retain b a c; set lib.t; run;"), [])

    def test_assignment_with_plus_is_not_a_sum_statement(self):
        self.assertEqual(rules("data o; set lib.t; y = x + 1; run;"), [])

    def test_n_beyond_initialisation(self):
        self.assertEqual(rules("data o; set lib.t; if _n_ = 1 then flag = 1; run;"), [])
        self.assertEqual(rules("data o; set lib.t; row = _n_; run;"), ['ORD_ROWPOS'])
        self.assertEqual(rules("data o; set lib.t; id = monotonic(); run;"), ['ORD_ROWPOS'])

    def test_obs_options(self):
        self.assertEqual(rules("data o; set lib.t(obs=10); run;"), ['ORD_ROWPOS'])
        self.assertEqual(rules("data o; set lib.t(obs=0); run;"), [])
        self.assertEqual(rules("proc print data=lib.t(obs=50); run;"), [])
        self.assertEqual(rules("proc sql outobs=5; create table a as select * from lib.t; quit;"),
                         ['ORD_ROWPOS'])


class MergeTests(unittest.TestCase):
    def test_merge_without_by(self):
        self.assertEqual(found("data o; merge a b; run;"), [('ORD_MERGE_NO_BY', 'HIGH', 1)])

    def test_merge_with_no_unique_side(self):
        self.assertEqual(rules("data o; merge lib.a lib.b; by k; run;"), ['ORD_MERGE_M2M'])

    def test_side_made_unique_suppresses(self):
        src = "proc sort data=lib.b out=b nodupkey; by k; run;\ndata o; merge lib.a b; by k; run;"
        self.assertEqual(rules(src), ['ORD_NODUPKEY'])
        src = "proc sql; create table b as select k, sum(x) as s from lib.b group by k; quit;\n" \
              "data o; merge lib.a b; by k; run;"
        self.assertEqual(rules(src), [])
        src = "data b; set lib.b; by k; if last.k; run;\ndata o; merge lib.a b; by k; run;"
        self.assertEqual(rules(src), ['ORD_FIRST_LAST'])


class IntoTests(unittest.TestCase):
    def test_scalar_into_without_order(self):
        self.assertEqual(found("proc sql noprint; select x into :v from lib.t where k = 1; quit;"),
                         [('ORD_INTO_FIRST', 'LOW', 1)])
        self.assertEqual(found("proc sql; select count(*), g into :n, :g from lib.t group by g; quit;"),
                         [('ORD_INTO_FIRST', 'MEDIUM', 1)])
        self.assertEqual(found("proc sql; select n into :a1 - :a9 from lib.t; quit;"),
                         [('ORD_INTO_FIRST', 'LOW', 1)])

    def test_order_by_or_aggregate_only_is_deterministic(self):
        self.assertEqual(rules("proc sql; select x into :v from lib.t order by x; quit;"), [])
        self.assertEqual(rules("proc sql; select max(d), count(*) into :a, :b from lib.t; quit;"), [])

    def test_list_forms_are_low(self):
        self.assertEqual(found("proc sql; select x into :v separated by ' ' from lib.t; quit;"),
                         [('ORD_INTO_FIRST', 'LOW', 1)])
        self.assertEqual(found("proc sql; select count(*), n into :c, :n1- from lib.t; quit;"),
                         [('ORD_INTO_FIRST', 'LOW', 1)])

    def test_label_text_is_not_into(self):
        self.assertEqual(rules("data o; set lib.t; label b = 'Into: BAD'; run;"), [])


class ValueTests(unittest.TestCase):
    def test_random(self):
        self.assertEqual(rules("data o; set lib.t; r = ranuni(42); run;"), ['NR_RANDOM'])
        self.assertEqual(rules("data o; call streaminit(1); r = rand('uniform'); run;"), ['NR_RANDOM', 'NR_RANDOM'])
        self.assertEqual(rules("proc surveyselect data=lib.t out=s n=10; run;"), ['NR_RANDOM'])

    def test_clock(self):
        self.assertEqual(found("%let d = %sysfunc(today(), date9.);\n%put &d;"), [('NR_CLOCK', 'LOW', 1)])
        self.assertEqual(found("%let d = %sysfunc(today(), date9.);\ndata o; set lib.t; where dt < \"&d\"d; run;"),
                         [('NR_CLOCK', 'MEDIUM', 1)])
        self.assertEqual(found("data _null_; call symput('ym', put(today(), yymmn6.)); run;\n"
                               "libname out \"/data/&ym\";"), [('NR_CLOCK', 'MEDIUM', 1)])
        self.assertEqual(found("data o; set lib.t; run_dt = today(); run;"), [('NR_CLOCK', 'LOW', 1)])
        self.assertEqual(found("data o; set lib.t; if d > today() - 5; run;"), [('NR_CLOCK', 'MEDIUM', 1)])
        self.assertEqual(rules("%put now %sysfunc(time(), time.);"), [])
        self.assertEqual(rules("data _null_; put 'today()'; run;"), [])
        sql = "proc sql; create table a as select today() - d as age from lib.t a {} ; quit;"
        self.assertEqual(found(sql.format('left join lib.u b on a.k = b.k')), [('NR_CLOCK', 'LOW', 1)])
        sql = "proc sql; create table a as select * from lib.t where d > today() - 5; quit;"
        self.assertEqual(found(sql), [('NR_CLOCK', 'MEDIUM', 1)])

    def test_statement_text_has_no_comments(self):
        f = behavior.analyze("data o; set lib.t; by k;\n/* keep latest */ if last.k; run;")[0]
        self.assertEqual(f.statement, 'if last.k')

    def test_dir_listing_and_output_files(self):
        self.assertEqual(rules("data _null_; set lib.t; file '/out/x.txt'; put a; run;"), ['ORD_OUTPUT_FILE'])
        self.assertEqual(rules("data _null_; set lib.t; file print; put a; run;"), [])
        self.assertEqual(rules("filename m email to='a@b.c';\ndata _null_; set lib.t; file m; put a; run;"), [])
        self.assertEqual(rules("data _null_; file '/out/x.xml'; put '<a/>'; run;"), [])
        self.assertEqual(rules("proc export data=lib.t outfile='x.csv' dbms=csv; run;"), ['ORD_OUTPUT_FILE'])


class DefectTests(unittest.TestCase):
    def test_missed_retain_reset_and_accumulate(self):
        src = "data o; set lib.t; by k; if first.k then n = 0; n = n + 1; run;"
        self.assertIn(('DEF_MISSED_RETAIN', 'HIGH', 1), found(src))

    def test_retained_or_sum_statement_is_not_missed(self):
        src = "data o; set lib.t; by k; retain n; if first.k then n = 0; n = n + 1; run;"
        self.assertNotIn('DEF_MISSED_RETAIN', rules(src))
        src = "data o; set lib.t; by k; if first.k then n = 0; n + 1; run;"
        self.assertNotIn('DEF_MISSED_RETAIN', rules(src))

    def test_set_on_first_and_read_later(self):
        src = "data o; set lib.t; by k;\nif first.k then start = d;\ndur = d - start; run;"
        self.assertIn(('DEF_MISSED_RETAIN', 'HIGH', 3), found(src))

    def test_plain_self_update_is_not_a_defect(self):
        self.assertEqual(rules("data o; set lib.t; amt = amt * 1.1; run;"), [])

    def test_retained_accumulator_without_reset(self):
        src = "data o; set lib.t; by k; retain tot 0; tot = tot + amt; if last.k; run;"
        self.assertIn('DEF_RETAIN_NO_RESET', rules(src))
        src = "data o; set lib.t; by k; tot + amt; if last.k; run;"
        self.assertIn('DEF_RETAIN_NO_RESET', rules(src))
        src = "data o; set lib.t; by k; if first.k then tot = 0; tot + amt; run;"
        self.assertNotIn('DEF_RETAIN_NO_RESET', rules(src))

    def test_retain_leak(self):
        src = "data o; retain k flag d; set lib.t; if amt > 8 then flag = 'Y'; run;"
        self.assertIn(('DEF_RETAIN_LEAK', 'LOW', 1), found(src))
        src = "data o; retain k flag d; set lib.t; flag = (amt > 8); run;"
        self.assertNotIn('DEF_RETAIN_LEAK', rules(src))

    def test_conditional_lag(self):
        self.assertIn('DEF_CONDITIONAL_LAG', rules("data o; set lib.t; if c = 'X' then p = lag(a); run;"))
        self.assertIn('DEF_CONDITIONAL_LAG',
                      rules("data o; set lib.t; if c then do; p = lag(a); end; run;"))
        self.assertNotIn('DEF_CONDITIONAL_LAG', rules("data o; set lib.t; p = lag(a); run;"))
        self.assertNotIn('DEF_CONDITIONAL_LAG',
                         rules("data o; set lib.t; do i = 1 to 3; p = lag(a); end; run;"))

    def test_implicit_length(self):
        src = "data o; set lib.t;\nif a < 5 then b = 'LOW';\nelse b = 'MEDIUM'; run;"
        self.assertIn(('DEF_IMPLICIT_LENGTH', 'LOW', 3), found(src))
        cols = {'lib.t': ['a']}
        self.assertIn(('DEF_IMPLICIT_LENGTH', 'MEDIUM', 3),
                      [(f.rule, f.severity, f.line) for f in behavior.analyze(src, cols)])
        src = "data o; set lib.t; length b $ 6; if a < 5 then b = 'LOW'; else b = 'MEDIUM'; run;"
        self.assertNotIn('DEF_IMPLICIT_LENGTH', rules(src))
        src = "data o; set lib.t; if a then b = 'Transaction'; else b = 'Other'; run;"
        self.assertNotIn('DEF_IMPLICIT_LENGTH', rules(src))
        # an input variable already has its length
        src = "data o; set lib.t; s = upcase(s); if s = 'A' then s = 'AB'; if t then s = 'LONGER VALUE'; run;"
        self.assertNotIn('DEF_IMPLICIT_LENGTH', rules(src))
        src = "data o; set lib.t; if s = 'A' then s = 'B'; else s = 'LONGER'; run;"
        self.assertNotIn('DEF_IMPLICIT_LENGTH', rules(src))

    def test_column_rules_need_metadata(self):
        src = "data o; merge lib.a lib.b; by k; if x > 1 then w = w / 2; run;"
        self.assertNotIn('DEF_MERGE_OVERWRITE', rules(src))
        f = [x.rule for x in behavior.analyze(src, {'lib.a': ['k', 'w'], 'lib.b': ['k', 'x']})]
        self.assertIn('DEF_MERGE_OVERWRITE', f)
        src = "data o; set lib.a lib.b; if missing(v1) then v1 = v2; run;"
        f = [x.rule for x in behavior.analyze(src, {'lib.a': ['id', 'v1'], 'lib.b': ['id', 'v2']})]
        self.assertIn('DEF_SET_CONCAT_RETAIN', f)


class FixtureTests(unittest.TestCase):
    def test_fixture_findings_match_oracle(self):
        case = Path(__file__).resolve().parent / 'fixtures' / 'behavior_risk'
        exp = json.loads((case / 'oracle' / 'expected_findings.json').read_text(encoding='utf-8'))
        src = (case / 'fixture' / 'sas' / exp['file']).read_text(encoding='utf-8')
        got = {(f.rule, f.line, f.severity) for f in behavior.analyze(src)}
        want = {(f['rule'], f['line'], f['severity']) for f in exp['present']}
        self.assertEqual(got, want)


class CalibrationRound2Tests(unittest.TestCase):
    """Patterns hand-labelled as false positives in the multi-customer sample."""

    def test_nodupkey_input_keep_only_by_vars(self):
        self.assertEqual(found("proc sort data=lib.t(keep=a b) out=s nodupkey; by a b; run;"),
                         [('ORD_NODUPKEY', 'LOW', 1)])

    def test_proc_outputs_are_unique_on_their_keys(self):
        for proc in ("proc summary data=lib.t nway; class k; var x; output out=u sum=; run;",
                     "proc means data=lib.t noprint; by k; var x; output out=u mean=; run;",
                     "proc freq data=lib.t; tables k / out=u; run;",
                     "proc transpose data=lib.t out=u; by k; var x; run;",
                     "proc sql; create table u as select distinct k from lib.t; quit;"):
            self.assertEqual(rules(proc + "\ndata o; merge lib.a u; by k; run;"), [], proc)

    def test_merge_keys_only_and_anti_join(self):
        self.assertEqual(rules("data o; merge lib.a lib.b(keep=k in=b); by k; run;"), [])
        self.assertEqual(rules("data o; merge lib.a(in=a) lib.b(in=b); by k; if b and not a; run;"), [])
        self.assertEqual(found("data o; merge lib.a lib.b; by k; run;"), [('ORD_MERGE_M2M', 'LOW', 1)])

    def test_sort_without_data_uses_last_dataset(self):
        src = "data w; set lib.t; run;\nproc sort nodupkey; by k; run;\ndata o; merge lib.a w; by k; run;"
        self.assertEqual(rules(src), ['ORD_NODUPKEY'])

    def test_macro_named_dataset_keeps_its_sort(self):
        src = ("proc sort data=lib.t out=s_&ym.; by k d; run;\n"
               "data o; set s_&ym.; by k; if first.k; run;")
        self.assertEqual(found(src), [('ORD_FIRST_LAST', 'LOW', 2)])

    def test_group_size_test_and_unique_input(self):
        self.assertEqual(rules("data o; set lib.t; by k; if first.k and last.k then single = 1; run;"), [])
        src = "proc sort data=lib.t out=u nodupkey; by k; run;\ndata o; set u; by k; if first.k; run;"
        self.assertEqual(rules(src), ['ORD_NODUPKEY'])

    def test_retain_constants_and_single_iteration(self):
        self.assertEqual(rules("data f; retain fmtname 'f_x' type 'n'; set lib.t; start = k; run;"), [])
        self.assertEqual(rules("data _null_; retain n 0; n = n + 1; call symput('n', n); run;"), [])

    def test_symput_macro_array_is_low(self):
        self.assertEqual(found("data _null_; set lib.t; call symputx('v'||left(_n_), x); run;"),
                         [('ORD_ROWPOS', 'LOW', 1)])


class DefectRound2Tests(unittest.TestCase):
    """Suspected-defect patterns hand-labelled as false positives in the multi-customer sample."""

    def test_numbered_range_retain(self):
        src = "data o; set lib.t; by k; retain m0-m3 0; if first.k then m2 = 0; m2 = m2 + 1; run;"
        self.assertNotIn('DEF_MISSED_RETAIN', rules(src))

    def test_by_variable_is_from_input(self):
        src = "data o; set lib.t; by p; if first.p then p = 1; q = p; run;"
        self.assertNotIn('DEF_MISSED_RETAIN', rules(src))

    def test_same_row_build_is_not_a_missed_retain(self):
        src = ("data o; set lib.t; by k; if first.k then x = ''; if m ne '' then x = m;\n"
               "x = strip(x) || y; run;")
        self.assertNotIn('DEF_MISSED_RETAIN', rules(src))

    def test_leak_skips_input_variables_and_full_if_else(self):
        src = "data o; retain k g d e; set lib.t; if substr(g, 1, 1) = 'A' then g = 'B'; run;"
        self.assertNotIn('DEF_RETAIN_LEAK', rules(src))
        src = "data o; retain k g d e; set lib.t; if a then g = 'X'; else g = 'Y'; run;"
        self.assertNotIn('DEF_RETAIN_LEAK', rules(src))

    def test_whole_file_accumulator_is_intentional(self):
        src = "data o; set lib.t; by k; retain id 0; id = id + 1; run;"
        self.assertNotIn('DEF_RETAIN_NO_RESET', rules(src))
        src = "data o; set lib.t end=eof; by k; n + 1; if eof then call symput('n', n); run;"
        self.assertNotIn('DEF_RETAIN_NO_RESET', rules(src))   # a total read only at end-of-file

    def test_empty_literal_has_length_one(self):
        src = "data o; set lib.t; if a then f = ''; else f = '.'; run;"
        self.assertNotIn('DEF_IMPLICIT_LENGTH', rules(src))


class Round3Tests(unittest.TestCase):
    """Second hand-labelled sample (after round-2 fixes)."""

    def test_n_inside_identifier_is_not_n(self):
        self.assertEqual(rules("data o; set lib.t; annee_n_2 = &exercice; run;"), [])

    def test_row_counts_and_existence_tests(self):
        self.assertEqual(rules("data _null_; set lib.t end=slut; if slut then call symput('n', (_n_ + 2)); run;"), [])
        self.assertEqual(rules("data o; infile f; input x; if _n_ > 1; run;"), [])

    def test_outobs_after_order_by_is_low(self):
        self.assertEqual(found("proc sql outobs=10; create table t as select * from lib.a order by s desc; quit;"),
                         [('ORD_ROWPOS', 'LOW', 1)])

    def test_row_numbering_is_low_but_positional_reads_are_medium(self):
        self.assertEqual(found("data o; set lib.t; row = _n_; run;"), [('ORD_ROWPOS', 'LOW', 1)])
        self.assertEqual(found("data o; merge lib.t lib.t(firstobs=2 rename=(x=nx)); run;"),
                         [('ORD_MERGE_NO_BY', 'HIGH', 1), ('ORD_ROWPOS', 'MEDIUM', 1)])
        self.assertEqual(found("data o; set lib.t(obs=5); run;"), [('ORD_ROWPOS', 'LOW', 1)])

    def test_carry_is_low(self):
        self.assertEqual(found("data o; set lib.t; total + amt; run;"), [('ORD_CARRY', 'LOW', 1)])

    def test_nodupkey_by_all_and_producer_keep(self):
        self.assertEqual(rules("proc sort data=lib.t out=a nodupkey; by _all_; run;"), [])
        src = "data w; set lib.t; keep k; run;\nproc sort data=w out=a nodupkey; by k; run;"
        self.assertEqual(found(src), [('ORD_NODUPKEY', 'LOW', 2)])
        src = "data w(keep=k); set lib.t; run;\nproc sort data=w out=a nodupkey; by k; run;"
        self.assertEqual(found(src), [('ORD_NODUPKEY', 'LOW', 2)])
        src = ("data one; set lib.t; by k; if first.k and last.k; run;\n"
               "proc sort data=one out=a nodupkey; by k; run;")
        self.assertNotIn('ORD_NODUPKEY', rules(src))

    def test_let_alias_resolves_dataset(self):
        src = ("%let _input1 = work.srt;\nproc sort data=lib.t out=srt; by k d; run;\n"
               "data o; set &_input1; by k; if first.k; run;")
        self.assertEqual(found(src), [('ORD_FIRST_LAST', 'LOW', 3)])

    def test_scaffolding_macro_bodies_are_ignored(self):
        src = "%macro etls_createHandle;\ndata x; startTime = datetime(); run;\n%mend;"
        self.assertEqual(rules(src), [])

    def test_sum_after_else_counts_as_retain(self):
        src = "data o; set lib.t; by k; if first.k then n = 1; else n + 1; run;"
        self.assertNotIn('DEF_MISSED_RETAIN', rules(src))
        # a sum statement under ELSE in a BY step with LAST. must not crash the no-reset check
        src = "data o; set lib.t; by k; if x then y = 1; else tot + amt; if last.k; run;"
        self.assertIn('DEF_RETAIN_NO_RESET', rules(src))

    def test_explicitly_retained_counter_is_not_a_leak(self):
        src = "data o; retain k num d e; retain num 0; set lib.t; if x then num = num + 1; run;"
        self.assertNotIn('DEF_RETAIN_LEAK', rules(src))


class ScoreIntegrationTests(unittest.TestCase):
    SRC = "proc sort data=lib.t out=a nodupkey; by k; run;\ndata o; set a; x = 1; run;"

    def _assess(self, with_findings):
        from sas_analyzer import SASParser, ComplexityScorer, TierClassifier
        script = SASParser().parse(self.SRC)
        if with_findings:
            script.behavior_findings = [f.as_dict() for f in behavior.analyze(self.SRC)]
        return ComplexityScorer().score_script(script), TierClassifier().classify_file(script)

    def test_overall_score_adds_behavior_score_only(self):
        (before, cb), (after, ca) = self._assess(False), self._assess(True)
        self.assertEqual(after['behavior_score'], 5)
        self.assertEqual(after['overall_score'] - before['overall_score'], 5)
        self.assertEqual((after['behavior_risk'], before['behavior_risk']), ('HIGH', 'NONE'))
        self.assertEqual(cb['tier_distribution'], ca['tier_distribution'])

    def test_classification_has_no_confidence_label(self):
        (_, cb), (_, ca) = self._assess(False), self._assess(True)
        self.assertNotIn('confidence', ca)
        self.assertEqual(cb, ca)          # behavior findings never change tiers


class ReportTests(unittest.TestCase):
    def _run(self, files):
        import subprocess
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'in').mkdir()
        for name, text in files.items():
            (tmp / 'in' / name).write_text(text)
        tool = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, str(tool / 'assess_sas.py'), str(tmp / 'in'), '--output', str(tmp / 'out')],
                             capture_output=True, text=True, encoding='utf-8', errors='replace')
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
        return tmp / 'out'

    def test_snippets_and_html_list_the_json_findings(self):
        out = self._run({'a.sas': "proc sort data=lib.t out=s nodupkey; by k; run;\n"
                                  "data o; set s; by k; if first.k then n = 0; n = n + 1; run;\n"
                                  "data p; set lib.t; d = today(); run;"})
        data = json.loads((out / 'assessment.json').read_text(encoding='utf-8'))
        fs = data['files'][0]['behavior_findings']
        listed = [f for f in fs if f['severity'] != 'LOW' or f['family'] == 'DEF']
        section = (out / 'behavior_section.md').read_text(encoding='utf-8')
        rows = [ln for ln in section.split('\n') if ln.startswith('| a.sas |')]
        self.assertEqual(len(rows), len(listed))
        for f in listed:
            self.assertIn(f"| a.sas | {f['line']} | `{f['rule']}` |", section)
        questions = (out / 'behavior_open_questions.md').read_text(encoding='utf-8')
        self.assertIn('line 2', questions)            # the missed RETAIN
        self.assertIn('lines 1', questions)           # NODUPKEY tie question
        html = (out / 'assessment_report.html').read_text(encoding='utf-8')
        self.assertIn('id="behavior"', html)
        self.assertIn('Behavior &amp; determinism risks', html)
        self.assertEqual(data['portfolio_summary']['behavior_summary']['suspected_defects'], 1)

    def test_no_findings_means_no_section(self):
        out = self._run({'a.sas': "data o; set lib.t; x = 1; run;"})
        self.assertEqual((out / 'behavior_section.md').read_text(encoding='utf-8').strip(), '')
        self.assertNotIn('id="behavior"', (out / 'assessment_report.html').read_text(encoding='utf-8'))


class CalibrationRegressionTests(unittest.TestCase):
    """False positives found running the rules over real SAS estates."""

    def test_reset_inside_first_do_block_counts(self):
        src = ("data o; set lib.t; by k; retain s; if first.k then do; s = 0; end;\n"
               "s = s + x; run;")
        self.assertNotIn('DEF_RETAIN_NO_RESET', rules(src))

    def test_reset_on_last_or_call_missing_counts(self):
        src = "data o; set lib.t; by k; retain s 0; s = s + x; if last.k then do; output; s = 0; end; run;"
        self.assertNotIn('DEF_RETAIN_NO_RESET', rules(src))
        src = "data o; set lib.t; by k; retain s; if first.k then call missing(s); s = sum(s, x); run;"
        self.assertNotIn('DEF_RETAIN_NO_RESET', rules(src))

    def test_n1_initialisation_block_is_not_a_missed_retain(self):
        src = ("data o; set lib.t; if _n_ = 1 then do; dsid = open('x'); n = attrn(dsid, 'nlobs');\n"
               "dsid = close(dsid); if n > 0 then x = 1; end; y = 2; run;")
        self.assertNotIn('DEF_MISSED_RETAIN', rules(src))

    def test_no_reset_is_one_finding_per_step(self):
        src = "data o; set lib.t; by k; retain a b 0; a = a + x; b = b + y; if last.k; run;"
        self.assertEqual(rules(src).count('DEF_RETAIN_NO_RESET'), 1)

    def test_single_var_or_macro_valued_retain_is_intentional(self):
        self.assertNotIn('DEF_RETAIN_LEAK', rules("data o; retain x; set lib.t; if a then x = 1; run;"))
        self.assertNotIn('DEF_RETAIN_LEAK',
                         rules("data o; retain k nk &maxkey; set lib.t; if a then nk = 1; run;"))

    def test_symput_row_count_is_not_row_position(self):
        self.assertEqual(rules("data _null_; set lib.t end=e; if e then call symput('n', _n_); run;"), [])
        self.assertEqual(rules("data _null_; set lib.t; call symputx('v'||left(_n_), x); run;"),
                         ['ORD_ROWPOS'])

    def test_di_studio_scaffolding_is_ignored(self):
        self.assertEqual(rules("%let etls_stepStartTime = %sysfunc(datetime(), datetime20.);"), [])
        self.assertEqual(rules("data _null_; set work.etls_contents(obs=1); run;"), [])

    def test_identical_clock_statements_report_once(self):
        self.assertEqual(rules("%let d = %sysfunc(today());\n%let d = %sysfunc(today());"), ['NR_CLOCK'])


class ScoreTests(unittest.TestCase):
    def test_caps_and_half_weight(self):
        fs = [{'rule': 'ORD_NODUPKEY', 'severity': 'HIGH', 'parity': 'SAS_DET'}] * 5
        self.assertEqual(behavior.behavior_score(fs), 15)
        fs = [{'rule': 'ORD_NODUPKEY', 'severity': 'HIGH', 'parity': 'BOTH_NONDET'}]
        self.assertEqual(behavior.behavior_score(fs), 2)
        fs = [{'rule': r, 'severity': 'HIGH', 'parity': 'SAS_DET'} for r in 'ABCDE']
        self.assertEqual(behavior.behavior_score(fs), 20)


if __name__ == '__main__':
    unittest.main()
