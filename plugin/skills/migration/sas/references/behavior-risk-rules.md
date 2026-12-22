# Behavior-Risk Rules (Shared Spec)

> © Snowflake Inc. Proprietary. See License-Skills for complete terms.

Maintainer and test spec for SAS constructs whose output depends on row order, on values that
cannot be reproduced, or on implicit DATA step behavior that often hides a SAS defect.
`assess-sas-migration/tool/sas_analyzer/behavior.py` is the executable implementation; a unit test
keeps the rule IDs in the table below and in the code identical. No skill step loads this file:
the CLI writes a one-line `directive` per finding into `assessment.json`, and the conversion skill
passes each block only its own directives.

## Why these matter

SAS reads a dataset in its physical order, so `PROC SORT` (default `EQUALS`), `FIRST.`/`LAST.`,
`RETAIN`, `LAG` and `_N_` are deterministic in SAS even when the keys tie. A Snowflake table has
no row order: a window ordered on tied keys returns any one of the tied rows, and it may change
between runs. Converted SQL is deterministic only when its ORDER BY ends with a key that is
unique per row -- `_SRC_ROW` (the source row number) or a business key the user names.

**Parity** says what the converted SQL must reproduce:

- `SAS_DET` -- SAS is deterministic; Snowflake must match it exactly (needs `_SRC_ROW` or a key).
- `BOTH_NONDET` -- SAS itself does not guarantee the result (`NOEQUALS`, PROC SQL without a unique
  ORDER BY); any valid result is acceptable, but the SQL must still be made stable.

**Severity** feeds the complexity score (HIGH 5, MEDIUM 2, LOW 0; at most 3 findings per rule,
total capped at 20; `BOTH_NONDET` counts half).

## Rules

| Rule | Family | Parity | Severity | Fires on | Does not fire on | Conversion directive |
|---|---|---|---|---|---|---|
| `ORD_NODUPKEY` | ORD | SAS_DET | HIGH if the input's known order adds no key beyond BY; MEDIUM if it adds keys or the input is built outside the file | `PROC SORT ... NODUPKEY` (no `DATA=`: the last dataset written) | `OUT=` or `DATA=` keeping only BY variables (LOW); `NOEQUALS` (parity BOTH_NONDET) | Keep the first row per BY key in input order: `QUALIFY ROW_NUMBER() OVER (PARTITION BY <by> ORDER BY <inherited keys>, _SRC_ROW) = 1` |
| `ORD_NODUPREC` | ORD | SAS_DET | MEDIUM | `PROC SORT ... NODUP / NODUPRECS` | `BY _ALL_` (equivalent to DISTINCT) | Removes only adjacent duplicates after sorting by BY: compare each row to the previous row ordered by `<by>, _SRC_ROW`; not DISTINCT |
| `ORD_FIRST_LAST` | ORD | SAS_DET | HIGH if the input is sorted only by the BY variables (or unordered) and other columns are kept; LOW if the sort has extra inner keys | `FIRST.x` / `LAST.x` | `first.x and last.x` (group size); input already unique on BY | Order the window by `<sort keys>, _SRC_ROW`; LAST. is the max of that order, not a DESC of the BY key |
| `ORD_CARRY` | ORD | SAS_DET | LOW (mostly counters read at end of file or per-group maxima) | `RETAIN` with an initial value on a variable the step assigns, sum statement `x + y`, `LAG`/`DIF` | RETAIN used only to reorder columns; retained constants; a step that reads no data (one iteration) | Running state: `... OVER (PARTITION BY <by> ORDER BY <sort keys>, _SRC_ROW ROWS UNBOUNDED PRECEDING)` |
| `ORD_ROWPOS` | ORD | SAS_DET | MEDIUM for FIRSTOBS= / POINT=; LOW for `_N_`, MONOTONIC(), OBS=, OUTOBS= | `_N_` beyond `_N_ = 1`, `MONOTONIC()`, `OBS=`/`FIRSTOBS=`/`POINT=` on a read, `OUTOBS=` | `OBS=0`, `OBS=MAX`, PROC PRINT, `_N_` as a row count (`CALL SYMPUT('n', _N_)`, END= / `_N_ > 1` tests), `_N_` inside a name | Row position is `ROW_NUMBER() OVER (ORDER BY _SRC_ROW)`; `OBS=n` is `ORDER BY _SRC_ROW LIMIT n` |
| `ORD_MERGE_M2M` | ORD | SAS_DET | LOW (uniqueness is usually business knowledge) | `MERGE ... ; BY` where no input is shown unique on the BY key in this file | an input made unique on the key by NODUPKEY, FIRST./LAST., SQL GROUP BY / DISTINCT, SUMMARY/MEANS, FREQ OUT=, TRANSPOSE BY; an input keeping only BY variables; `if b and not a` anti-joins | SAS pairs rows by position inside the key: join on `(key, ROW_NUMBER() OVER (PARTITION BY key ORDER BY _SRC_ROW))` |
| `ORD_MERGE_NO_BY` | ORD | SAS_DET | HIGH | `MERGE` with no BY statement | -- | One-to-one positional merge: join on `ROW_NUMBER() OVER (ORDER BY _SRC_ROW)` of each input; full outer |
| `ORD_INTO_FIRST` | ORD | BOTH_NONDET | MEDIUM with GROUP BY; LOW otherwise and for `SEPARATED BY` / `:x1 - :xN` lists | `SELECT ... INTO :mv` with no ORDER BY that can return several rows | ORDER BY present; aggregate-only select without GROUP BY | Add an ORDER BY (`_SRC_ROW` or a key) and LIMIT 1 for a scalar; order the list |
| `ORD_OUTPUT_FILE` | ORD | SAS_DET | LOW | `FILE`/`PUT` or `PROC EXPORT` from a dataset | e-mail filerefs; a step that reads no data | Unload with `ORDER BY <sort keys>, _SRC_ROW` and SINGLE = TRUE; verify file order |
| `NR_RANDOM` | NR | BOTH_NONDET | HIGH | `RANUNI`, `RANNOR`, `RAND`, `CALL STREAMINIT`, `PROC SURVEYSELECT` | -- | SAS random streams cannot be reproduced: tag `-- NONREPRODUCIBLE:`; validate by distribution, not equality |
| `NR_CLOCK` | NR | BOTH_NONDET | MEDIUM in a WHERE/IF/ON/HAVING, a LIBNAME/FILENAME, or a macro variable later code reads; LOW otherwise | `TODAY()`, `DATE()`, `DATETIME()`, `TIME()`, `&SYSDATE`, `&SYSDATE9` | `%PUT` / log-only use; a macro variable only `%PUT` reads; DI Studio / Studio Flow `etls_` / `_flw_` scaffolding (all rules) | Replace with a business-date parameter; never call CURRENT_DATE inside the logic |
| `DEF_MISSED_RETAIN` | DEF | SAS_DET | HIGH | A variable that updates itself (`v = v + x`, `sum(v, ...)`, `cats(v, ...)`) or is set only under `FIRST.`/`_N_ = 1` and read on other rows, and is not retained, not a sum statement and not an input column | variables in RETAIN (numbered ranges and `a:` lists too); sum statements (also after ELSE); BY and input variables (read before the step sets them); updates on the same row after another assignment | SAS resets it to missing each row: reproduce that; tag `-- SAS_DEFECT_SUSPECTED:` and raise an open question |
| `DEF_RETAIN_NO_RESET` | DEF | SAS_DET | LOW (mostly intended whole-file totals and key generators) | A retained accumulator or sum statement in a BY step that is read at `LAST.` and never reset at a group boundary | a `FIRST.`/`LAST.` reset (also `first.&var`, `call missing`); an unconditional constant reset; input variables | Accumulates across BY groups in SAS: reproduce it (no PARTITION BY); tag and ask |
| `DEF_RETAIN_LEAK` | DEF | SAS_DET | LOW (only intentional carry-forward found) | A column-order RETAIN (3+ names, no values, before SET, mostly input columns) listing a variable the step sets only under IF | input variables; IF/ELSE that sets it on every row; a variable with its own valued RETAIN | The assigned variable keeps its last value on rows where it is not set: reproduce with a carried-forward window; tag and ask |
| `DEF_CONDITIONAL_LAG` | DEF | SAS_DET | MEDIUM | `LAG`/`DIF` called inside `IF`/`ELSE`/`WHEN` | -- | LAG returns the value from the last time it executed, not the previous row: `LAG` over only the rows meeting the condition |
| `DEF_IMPLICIT_LENGTH` | DEF | SAS_DET | LOW; MEDIUM when `tables.json` columns show it is not an input column | A character variable with no LENGTH whose first assigned literal is shorter than a later one | variables with LENGTH/ATTRIB/FORMAT $n first; variables read before the first literal (input columns); `''` counts as length 1 | SAS truncates later values to the first literal's length: `LEFT(<expr>, <n>)` |
| `DEF_MERGE_OVERWRITE` | DEF | SAS_DET | MEDIUM | In a one-to-many MERGE, assigning a non-BY variable that comes from an input (needs `tables.json` columns) | no column metadata | SAS keeps the changed value for the rest of the BY group: reproduce; tag and ask |
| `DEF_SET_CONCAT_RETAIN` | DEF | SAS_DET | MEDIUM | `SET a b` where a variable exists in only some inputs and is assigned conditionally (needs `tables.json` columns) | no column metadata | Values carry over from the earlier input's last row: reproduce; tag and ask |

## Calibration

Rules were run over 2,450 SAS files from 21 customer estates (Dec 2026); in three rounds a random
15 findings per rule (MEDIUM/HIGH) were hand-labelled against the source, and the false-positive
patterns became the exclusions above. A rule stays HIGH only at 80%+ precision and MEDIUM at 60%+.

| Rule | Precision (last round) | Result |
|---|---|---|
| `ORD_NODUPKEY` | 87% | HIGH |
| `ORD_NODUPREC` | 100% | MEDIUM |
| `ORD_FIRST_LAST` | 93% | HIGH |
| `ORD_MERGE_NO_BY` | 100% | HIGH |
| `NR_RANDOM` | 100% | HIGH |
| `NR_CLOCK` (MEDIUM) | 87% | MEDIUM |
| `DEF_MISSED_RETAIN` | 93% | HIGH |
| `DEF_CONDITIONAL_LAG` | 100% (4 of 4) | MEDIUM |
| `ORD_ROWPOS` (`_N_`, OBS=) | 33% | LOW |
| `ORD_CARRY` | 27% | LOW |
| `ORD_MERGE_M2M` | 20% | LOW |
| `ORD_INTO_FIRST` (scalar, no GROUP BY) | 13% | LOW |
| `DEF_IMPLICIT_LENGTH` | 27% (input columns unknown) | LOW |
| `DEF_RETAIN_NO_RESET` | 0% (intended totals) | LOW |
| `DEF_RETAIN_LEAK` | 1 finding, intentional | LOW |

A DREAD directory-listing rule (0%) was dropped. FIRSTOBS=/POINT= and INTO with GROUP BY stay
MEDIUM on too few findings to measure. 0.7% of files changed complexity level; no tier or block
count changed.

## Conversion tags

The converted SQL block that answers a finding carries one of these comments, which `sql_check`
(`behavior_finding_unmitigated`) looks for:

- `-- ORDER: <rule> keys=<cols>` -- the window or join now orders on a unique key.
- `-- TIEBREAK: assumed <col>; SAS uses input order` -- no `_SRC_ROW`; the key was chosen.
- `-- SAS_DEFECT_SUSPECTED: <what SAS does>` -- the SAS behavior is reproduced as-is.
- `-- NONREPRODUCIBLE: <column>` -- the value cannot match SAS; compared by other means.

## Validation

- `sf_exec tie-probe` counts tied groups for each ORD finding's keys in the test data.
- `sf_exec compare-sql --tie-keys` classes a mismatch inside a tied group as `ORDER_TIE`, and
  `--ignore-cols` excludes `NONREPRODUCIBLE` columns (listed in the report).
- Neither class counts as a pass without a tie-break or a recorded acceptance.
