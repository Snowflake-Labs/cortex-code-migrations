# Critical Conversion Rules

## When to Load

Load at **Steps 5-6** (code generation and self-check). These rules govern semantic correctness of the converted SQL.

---

### Rule: No Programmatic Delegation (NEVER Generate Converter Scripts)
- **NEVER** generate a Python, bash, Node.js, or any other script to perform SAS-to-SQL conversion programmatically
- **NEVER** delegate file conversion to a subagent with instructions to write a converter/parser program
- **NEVER** use regex-based find-and-replace as a substitute for semantic understanding of SAS logic
- The LLM MUST read each SAS file, understand its procedural semantics, and write the Snowflake SQL directly
- Regex parsers CANNOT correctly handle: missing value comparison semantics, MERGE vs JOIN distinctions, RETAIN with conditional resets, BY-group processing order dependencies, or conditional OUTPUT behavior
- For large batches (50+ files): process files in groups of 10-20 per context window, writing completed .sql files to disk between groups. Use `conversion_state.json` to track progress across windows. This is slower but produces correct output.
- The only acceptable use of Python in this workflow is for post-conversion utilities (e.g., generating `conversion_report.docx` via python-docx)

### Rule: Output Completeness (NEVER Truncate)
- **NEVER** summarize repeated logic with "similar pattern", "same as above", "repeat for other tables", or "adjusted joins/filters"
- **NEVER** replace logic with pseudocode or placeholders
- If a block has many column derivations, output EVERY derivation
- If PROC SQL creates multiple tables, generate EACH CREATE TABLE fully
- If a macro has multiple branches, convert EVERY branch
- Prefer **completeness and explicitness** over brevity
- **Filter Dataset Preservation:** If SAS defines a dataset and uses it as a filter (via IN() subquery, INNER JOIN, WHERE ... IN (SELECT ... FROM dataset), or macro variable populated from that dataset), the converted SQL MUST:
  1. Create/populate the equivalent of that filter dataset (as a CTE, temp table, or subquery)
  2. Apply the same filtering relationship in the main query
  3. NEVER silently drop a filtering dataset or its associated WHERE/JOIN condition
- Common pattern: SAS creates a small lookup/filter table (e.g., `REGION_LIST` with specific REGION_IDs), then uses those IDs in a WHERE clause like `WHERE T1.REGION_ID IN (&REGION_ID.)`. The converted SQL must preserve BOTH the filter dataset creation AND its application as a WHERE/JOIN filter.
- If a macro variable is populated via `SELECT ... INTO :var` from a filter dataset, the converted SQL must preserve that filter logic (as a subquery, CTE, session variable, or equivalent)
- During Step 6 self-check: for each dataset created in the SAS source, verify it is either: (a) present as output, or (b) consumed as a filter/join in the converted SQL. If it exists in SAS but is absent from the conversion, it is a logic omission.

### Rule: Missing Value Semantics
- SAS numeric missing (`.`) → `NULL`
- SAS `missing(.A)` through `missing(.Z)` → flag `MANUAL_REVIEW_REQUIRED`
- SAS treats missing as **less than** any value in comparisons; SQL NULLs propagate differently
- Review WHERE/IF/CASE/JOIN conditions involving missing values — behavior may differ
- Convert `MISSING()`, `NMISS()`, `CMISS()` explicitly
- Preserve defaulting logic built from missing-value checks
- Use `NULLS FIRST` in ORDER BY when SAS sort order depends on missing values sorting low
- When SAS checks `IF var NOT IN ('x','X')`, the SQL equivalent **MUST** also handle NULLs explicitly with `OR var IS NULL`, because SQL `NOT IN` evaluates to NULL (not TRUE) when `var` is NULL — SAS treats missing as not-in-list (TRUE). Pattern: `WHERE var NOT IN ('x','X') OR var IS NULL`
- **Missing keys join each other.** PROC SQL joins and DATA-step `MERGE ... BY` match a missing key to a missing key; SQL `=` never matches NULL. When a join key can be missing (nullable or inferred column), write `a.k IS NOT DISTINCT FROM b.k` (or `EQUAL_NULL(a.k, b.k)`) instead of `a.k = b.k`.

### Rule: Faithful Translation (what SAS does, not what it says)
- Convert the code, not its label: a step named or commented "dedup" that does not dedup stays a non-dedup. Comments, step titles and variable names never override the statements.
- Every output column comes from the expression SAS computes; never replace it with a constant, and never re-source it from a different table "that has the same column".
- A list SAS builds at run time (macro variable from `SELECT ... INTO`, a parameter, a control table) stays dynamic: a subquery, a join, or a `GETVARIABLE` lookup -- never the values you saw in test data.
- `DICTIONARY.*` / `SASHELP.V*` metadata queries map to `<db>.INFORMATION_SCHEMA` views (`COLUMNS`, `TABLES`); they are never source tables to seed or migrate.
- Column types come from the registry (`tables.py get tables.json <TABLE>`), not from the column's name.

### Rule: SAS Anchors (required)
- Before every converted block write `-- SAS: <sas_file>:L<first>-L<last>` naming the SAS lines it translates (the line numbers from the assessment's block list). One anchor per block; a macro expanded N times may share one anchor.
- `sql_check.py fidelity` uses the anchors to compare join types, `DISTINCT` and anti-joins with the SAS source; blocks without an anchor are reported, not checked.

### Rule: DATA Step Row-by-Row Semantics
- Treat DATA step as **row-by-row procedural execution**, not simple set-based SQL
- Preserve implicit OUTPUT at end of iteration (when no explicit OUTPUT statement)
- Preserve explicit OUTPUT, DELETE, RETURN, and STOP behavior exactly
- Preserve `_N_` semantics when used → `ROW_NUMBER() OVER (ORDER BY <sort keys>, _SRC_ROW)`
- If one input row can create zero, one, or multiple output rows, preserve that behavior
- Preserve ordering dependencies that influence retained values or lag behavior

### Rule: BY-Group Processing
- BY-group processing REQUIRES explicit ordering equivalent to SAS sort order
- If SAS assumes a prior PROC SORT, preserve that ordering dependency
- Do NOT assume input order is stable unless SAS explicitly sorted
- Preserve group resets, running totals by group, and first/last-row logic
- Preserve duplicate handling within BY groups

### Rule: RETAIN / LAG / Sum Statement
- SAS sum statement `x + y;` (with trailing semicolon, no equals sign) **differs from assignment** — it adds y to x's retained value and treats missing as 0
- Convert `x + y;` sum statement to: `COALESCE(x, 0) + COALESCE(y, 0)` with RETAIN semantics
- Preserve LAG behavior exactly; LAG in SAS always reads from the **input queue** regardless of WHERE
- Preserve multiple retained variables with interdependent updates
- If RETAIN or LAG depends on sorted groups, preserve same partitioning and order

### Rule: Row Order and Suspected Defects (assessment `behavior_findings`)
- SAS breaks ties in input order (NODUPKEY, FIRST./LAST., RETAIN, LAG, `_N_`, MERGE); a Snowflake
  window does not. When the inputs have `_SRC_ROW` (`tables.py get` lists it; the sas7bdat loader
  adds it on request), end every ROW_NUMBER / FIRST_VALUE / LAG / running-window ORDER BY with it;
  `LAST.` is `ORDER BY <keys> DESC, _SRC_ROW DESC`. Otherwise use `-- TIEBREAK:`. Never order by a constant.
- Apply each finding's directive, then tag the block: `-- ORDER: <rule> keys=<cols>` (unique key),
  `-- TIEBREAK: assumed <col>; SAS uses input order` (no `_SRC_ROW`; also a `MANUAL_REVIEW_REQUIRED`
  entry), `-- NONREPRODUCIBLE: <col>` (random/clock values), `-- SAS_DEFECT_SUSPECTED: <what SAS does>`.
- `DEF_*` findings: reproduce what SAS does (e.g. a non-retained variable is missing on later rows);
  never fix it silently -- the report lists it for the customer.

### Rule: MERGE vs JOIN Semantics
- SAS MERGE is **NOT** automatically equivalent to a SQL JOIN
- Detect one-to-many and many-to-many row multiplication risk
- Preserve IN= dataset flag behavior explicitly
- Preserve source precedence when multiple datasets contribute overlapping columns
- Preserve row survival rules when unmatched keys exist
- Do NOT silently deduplicate unless SAS explicitly does so
- For UPDATE/MODIFY semantics: preserve in-place update intent
- `SET a b ...;` (one SET, N datasets) stacks rows: `UNION ALL BY NAME` of all N inputs, never only the first

### Rule: WORK / Temp Tables
- SAS WORK datasets → `CREATE OR REPLACE TEMPORARY TABLE` (no schema prefix)
- **NEVER** qualify temp tables with DATABASE.SCHEMA — use bare name only
- **ALWAYS** preserve the `TEMPORARY` keyword on rewrites
- Temporary tables persist for the Snowflake session — available to ALL subsequent blocks
- Do NOT recreate temp tables that were already created upstream

### Rule: Block Separation of Concerns
- Each converted block MUST correspond exactly to its SAS block
- A DATA step block MUST NOT also perform the logic of a subsequent PROC SORT
- A PROC SORT block MUST only dedup/sort, not recreate the table from source
- Temp tables created upstream will still exist when downstream blocks execute
- A temp table created in block N may be consumed by block N+2 or later — not just N+1

### Rule: Snowflake Scripting Syntax
- Variable assignment: use `SELECT col INTO :var FROM table` — **NEVER** `LET var := (SELECT ...)`
- Use `:var` prefix only inside SQL statements (SELECT, INSERT, UPDATE, WHERE, SET)
- Do NOT use `:var` in IF conditions, assignments, concatenations, or RETURN statements
- For RAISE: **ONLY** named exceptions declared in DECLARE section — **NEVER** `RAISE USING MESSAGE`
- For cursors in FOR loop: do NOT use explicit OPEN/CLOSE (FOR opens/closes automatically)
- Every statement's `;` goes before any trailing `-- comment`; a `;` inside the comment does not end the statement

### Rule: PROC SORT with NODUPKEY
- When using ROW_NUMBER() for deduplication, the outer SELECT **MUST use an explicit column list**
- **NEVER** use `SELECT *` if it would leak the helper column (rn) into the output table
- If source is TEMPORARY TABLE, the deduplicated output MUST also be TEMPORARY

### Rule: Cross-Block Variable Persistence
- Snowflake Scripting variables in DECLARE...BEGIN...END **DO NOT persist** after block ends
- If a variable from block N is needed by block N+1, persist as session variable:
  `EXECUTE IMMEDIATE 'SET VAR_NAME = ''' || REPLACE(v_local_var, '''', '''''') || '''';`
- Reference downstream as `$VAR_NAME`

### Rule: Validation Checks Must Be Data-Driven
- When SAS validates values against a dimension/lookup table (e.g., `IF Status_Code NOT IN (SELECT ... FROM dim_table)`), the converted SQL **MUST** preserve the table-based lookup
- **NEVER** replace a SAS dimension-table lookup with a hardcoded value list (e.g., `NOT IN ('A','B','C')`)
- Hardcoded lists become stale when dimension members change — they are a silent correctness regression
- Pattern: SAS `IF var NOT IN (dimension values)` → SQL `LEFT JOIN dimension_table WHERE match IS NULL`
- If the dimension table reference is unclear, flag as MANUAL_REVIEW_REQUIRED rather than hardcoding values

### Rule: Read-Set and Join-Shape Preservation
- Every table a SAS block reads is read by the converted block, and no other table is substituted for it — a derived or subset table is never interchangeable with the table the SAS names.
- Keep each join's type (INNER/LEFT/FULL), keep every `ON` condition in `ON` (a condition on the optional side of a LEFT JOIN `ON` can never drop rows; moving it to `WHERE` or rewriting it as `NOT IN`/`NOT EXISTS` does), and add `DISTINCT` only where SAS has `DISTINCT`/`NODUPKEY`.
- Never turn an existence check (anti-join against a table) into a value check (`WHERE col IS NULL`), or the reverse: the anti-join also catches rows that are missing entirely.
- `sql_check.py fidelity` compares these per anchored block; fix what it reports.

### Rule: Output Column Completeness
- The converted SQL must produce the **same columns** as the SAS output dataset
- If the SAS DATA step or PROC SQL outputs columns A through Z, the converted CREATE TABLE must include A through Z
- **NEVER silently drop output columns** — even if they appear redundant or derivable
- If a column cannot be translated (e.g., depends on unavailable external data), include it with a NULL placeholder and MANUAL_REVIEW_REQUIRED comment
- During Step 6 self-check, verify: column count of converted output >= column count of SAS output

### Rule: Consolidation Must Preserve All Output Tables
- When consolidating multiple SAS scripts into fewer SQL files (Optimize & Consolidate mode), the **total set of output tables** across all consolidated files **MUST equal** the total set from the unconsolidated conversion
- Before declaring consolidation complete, cross-check:
  1. List every CREATE TABLE / INSERT INTO target from the unconsolidated version
  2. List every CREATE TABLE / INSERT INTO target from the consolidated version
  3. Any target in (1) but not in (2) is a **dropped output** — this is a P1 bug
- If a SAS script's logic is merged into another file, the merged file MUST contain ALL output tables from the original script
- **NEVER silently drop a SAS script's output tables during consolidation**
- Consolidation **MUST NOT change the read set** of any block (Read-Set rule above)

### Rule: Tier Consistency in Consolidation
- When consolidating files in Optimize & Consolidate mode, **do not downgrade a file's tier** unless consolidation genuinely eliminates the need for procedural control flow
- If a SAS file has 3+ sequential dependent DML statements (e.g., DELETE → INSERT → UPDATE on related tables), it MUST remain Tier 2 with SP wrapping — even if each individual statement is simple SQL
- SP wrapping provides: transaction scope, error handling via EXCEPTION, orchestration via CALL, and row-count reporting via RETURN

### Rule: No Invented Elements (Anti-Hallucination)
- **NEVER** introduce variables, parameters, columns, macro variables, or filter values that do not exist in the source SAS code
- The converted SQL must be a FAITHFUL translation — not an "improved" or "augmented" version
- If a variable name appears in the output SQL, it MUST trace back to the source SAS (as a column, macro parameter, macro variable, or SAS variable)
- If a WHERE clause or filter condition appears in the output, it MUST correspond to a condition in the source SAS
- Specifically prohibited:
  - Adding parameters to macros/procedures that aren't in the SAS `%MACRO` definition
  - Adding WHERE clauses or JOIN conditions not present in the SAS source
  - Inventing column names based on assumed data patterns
  - Adding "helper" filters that seem logical but aren't in the source
  - Adding variables to make the code "more flexible" when the SAS source is hardcoded
- During Step 6 self-check: for each variable/parameter in the output, verify it has a source in the input SAS — if it doesn't, it is a hallucination and must be removed
- Specifically: if a file's logic involves a DELETE-then-INSERT-then-UPDATE chain where later statements depend on earlier ones succeeding, flat Tier 1 SQL is insufficient — wrap in a stored procedure with CALL at the bottom

### Rule: BOOLEAN Flag/Indicator Column Detection
- SAS commonly stores flags as character `'Y'`/`'N'`, but the migrated Snowflake column may be a native `BOOLEAN`
- When converting `WHERE flag = 'Y'` / `flag = 'N'` (or `IF`/`CASE` on such a column):
  - If the target column is known `BOOLEAN`: emit `WHERE flag = TRUE` / `flag = FALSE`
  - If the target column is known `VARCHAR`: keep `WHERE flag = 'Y'` / `'N'`
  - If the type is **unknown**: keep the SAS literal comparison and add `-- INFERRED_TYPES: <table>.<col> (BOOLEAN vs VARCHAR unverified)`. Never pick a type from the column name alone.
- **NEVER** blindly copy SAS `'Y'`/`'N'` comparisons without considering a BOOLEAN target — a string compare against a BOOLEAN column errors or silently matches nothing

### Rule: Loop / Delimited-String NULL Guards
- When converting a SAS loop that iterates over a delimited string (e.g., `%DO` over a comma list, or cursor over `SPLIT_PART`), guard against NULL/empty before iterating:
  ```sql
  IF (v_list IS NOT NULL AND TRIM(v_list) <> '') THEN
    -- loop body; also skip blank items: IF (TRIM(v_item) <> '') THEN ...
  END IF;
  ```
- When building an iteration list from a control/config table, filter out null/empty keys: `WHERE key_col IS NOT NULL AND TRIM(key_col) <> ''`
- This prevents malformed dynamic SQL (empty `IN ()` clauses, broken concatenation) and wasted iterations on empty data

---

## Type Traps (apply only on type evidence)

Snowflake is strict about types where SAS and many source engines coerce implicitly. These
three rewrites fix real breaks, but applied blindly they change results: `TRY_TO_*` turns bad
values into silent NULLs, and casting a numeric key to text makes `'01'` stop matching `1`.

**Evidence first.** Look the types up (`tables.py get tables.json <TABLE>`). Apply a rewrite only
when one of these holds, and say which in a trailing comment (`-- TYPE: <reason>`):
- the recorded types of the two sides differ (`columns_from` live or user_file);
- the SAS itself converts the value (`INPUT(col, fmt.)`, `PUT(col, fmt.)`) before using it;
- a run failed with `Numeric value ... is not recognized` / a type-mismatch error on that column.

With no evidence, convert as written. A column name (`*_ID`, `*_AMT`, `*_DT`) is never evidence.
SAS numbers are 8-byte floats: a computed ratio or sum can differ in the last digits from NUMBER math;
compare with `--digits`, do not cast to force equality.
`sql_check.py lint` flags `TRY_TO_*`, `::VARCHAR` on join keys, and `TO_DATE(col…)` that lack a
`-- TYPE:` reason.

| Evidence | Rewrite |
|---|---|
| Join or compare keys of different types | Cast both sides to one type: `ON a.k::VARCHAR = b.k::VARCHAR` |
| Aggregated measure stored as text | `SUM(TRY_TO_NUMBER(t.measure_col))`; `COALESCE(..., 0)` only where SAS `SUM` semantics need it |
| Date range compared against a text date column | Wrap the **column**: `TO_DATE(t.event_dt, '<fmt>') >= TO_DATE($START_DT, '<fmt>')` — comparing the raw strings is alphabetic, not chronological |
