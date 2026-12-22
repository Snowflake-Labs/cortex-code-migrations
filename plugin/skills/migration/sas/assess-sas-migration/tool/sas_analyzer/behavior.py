"""Behavior-risk findings: SAS constructs whose output depends on row order, on values that
cannot be reproduced, or on implicit DATA step behavior. Stdlib only.

Rules, severities and parities are specified in ``../../../references/behavior-risk-rules.md``;
``tests/test_behavior_spec.py`` keeps ``RULES`` and that table identical.

The analysis works on statements, not blocks: comments and string contents are masked (line
numbers kept), the text is split on ``;``, and statements are grouped into DATA / PROC steps.
A per-file *order provenance* records, for every dataset a step writes, what is known about its
row order, so a later NODUPKEY or FIRST./LAST. can be graded on whether tied rows are possible.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Tuple

from .parser import _dataset_names


@dataclass(frozen=True)
class Rule:
    family: str
    parity: str
    directive: str


RULES: Dict[str, Rule] = {
    'ORD_NODUPKEY': Rule('ORD', 'SAS_DET',
                         'Keep the first row per BY key in input order: QUALIFY ROW_NUMBER() OVER '
                         '(PARTITION BY <by> ORDER BY <inherited keys>, _SRC_ROW) = 1'),
    'ORD_NODUPREC': Rule('ORD', 'SAS_DET',
                         'NODUPRECS drops only adjacent duplicates: compare each row with the previous '
                         'one ordered by <by>, _SRC_ROW; not DISTINCT'),
    'ORD_FIRST_LAST': Rule('ORD', 'SAS_DET',
                           'Order the window by <sort keys>, _SRC_ROW; LAST. is the end of that order, '
                           'not a DESC of the BY key'),
    'ORD_CARRY': Rule('ORD', 'SAS_DET',
                      'Running state: <fn> OVER (PARTITION BY <by> ORDER BY <sort keys>, _SRC_ROW '
                      'ROWS UNBOUNDED PRECEDING)'),
    'ORD_ROWPOS': Rule('ORD', 'SAS_DET',
                       'Row position is ROW_NUMBER() OVER (ORDER BY _SRC_ROW); OBS=n is '
                       'ORDER BY _SRC_ROW LIMIT n'),
    'ORD_MERGE_M2M': Rule('ORD', 'SAS_DET',
                          'SAS pairs rows by position inside the key: join on (key, ROW_NUMBER() '
                          'OVER (PARTITION BY key ORDER BY _SRC_ROW))'),
    'ORD_MERGE_NO_BY': Rule('ORD', 'SAS_DET',
                            'Positional one-to-one merge: FULL JOIN on ROW_NUMBER() OVER '
                            '(ORDER BY _SRC_ROW) of each input'),
    'ORD_INTO_FIRST': Rule('ORD', 'BOTH_NONDET',
                           'Add ORDER BY (_SRC_ROW or a key) and LIMIT 1 for a scalar; order the '
                           'list for SEPARATED BY or :x1-'),
    'ORD_OUTPUT_FILE': Rule('ORD', 'SAS_DET',
                            'Unload with ORDER BY <sort keys>, _SRC_ROW and SINGLE = TRUE; '
                            'verify the file row order'),
    'NR_RANDOM': Rule('NR', 'BOTH_NONDET',
                      'SAS random streams cannot be reproduced: tag -- NONREPRODUCIBLE: and '
                      'validate by distribution, not equality'),
    'NR_CLOCK': Rule('NR', 'BOTH_NONDET',
                     'Replace the run-time clock with a business-date parameter; never call '
                     'CURRENT_DATE inside the logic'),
    'DEF_MISSED_RETAIN': Rule('DEF', 'SAS_DET',
                              'SAS resets this variable to missing on every row: reproduce that; '
                              'tag -- SAS_DEFECT_SUSPECTED: and raise an open question'),
    'DEF_RETAIN_NO_RESET': Rule('DEF', 'SAS_DET',
                                'Accumulates across BY groups in SAS: reproduce it (no PARTITION BY); '
                                'tag -- SAS_DEFECT_SUSPECTED: and ask'),
    'DEF_RETAIN_LEAK': Rule('DEF', 'SAS_DET',
                            'The variable keeps its last value on rows where it is not set: carry it '
                            'forward over _SRC_ROW; tag -- SAS_DEFECT_SUSPECTED: and ask'),
    'DEF_CONDITIONAL_LAG': Rule('DEF', 'SAS_DET',
                                'LAG returns the value from the last time it ran: LAG over only the rows '
                                'meeting the condition, ordered by _SRC_ROW'),
    'DEF_IMPLICIT_LENGTH': Rule('DEF', 'SAS_DET',
                                'SAS truncates later values to the first literal\'s length: '
                                'LEFT(<expr>, <n>); tag -- SAS_DEFECT_SUSPECTED:'),
    'DEF_MERGE_OVERWRITE': Rule('DEF', 'SAS_DET',
                                'SAS keeps the changed value for the rest of the BY group: reproduce; '
                                'tag -- SAS_DEFECT_SUSPECTED: and ask'),
    'DEF_SET_CONCAT_RETAIN': Rule('DEF', 'SAS_DET',
                                  'Values carry over from the earlier input\'s last row: reproduce; '
                                  'tag -- SAS_DEFECT_SUSPECTED: and ask'),
}

# Short construct label per rule, for report tables.
TITLES = {
    'ORD_NODUPKEY': 'PROC SORT NODUPKEY keeps the first row per key',
    'ORD_NODUPREC': 'PROC SORT NODUPRECS removes adjacent duplicates',
    'ORD_FIRST_LAST': 'FIRST./LAST. picks a row within a BY group',
    'ORD_CARRY': 'RETAIN / sum statement / LAG carry values row to row',
    'ORD_ROWPOS': '_N_, OBS=, FIRSTOBS=, POINT=, MONOTONIC use row position',
    'ORD_MERGE_M2M': 'MERGE BY with no input unique on the key',
    'ORD_MERGE_NO_BY': 'MERGE without BY pairs rows by position',
    'ORD_INTO_FIRST': 'SELECT INTO without ORDER BY',
    'ORD_OUTPUT_FILE': 'File written in dataset order',
    'NR_RANDOM': 'Random numbers (RANUNI, RAND, SURVEYSELECT)',
    'NR_CLOCK': 'Run-time clock (TODAY, DATETIME, &SYSDATE)',
    'DEF_MISSED_RETAIN': 'Variable used as if retained, but not retained',
    'DEF_RETAIN_NO_RESET': 'Retained accumulator never reset per BY group',
    'DEF_RETAIN_LEAK': 'Column-order RETAIN carries a computed variable',
    'DEF_CONDITIONAL_LAG': 'LAG/DIF called under a condition',
    'DEF_IMPLICIT_LENGTH': 'Character length fixed by a shorter first value',
    'DEF_MERGE_OVERWRITE': 'Merged input variable overwritten in a one-to-many key',
    'DEF_SET_CONCAT_RETAIN': 'SET concatenation carries a variable missing from one input',
}

SEVERITY_WEIGHT = {'HIGH': 5, 'MEDIUM': 2, 'LOW': 0}


@dataclass
class Finding:
    rule: str
    severity: str
    line: int
    block_start: int
    statement: str
    evidence: str
    parity: str = ''
    inherited_order: Optional[List[str]] = None

    def as_dict(self, line_offset: int = 0) -> Dict:
        r = RULES[self.rule]
        return {
            'rule': self.rule, 'family': r.family, 'parity': self.parity or r.parity,
            'severity': self.severity, 'line': self.line + line_offset,
            'block_start': self.block_start + line_offset, 'statement': self.statement,
            'inherited_order': self.inherited_order, 'evidence': self.evidence,
            'directive': r.directive,
        }


# ------------------------------------------------------------------ statements

@dataclass
class Stmt:
    line: int
    text: str          # masked, lowercased, whitespace collapsed
    raw: str           # original text, whitespace collapsed

    def first_word(self) -> str:
        m = re.match(r'%?[\w]+', self.text)
        return m.group(0) if m else ''


def _mask(src: str, strings: bool = True) -> str:
    """Blank comments and, when ``strings``, string contents (same length, newlines kept) so
    statements can be split on ';' and matched without false hits inside quotes."""
    out = list(src)
    i, n = 0, len(src)
    while i < n:
        ch = src[i]
        if ch == '/' and src.startswith('/*', i):
            end = src.find('*/', i + 2)
            end = n if end == -1 else end + 2
            for k in range(i, end):
                if out[k] != '\n':
                    out[k] = ' '
            i = end
        elif ch in ('"', "'"):
            k = i + 1
            while k < n:
                if src[k] == ch:
                    if k + 1 < n and src[k + 1] == ch:
                        if strings:
                            out[k] = out[k + 1] = '_'
                        k += 2
                        continue
                    break
                if out[k] != '\n' and strings:
                    out[k] = '_'
                k += 1
            i = k + 1
        else:
            i += 1
    return ''.join(out)


_DATALINES = re.compile(r'(?:datalines|cards|lines)4?$')


def split_statements(src: str) -> List[Stmt]:
    masked = _mask(src)
    plain = _mask(src, strings=False)
    stmts: List[Stmt] = []
    pos, n = 0, len(masked)
    line = 1
    while pos < n:
        end = masked.find(';', pos)
        if end == -1:
            end = n
        chunk = masked[pos:end]
        lead = len(chunk) - len(chunk.lstrip())
        start_line = line + chunk[:lead].count('\n')
        text = ' '.join(chunk.split()).lower()
        if text and not text.startswith(('*', '%*')):
            stmts.append(Stmt(start_line, text, ' '.join(plain[pos:end].split())))
        line += masked[pos:end + 1].count('\n')
        pos = end + 1
        if _DATALINES.fullmatch(text):
            # in-stream data runs to the next line holding only ';' (';;;;' for *4)
            m = re.compile(r'^\s*;+\s*$', re.M).search(masked, pos)
            stop = m.end() if m else n
            line += masked[pos:stop].count('\n')
            pos = stop
    return stmts


# ------------------------------------------------------------------ steps

@dataclass
class Step:
    kind: str              # 'data' | 'proc'
    name: str              # proc name, or 'data'
    header: Stmt
    body: List[Stmt] = field(default_factory=list)


def iter_steps(stmts: List[Stmt]) -> Iterator[Tuple[Optional[Step], List[Stmt]]]:
    """Yield ``(step, global_statements_before_it)``; the final yield has step None."""
    pending: List[Stmt] = []
    cur: Optional[Step] = None
    for s in stmts:
        w = s.first_word()
        starts = None
        if w == 'data' and not re.match(r'data\s*=', s.text):
            starts = Step('data', 'data', s)
        elif w == 'proc':
            m = re.match(r'proc\s+(\w+)', s.text)
            starts = Step('proc', m.group(1) if m else '', s)
        if starts:
            if cur:
                yield cur, pending
                pending = []
            cur = starts
            continue
        if cur and (w == 'quit' or (w == 'run' and cur.name != 'sql')):
            yield cur, pending
            cur, pending = None, []
            continue
        if cur:
            cur.body.append(s)
        else:
            pending.append(s)
    if cur:
        yield cur, pending
        pending = []
    yield None, pending


# ------------------------------------------------------------------ order provenance

@dataclass
class Order:
    kind: str                       # SORTED | UNORDERED_SQL | SOURCE | UNKNOWN
    keys: List[str] = field(default_factory=list)
    equals: bool = True
    unique_on: Optional[List[str]] = None   # one row per value of these keys
    columns: Optional[List[str]] = None     # only these columns survive (KEEP= / KEEP statement)


_RANDOM = re.compile(r'\b(?:ranuni|rannor|ranexp|rangam|ranbin|ranpoi|rantbl|rantri|rancau|rand|uniform|normal)\s*\('
                     r'|\bcall\s+(?:streaminit|ranuni|rannor|ranbin|ranpoi)\b')
_RANDOM_PROCS = ('surveyselect', 'plan')
_CLOCK = re.compile(r'\b(?:today|date|datetime|time)\s*\(\s*\)|&sysdate9?\b|&systime\b')
_AGGREGATE = re.compile(r'(?:count|sum|max|min|avg|mean|n|nmiss|std|var|range|median)\s*\(')
_SCAFFOLDING = re.compile(r'\b(?:etls|_flw)_\w*')


def _ds(name: str) -> str:
    name = name.lower().strip().rstrip('.')
    return name[5:] if name.startswith('work.') else name


def _scaffold_spans(stmts: List['Stmt']) -> List[Tuple[int, int]]:
    """Line ranges of DI Studio / Studio Flow scaffolding macro definitions."""
    spans, start, depth = [], None, 0
    for s in stmts:
        m = re.match(r'%macro\s+(\w+)', s.text)
        if m:
            depth += 1
            if start is None and _SCAFFOLDING.fullmatch(m.group(1)):
                start, depth = s.line, 1
        elif re.match(r'%mend\b', s.text) and start is not None:
            depth -= 1
            if depth == 0:
                spans.append((start, s.line))
                start = None
    return spans


def _macro_dots(text: str) -> str:
    """``lib.t_&ym.`` -> ``lib.t_&ym``: the dot only ends the macro reference."""
    return re.sub(r'(&\w+)\.(?=[\s(;]|$)', r'\1', text)


def _by_vars(text: str) -> Tuple[List[str], bool]:
    """BY statement -> (variables, notsorted)."""
    words = text.split()[1:]
    notsorted = 'notsorted' in words
    return [w for w in words if w not in ('descending', 'ascending', 'notsorted', 'groupformat')], notsorted


def _opt(text: str, name: str) -> Optional[str]:
    m = re.search(rf'\b{name}\s*=\s*([\w.&]+)', text)
    return m.group(1) if m else None


def _keep_list(text: str, dsname: str) -> Optional[List[str]]:
    """``keep=`` variables of ``dsname(...)`` inside an option, or None."""
    m = re.search(rf'{re.escape(dsname)}\s*\(([^;]*)', text)
    if not m:
        return None
    k = re.search(r'\bkeep\s*=\s*([\w\s]+?)(?=\w+\s*=|\)|$)', m.group(1))
    return k.group(1).split() if k else None


def _sql_order_keys(text: str) -> Optional[List[str]]:
    m = list(re.finditer(r'\border\s+by\s+(.+?)(?:\)\s*$|$)', text))
    if not m:
        return None
    keys = []
    for part in m[-1].group(1).split(','):
        tok = part.strip().split()
        if tok:
            keys.append(tok[0].split('.')[-1])
    return keys


class Analyzer:
    def __init__(self, src: str, columns: Optional[Dict[str, List[str]]] = None):
        self.stmts = split_statements(src)
        self.columns = {_ds(k): {c.lower() for c in v} for k, v in (columns or {}).items()}
        self.order: Dict[str, Order] = {}
        self.sort_equals = True
        self.findings: List[Finding] = []
        self._clock_seen: set = set()
        self._clock_vars: List[Tuple[Finding, str]] = []   # clock held in a macro variable
        self.email_refs: set = set()
        self.aliases: Dict[str, str] = {}                  # %let name = lib.table
        self.last = ''                                     # SYSLAST: last dataset written

    # -- provenance helpers
    def order_of(self, name: str) -> Order:
        n = self._resolve(name)
        if n in self.order:
            return self.order[n]
        if '.' in n:
            return Order('SOURCE')
        return Order('UNKNOWN')

    def add(self, rule: str, severity: str, stmt: Stmt, step: Step, evidence: str,
            parity: str = '', inherited: Optional[List[str]] = None):
        self._add_at(rule, severity, stmt, step.header.line, evidence, parity, inherited)

    def run(self) -> List[Finding]:
        for step, globals_ in iter_steps(self.stmts):
            for g in globals_:
                self._global(g)
            if step is None:
                break
            self._scan_values(step)
            if step.kind == 'data':
                self._data_step(step)
            elif step.name == 'sort':
                self._proc_sort(step)
            elif step.name == 'sql':
                self._proc_sql(step)
            elif step.name == 'export':
                self.add('ORD_OUTPUT_FILE', 'LOW', step.header, step,
                         'PROC EXPORT writes rows in dataset order')
            elif step.name in ('summary', 'means', 'freq', 'transpose'):
                self._unique_proc(step)
        self._clock_post_pass()
        spans = _scaffold_spans(self.stmts)
        self.findings = [f for f in self.findings if not any(a <= f.line <= b for a, b in spans)]
        self.findings.sort(key=lambda f: (f.line, f.rule))
        return self.findings

    def _resolve(self, name: str) -> str:
        n = _ds(name)
        m = re.fullmatch(r'&(\w+)', n)
        return _ds(self.aliases[m.group(1)]) if m and m.group(1) in self.aliases else n

    def _set_order(self, name: str, order: 'Order'):
        self.order[self._resolve(name)] = order
        self.last = self._resolve(name)

    def _unique_proc(self, step: Step):
        """PROC SUMMARY/MEANS (BY, or CLASS with NWAY), FREQ TABLES v / OUT= and TRANSPOSE BY
        write one row per key: record that so a later MERGE on the key is not flagged."""
        h, body = step.header.text, ' ; '.join(s.text for s in step.body)
        by = next((_by_vars(s.text)[0] for s in step.body if s.first_word() == 'by'), [])
        cls = next((s.text.split()[1:] for s in step.body if s.first_word() == 'class'), [])
        outs = re.findall(r'\bout\s*=\s*([\w.&]+)', h + ' ; ' + body)
        if step.name in ('summary', 'means'):
            keys = by + (cls if (re.search(r'\bnway\b', h) or not cls) else [])
            keys = keys if (by or re.search(r'\bnway\b', h)) else []
        elif step.name == 'freq':
            t = re.search(r'\btables\s+(\w+)\s*/', body)
            keys = by + [t.group(1)] if t else []
        else:
            keys = by
        for o in outs:
            self._set_order(o, Order('SORTED', list(keys), True, list(keys) if keys else None))

    def _global(self, s: Stmt):
        if s.first_word() == 'options':
            if re.search(r'\bnosortequals\b', s.text):
                self.sort_equals = False
            elif re.search(r'\bsortequals\b', s.text):
                self.sort_equals = True
        self._clock(s, None)
        a = re.fullmatch(r'%let\s+(\w+)\s*=\s*([a-z_][\w]*(?:\.[a-z_][\w]*)?)', s.text)
        if a:
            self.aliases[a.group(1)] = a.group(2)
        m = re.match(r'filename\s+(\w+)\s+email\b', s.text)
        if m:
            self.email_refs.add(m.group(1))

    def _add_at(self, rule, severity, stmt, block_start, evidence, parity='', inherited=None):
        # DI Studio / SAS Studio Flow scaffolding (job timing, contents peeks) is not business logic.
        if _SCAFFOLDING.search(stmt.text):
            return
        if rule == 'NR_CLOCK':
            if stmt.text in self._clock_seen:
                return
            self._clock_seen.add(stmt.text)
        self.findings.append(Finding(rule, severity, stmt.line, block_start, stmt.raw[:200], evidence,
                                     parity, inherited))

    # -- values that cannot be reproduced (any step)
    def _scan_values(self, step: Step):
        if step.kind == 'proc' and step.name in _RANDOM_PROCS:
            self.add('NR_RANDOM', 'HIGH', step.header, step, f'PROC {step.name.upper()} draws a random sample')
        for s in [step.header] + step.body:
            if _RANDOM.search(s.text):
                self.add('NR_RANDOM', 'HIGH', s, step, 'SAS random-number stream')
            self._clock(s, step)

    def _clock(self, s: Stmt, step: Optional[Step]):
        m = _CLOCK.search(s.text)
        if not m or s.first_word() in ('%put', 'put', 'title', 'footnote'):
            return
        clause = re.findall(r'\b(select|where|having|on|from|set|when)\b', s.text[:m.start()])
        drives = (s.first_word() in ('where', 'if', '%if', 'libname', 'filename')
                  or (clause and clause[-1] in ('where', 'having', 'on')))
        held = (re.match(r'%let\s+(\w+)', s.text) or
                re.search(r"\bsymputx?\s*\(\s*'([^']*)'", s.raw.lower()))
        sev = 'MEDIUM' if drives else 'LOW'
        why = ('run-time clock drives a filter, period, name or path' if drives
               else 'run-time clock held in a macro variable' if held
               else 'run-time clock written into the output')
        start = step.header.line if step else s.line
        before = len(self.findings)
        self._add_at('NR_CLOCK', sev, s, start, why)
        if held and len(self.findings) > before:
            self._clock_vars.append((self.findings[-1], held.group(1).strip().lower()))

    def _clock_post_pass(self):
        """A clock held in a macro variable matters when the variable is read outside logging."""
        for f, var in self._clock_vars:
            used = any(s.line > f.line and re.search(rf'&{re.escape(var)}\b', s.raw.lower())
                       and s.first_word() not in ('%put', 'put', 'title', 'footnote')
                       for s in self.stmts)
            if used:
                f.severity, f.evidence = 'MEDIUM', 'run-time clock held in a macro variable that later code reads'

    # -- PROC SORT
    def _proc_sort(self, step: Step):
        h = step.header.text
        src = _opt(h, 'data') or self.last
        out = _opt(h, 'out') or src
        by_stmt = next((s for s in step.body if s.first_word() == 'by'), None)
        if not src or not by_stmt:
            return
        by, _ = _by_vars(by_stmt.text)
        equals = self.sort_equals and not re.search(r'\bnoequals\b', h)
        inp = self.order_of(src)
        parity = 'SAS_DET' if equals and inp.kind != 'UNORDERED_SQL' else 'BOTH_NONDET'
        extra = [k for k in inp.keys if k not in by] if inp.kind == 'SORTED' else []
        if re.search(r'\bnodupkey\b', h) and by == ['_all_']:
            pass                                  # a whole-row DISTINCT: nothing to choose
        elif re.search(r'\bnodupkey\b', h) and inp.unique_on and set(inp.unique_on) <= set(by):
            pass                                  # already one row per key
        elif re.search(r'\bnodupkey\b', h):
            keep = (_keep_list(h, f'out={out}') if _opt(h, 'out') else None) or _keep_list(h, f'data={src}') \
                or inp.columns
            if keep and set(keep) <= set(by):
                sev, why = 'LOW', 'output keeps only the BY variables'
            elif extra:
                sev, why = 'MEDIUM', f'input order adds {", ".join(extra)}; ties on all keys fall back to input order'
            elif inp.kind == 'UNKNOWN':
                sev, why = 'MEDIUM', 'input is built outside this file; its order is unknown'
            elif inp.kind == 'UNORDERED_SQL':
                sev, why = 'HIGH', 'input is PROC SQL output without ORDER BY: not even SAS fixes which row is kept'
            else:
                sev, why = 'HIGH', 'input order adds no key beyond BY; the kept row is the first in input order'
            self.add('ORD_NODUPKEY', sev, step.header, step, why, parity, extra or None)
        elif re.search(r'\bnodup(?:recs)?\b', h) and by != ['_all_']:
            self.add('ORD_NODUPREC', 'MEDIUM', step.header, step,
                     'removes only adjacent identical rows after sorting by BY', parity, extra or None)
        if out:
            unique = by if re.search(r'\bnodupkey\b', h) else inp.unique_on
            self._set_order(out, Order('SORTED', by + extra, equals, unique))

    # -- PROC SQL
    def _proc_sql(self, step: Step):
        if re.search(r'\boutobs\s*=', step.header.text):
            ordered = any(re.search(r'\border\s+by\b', s.text) for s in step.body)
            self.add('ORD_ROWPOS', 'LOW', step.header, step,
                     'OUTOBS= keeps the first n rows' + (' (ordered: only ties at the cut-off)' if ordered else ''))
        for s in step.body:
            m = re.match(r'create\s+(?:table|view)\s+([\w.&]+)', s.text)
            if m:
                keys = _sql_order_keys(s.text)
                g = re.search(r'\bgroup\s+by\s+(.+?)(?:\bhaving\b|\border\s+by\b|\)\s*$|$)', s.text)
                unique = [k.strip().split('.')[-1] for k in g.group(1).split(',')] if g else None
                d = re.search(r'\bselect\s+distinct\s+(.*?)\s+from\b', s.text)
                if d and not unique and all(re.fullmatch(r'\s*[\w.]+\s*', c) for c in d.group(1).split(',')):
                    unique = [c.strip().split('.')[-1] for c in d.group(1).split(',')]
                order = Order('SORTED', keys) if keys else Order('UNORDERED_SQL')
                order.unique_on = unique
                self._set_order(m.group(1), order)
            if re.search(r'\binto\s*:', s.text):
                self._into(s, step)

    def _into(self, s: Stmt, step: Step):
        if re.search(r'\border\s+by\b', s.text):
            return
        m = re.match(r'select\s+(.*?)\s+into\s*:', s.text)
        items = _split_top(m.group(1)) if m else []
        has_group = re.search(r'\bgroup\s+by\b', s.text)
        if items and not has_group and all(_AGGREGATE.match(i.strip()) for i in items):
            return
        is_list = re.search(r'\bseparated\s+by\b', s.text) or re.search(r':\s*\w+\s*-', s.text)
        if is_list:
            self.add('ORD_INTO_FIRST', 'LOW', s, step, 'macro list built in returned row order (no ORDER BY)')
        elif has_group:
            self.add('ORD_INTO_FIRST', 'MEDIUM', s, step,
                     'scalar INTO keeps the first group returned; GROUP BY and no ORDER BY')
        else:
            self.add('ORD_INTO_FIRST', 'LOW', s, step,
                     'scalar INTO keeps the first row returned when the query returns several')

    # -- DATA step
    def _data_step(self, step: Step):
        outputs = _dataset_names(step.header.raw[4:].strip())
        set_inputs: List[str] = []
        merge_stmt: Optional[Stmt] = None
        by: List[str] = []
        for s in step.body:
            w = s.first_word()
            if w == 'set':
                set_inputs += _dataset_names(_macro_dots(s.raw[3:].strip()))
                self._read_options(s, step)
            elif w == 'merge':
                merge_stmt = s
                set_inputs += _dataset_names(_macro_dots(s.raw[5:].strip()))
                self._read_options(s, step)
            elif w == 'by' and not by:
                by, _ = _by_vars(s.text)

        inp = self.order_of(set_inputs[0]) if len(set_inputs) == 1 else Order('UNKNOWN')
        self._first_last(step, by, inp)
        self._carry(step, inp)
        self._rowpos(step)
        self._defects(step, by, merge_stmt, set_inputs)
        if merge_stmt:
            self._merge(step, merge_stmt, set_inputs, by)
        reads = any(s.first_word() in ('set', 'merge', 'update', 'infile', 'modify') for s in step.body)
        file_stmt = next((s for s in step.body if s.first_word() == 'file'
                          and not re.match(r'file\s+(?:print|log)\b', s.text)
                          and s.text.split()[1:2] not in [[r] for r in self.email_refs]
                          and not re.search(r'\bemail\b', s.text)), None)
        if file_stmt and reads:
            self.add('ORD_OUTPUT_FILE', 'LOW', file_stmt, step, 'FILE/PUT writes rows in dataset order')

        subset = next((m.group(1) for s in step.body
                       for m in [re.fullmatch(r'if\s+(?:first|last)\.(\w+)(?:\s*=\s*1)?', s.text)
                                 or re.match(r'if\s+first\.(\w+)\s+and\s+last\.\1\b', s.text)] if m), None)
        keep_stmt = next((s.text.split()[1:] for s in step.body if s.first_word() == 'keep'), None)
        if merge_stmt and by:
            out_order = Order('SORTED', list(by))
        elif len(set_inputs) == 1:
            out_order = Order(inp.kind, list(inp.keys), inp.equals, inp.unique_on)
        elif by:
            out_order = Order('SORTED', list(by))
        else:
            out_order = Order('UNKNOWN')
        if subset and subset in by:
            out_order.unique_on = by[:by.index(subset) + 1]
        for o in outputs:
            if o.lower() != '_null_':
                cols = _keep_list(step.header.text, _ds(o)) or keep_stmt
                self._set_order(o, Order(out_order.kind, list(out_order.keys), out_order.equals,
                                         out_order.unique_on, cols))

    def _read_options(self, s: Stmt, step: Step):
        for m in re.finditer(r'\b(obs|firstobs)\s*=\s*(\w+)', s.text):
            if m.group(1) == 'obs' and m.group(2) in ('0', 'max'):
                continue
            # FIRSTOBS= reads a shifted copy (next-row logic); OBS= is mostly a sample or peek
            sev = 'MEDIUM' if m.group(1) == 'firstobs' else 'LOW'
            self.add('ORD_ROWPOS', sev, s, step, f'{m.group(1).upper()}= reads rows by position')
            return
        if re.search(r'\bpoint\s*=', s.text):
            self.add('ORD_ROWPOS', 'MEDIUM', s, step, 'POINT= reads rows by position')

    def _rowpos(self, step: Step):
        # _N_ / MONOTONIC numbering is usually a count, a debug column or a fully consumed macro
        # array, so LOW; FIRSTOBS= / POINT= reads stay MEDIUM (behavior-risk-rules.md, Calibration).
        for s in step.body:
            if re.search(r'\bmonotonic\s*\(', s.text):
                self.add('ORD_ROWPOS', 'LOW', s, step, 'MONOTONIC() numbers rows in read order')
                return
            # call symput('n', _n_) stores a row count, which no row order changes
            text = re.sub(r"(call\s+symputx?\s*\(\s*(?:'_*'|\"_*\")\s*,\s*)_n_", r'\1', s.text)
            uses = re.findall(r'(?<![\w&])_n_(?!\w)(\s*(?:=|eq)\s*1\b)?', text)
            if any(not init for init in uses):
                eof = re.match(r'if\s+(?:\w+\s+and\s+)?(?:eof|end|last|fin|slut)\w*\s+then\b', text)
                if eof or re.match(r'if\s+_n_\s*(?:>|gt)\s*1\s*$', text):
                    continue          # a row count, or a "more than one row" test
                if re.match(r'call\s+symputx?\s*\(', text):
                    # a macro array name&i: usually consumed by a %DO loop over every entry
                    self.add('ORD_ROWPOS', 'LOW', s, step, '_N_ numbers a macro array in input order')
                else:
                    self.add('ORD_ROWPOS', 'LOW', s, step, '_N_ is the row position in input order')
                return

    def _carry(self, step: Step, inp: Order):
        if not any(s.first_word() in ('set', 'merge', 'update', 'infile', 'modify') for s in step.body):
            return          # one iteration: nothing carries
        assigned = {a.var for a in _assignments(step.body)}
        for s in step.body:
            w = s.first_word()
            if re.match(r'[a-z_]\w*\s*\+\s*\S', s.text) and w not in ('if', 'else', 'do', 'when'):
                why = 'sum statement carries a running value from row to row'
            elif re.search(r'\b(?:lag|dif)\d*\s*\(', s.text):
                why = 'LAG/DIF reads the value from an earlier row'
            elif w == 'retain' and re.search(r"\s(?:-?\d|'|\")", s.text[6:]) \
                    and assigned & set(re.findall(r'[a-z_]\w*', s.text[6:])):
                why = 'RETAIN with an initial value carries state from row to row'
            else:
                continue
            parity = 'BOTH_NONDET' if inp.kind == 'UNORDERED_SQL' else 'SAS_DET'
            # Mostly counters read at end of file or per-group maxima, so LOW; conversion still
            # gets the directive (behavior-risk-rules.md, Calibration).
            self.add('ORD_CARRY', 'LOW', s, step, why, parity)
            return

    def _merge(self, step: Step, stmt: Stmt, inputs: List[str], by: List[str]):
        if not by:
            self.add('ORD_MERGE_NO_BY', 'HIGH', stmt, step, 'MERGE without BY pairs rows by position')
            return
        unique = [i for i in inputs if (self.order_of(i).unique_on or None)
                  and set(self.order_of(i).unique_on) <= set(by)]
        # an input that brings only BY variables pairs nothing
        keys_only = [i for i in inputs if (_keep_list(stmt.text, _ds(i)) or [None])[0] is not None
                     and set(_keep_list(stmt.text, _ds(i))) <= set(by)]
        anti = any(re.fullmatch(r'if\s+(?:not\s+)?\w+\s+and\s+not\s+\w+', s.text) for s in step.body)
        if len(inputs) > 1 and not unique and not keys_only and not anti:
            # Usually a lookup whose uniqueness is business knowledge, so LOW
            # (behavior-risk-rules.md, Calibration).
            self.add('ORD_MERGE_M2M', 'LOW', stmt, step,
                     'no input is shown unique on the BY key; a many-to-many key pairs rows by position')

    def _first_last(self, step: Step, by: List[str], inp: Order):
        ref = next(((s, m.group(1)) for s in step.body
                    for m in [re.search(r'\b(?:first|last)\.(\w+)', s.text)] if m), None)
        if not ref or not by:
            return
        stmt, var = ref
        refs = ' '.join(s.text for s in step.body if re.search(r'\b(?:first|last)\.', s.text))
        if not re.sub(r'\b(?:not\s*\(\s*)?first\.(\w+)\s+and\s+last\.\1\b', '', refs).count('.') \
                or not re.search(r'\b(?:first|last)\.\w+', re.sub(
                    r'\bfirst\.(\w+)\s+and\s+last\.\1\b', '', refs)):
            return      # first.x and last.x only tests the group size
        if inp.unique_on and set(inp.unique_on) <= set(by):
            return      # one row per BY group: nothing to pick
        after = by[by.index(var) + 1:] if var in by else []
        inherited = after + ([k for k in inp.keys if k not in by] if inp.kind == 'SORTED' else [])
        parity = 'BOTH_NONDET' if inp.kind == 'UNORDERED_SQL' or not inp.equals else 'SAS_DET'
        if inherited:
            sev, why = 'LOW', f'rows within {var} are ordered by {", ".join(inherited)}; only full ties fall back to input order'
        elif inp.kind == 'UNKNOWN':
            sev, why = 'MEDIUM', 'input is built outside this file; its order is unknown'
        else:
            sev, why = 'HIGH', f'input is sorted only by the BY variables; which row is FIRST./LAST. {var} depends on input order'
        self.add('ORD_FIRST_LAST', sev, stmt, step, why, parity, inherited or None)


    # -- suspected SAS defects (PDV-lite pass over one DATA step)
    def _defects(self, step: Step, by: List[str], merge_stmt: Optional[Stmt], inputs: List[str]):
        body = step.body
        first_read = next((i for i, s in enumerate(body) if s.first_word() in ('set', 'merge')), len(body))
        retained, sums, declared = set(), set(), set()
        prefixes: List[str] = []                    # RETAIN a: prefix lists
        order_retains: List[Tuple[Stmt, List[str]]] = []
        for i, s in enumerate(body):
            w = s.first_word()
            if w == 'retain':
                if '_all_' in s.text:
                    return
                names = _expand_ranges(s.text[6:])
                prefixes += re.findall(r'([a-z_]\w*):', s.text[6:])
                retained.update(names)
                if i < first_read and not re.search(r"\s(?:-?\d|'|\"|&)", s.text[6:]):
                    order_retains.append((s, names))
            elif w in ('length', 'attrib', 'format', 'informat'):
                declared.update(re.findall(r'\b([a-z_]\w*)\s+(?:length\s*=\s*)?\$', s.text))
            m = re.match(r'(?:(?:if\s+.*?\s+then|else)\s+)?([a-z_]\w*)\s*\+\s*\S', s.text)
            if m and m.group(1) not in ('if', 'else', 'do', 'when', 'then'):
                sums.add(m.group(1))
        retained |= {v for v in self._vars(body) if any(v.startswith(p) for p in prefixes)}
        known_cols = set().union(*(self.columns.get(_ds(i), set()) for i in inputs)) if inputs else set()

        assigns = list(_assignments(body))
        by_var: Dict[str, List[Assign]] = {}
        for a in assigns:
            by_var.setdefault(a.var, []).append(a)
        # A variable read before the step first assigns it comes from an input dataset.
        from_input = set(by) | known_cols | _read_before_assigned(body, by_var, retained)
        # a per-group read (LAST.); a whole-file total read at END= is usually intended
        has_last = any(re.search(r'\blast\.\w+', s.text) for s in body)

        resets = set()
        if by:
            for s, g in _with_guards(body):
                if _group_boundary(g + ' ' + s.text):
                    for m in re.finditer(r'call\s+missing\s*\(([^)]*)\)', s.text):
                        resets.update(v.strip() for v in m.group(1).split(','))

        no_reset: List[Tuple[str, Stmt]] = []
        for var, items in by_var.items():
            if var in sums or var in from_input:
                continue
            first_guarded = [a for a in items if _first_guard(a.guard)]
            # Only updates that run on rows other than the first matter, and only when no other
            # statement on that row may have set the variable first (a same-row build).
            later = [a for a in items if _refers(a.rhs, var) and not _first_guard(a.guard)
                     and not any(b is not a and b.stmt.line < a.stmt.line and not _first_guard(b.guard)
                                 for b in items)]
            if var not in retained:
                if first_guarded and later:
                    self.add('DEF_MISSED_RETAIN', 'HIGH', later[0].stmt, step,
                             f'{var} is reset on FIRST./_N_=1 and updated from itself, but is not retained: '
                             'it is missing on every other row')
                elif first_guarded and len(first_guarded) == len(items):
                    own = {id(a.stmt) for a in items}
                    reader = next((s for s, g in _with_guards(body) if id(s) not in own
                                   and _refers(s.text, var) and not _first_guard(g + ' ' + s.text)
                                   and s.first_word() not in _DECLARATIONS), None)
                    if reader:
                        self.add('DEF_MISSED_RETAIN', 'HIGH', reader, step,
                                 f'{var} is set only on FIRST./_N_=1 rows and read on others without RETAIN')
            elif by and has_last and any(_refers(a.rhs, var) for a in items) and var not in resets \
                    and not any(_group_boundary(a.guard) or (not a.guard and _constant(a.rhs)) for a in items):
                no_reset.append((var, next(a for a in items if _refers(a.rhs, var)).stmt))
        if by and has_last:
            for var in sorted(sums - resets - from_input):
                if not any(_group_boundary(a.guard) or (not a.guard and _constant(a.rhs))
                           for a in by_var.get(var, [])):
                    stmt = next((s for s in body if re.search(rf'(?<![\w.]){re.escape(var)}\s*\+\s*\S', s.text)), None)
                    if stmt:
                        no_reset.append((var, stmt))
        if no_reset:
            no_reset.sort(key=lambda x: x[1].line)
            names = ', '.join(v for v, _ in no_reset[:3]) + (' ...' if len(no_reset) > 3 else '')
            self.add('DEF_RETAIN_NO_RESET', 'LOW', no_reset[0][1], step,
                     f'retained {names} accumulate(s) but are never reset at a BY-group boundary, '
                     'yet are read per group: they run across BY groups')

        # A RETAIN that only orders columns lists mostly input variables; one that lists a
        # variable the step sets only on some rows carries that value forward (a leak).
        for stmt, names in order_retains:
            assigned = [v for v in names if v in by_var and v not in from_input]
            if len(names) < 3 or len(assigned) * 2 > len(names):
                continue
            explicit = {v for st in body if st.first_word() == 'retain' and st is not stmt
                        for v in _expand_ranges(st.text[6:])}
            leaks = [v for v in assigned if v not in explicit
                     and all(a.guard for a in by_var[v])
                     and not any(a.guard in ('else', 'otherwise') for a in by_var[v])]
            if leaks:
                self.add('DEF_RETAIN_LEAK', 'LOW', stmt, step,
                         f'RETAIN used for column order also carries {", ".join(leaks[:3])}, '
                         'set only on some rows')

        self._conditional_lag(step)
        self._implicit_length(step, assigns, declared | retained_literal(body) | from_input)
        if merge_stmt and by and known_cols:
            for a in assigns:
                if a.var in known_cols and a.var not in by:
                    self.add('DEF_MERGE_OVERWRITE', 'MEDIUM', a.stmt, step,
                             f'{a.var} comes from a merged input; in a one-to-many key SAS keeps the changed value')
                    break
        if not merge_stmt and len(inputs) > 1 and self.columns:
            cols = [self.columns.get(_ds(i)) for i in inputs]
            if all(c is not None for c in cols):
                partial = set().union(*cols) - set.intersection(*cols)
                hit = next((a for a in assigns if a.var in partial and a.guard), None)
                if hit:
                    self.add('DEF_SET_CONCAT_RETAIN', 'MEDIUM', hit.stmt, step,
                             f'{hit.var} exists in only some SET inputs: rows from the others keep its last value')

    def _columns_known(self, step: Step) -> bool:
        """Every SET/MERGE input has column metadata (tables.json), so 'not an input column' is fact."""
        inputs = [n for s in step.body if s.first_word() in ('set', 'merge')
                  for n in _dataset_names(_macro_dots(s.raw.split(None, 1)[1] if ' ' in s.raw else ''))]
        return bool(inputs) and all(_ds(i) in self.columns for i in inputs)

    @staticmethod
    def _vars(body: List[Stmt]) -> set:
        return {v for s in body for v in re.findall(r'(?<![.\w&])([a-z_]\w*)', s.text)}

    def _conditional_lag(self, step: Step):
        for s, guarded in _with_guards(step.body):
            if re.search(r'\b(?:lag|dif)\d*\s*\(', s.text) and (guarded or s.first_word() in ('if', 'else', 'when')):
                self.add('DEF_CONDITIONAL_LAG', 'MEDIUM', s, step,
                         'LAG/DIF under a condition returns the value from the last time it ran, not the previous row')
                return

    def _implicit_length(self, step: Step, assigns, declared):
        first: Dict[str, int] = {}
        for a in assigns:
            lit = re.fullmatch(r"\s*(['\"])(.*)\1\s*", a.raw_rhs or '')
            if not lit or a.var in declared:
                continue
            n = max(1, len(lit.group(2)))          # '' has length 1 in SAS
            if a.var not in first:
                # Only a variable this literal creates: one read or set earlier (or tested in
                # this guard) comes from an input and already has its length.
                earlier = next(s for s in step.body if _refers(s.text, a.var))
                if earlier is not a.stmt or _refers(a.guard, a.var):
                    first[a.var] = 10 ** 6
                    continue
                first[a.var] = n
            elif n > first[a.var]:
                sev = 'MEDIUM' if self._columns_known(step) else 'LOW'
                self.add('DEF_IMPLICIT_LENGTH', sev, a.stmt, step,
                         f'{a.var} gets length {first[a.var]} from its first assignment; this value is truncated')
                first[a.var] = 10 ** 6


@dataclass
class Assign:
    var: str
    rhs: str
    raw_rhs: str
    guard: str
    stmt: Stmt


_GUARDED = re.compile(r'(?:else\s+)?if\s+(.*?)\s+then\s+(.*)|else\s+(.*)|when\s*\((.*?)\)\s*(.*)|otherwise\s+(.*)')


def _with_guards(body: List[Stmt]):
    """Yield ``(stmt, enclosing_condition)`` tracking IF ... THEN DO / END nesting; the
    condition is '' outside any conditional DO block."""
    stack: List[str] = []
    for s in body:
        t = s.text
        yield s, ' and '.join(c for c in stack if c)
        m = re.fullmatch(r'(?:else\s+)?if\s+(.*?)\s+then\s+do|(else)\s+do|when\s*\((.*)\)\s*do|(otherwise)\s+do', t)
        if m:
            stack.append(next(g for g in m.groups() if g))
        elif re.fullmatch(r'do\b.*', t):
            stack.append('')
        elif t == 'end' and stack:
            stack.pop()


def _assignments(body: List[Stmt]):
    for s, outer in _with_guards(body):
        text, raw = s.text, s.raw
        guard = ''
        m = _GUARDED.fullmatch(text)
        if m and s.first_word() in ('if', 'else', 'when', 'otherwise'):
            if m.group(2) is not None:
                guard, text = m.group(1), m.group(2)
            elif m.group(3) is not None:
                guard, text = 'else', m.group(3)
            elif m.group(5) is not None:
                guard, text = m.group(4), m.group(5)
            else:
                guard, text = 'otherwise', m.group(6)
            raw = _tail(raw, text)
        guard = ' and '.join(g for g in (outer, guard) if g)
        a = re.fullmatch(r'([a-z_]\w*)\s*=\s*(.+)', text)
        if a and a.group(1) not in ('if', 'do', 'end', 'by'):
            r = re.fullmatch(r'\s*[A-Za-z_]\w*\s*=\s*(.+)', _tail(raw, text))
            yield Assign(a.group(1), a.group(2), r.group(1) if r else '', guard, s)


def _tail(raw: str, masked_tail: str) -> str:
    """Raw text matching the last ``len(masked_tail)`` characters (masking keeps lengths)."""
    return raw[len(raw) - len(masked_tail):] if len(raw) >= len(masked_tail) else raw


_DECLARATIONS = ('retain', 'length', 'format', 'attrib', 'informat', 'label', 'keep', 'drop')


def _expand_ranges(text: str) -> List[str]:
    """Variable names in a RETAIN list, expanding numbered ranges ``a0-a7``."""
    out = []
    for m in re.finditer(r'([a-z_]\w*?)(\d+)\s*-\s*\1(\d+)|([a-z_]\w*)', text):
        if m.group(1):
            out += [f'{m.group(1)}{k}' for k in range(int(m.group(2)), int(m.group(3)) + 1)]
        else:
            out.append(m.group(4))
    return out


def _read_before_assigned(body: List[Stmt], by_var: Dict[str, List['Assign']], retained: set) -> set:
    """Assigned variables read before the step first assigns them: they come from an input.
    A retained variable updating itself (``n = n + 1``) is reading its own carried value."""
    out = set()
    for var, items in by_var.items():
        first = items[0]
        for s in body:
            if s is first.stmt:
                if _refers(first.guard, var) or (_refers(first.rhs, var) and var not in retained):
                    out.add(var)
                break
            if _refers(s.text, var) and s.first_word() not in _DECLARATIONS:
                out.add(var)
                break
    return out


def _constant(rhs: str) -> bool:
    return bool(re.fullmatch(r"\s*(?:-?[\d.]+|\.|'_*'|\"_*\")\s*", rhs or ''))


def _first_guard(guard: str) -> bool:
    return bool(re.search(r'\bfirst\.&?\w+|\b_n_\s*(?:=|eq)\s*1\b', guard or ''))


def _group_boundary(guard: str) -> bool:
    """A reset at either end of a BY group (FIRST. or LAST.) restarts the accumulator."""
    return bool(re.search(r'\b(?:first|last)\.&?\w+|\b_n_\s*(?:=|eq)\s*1\b', guard or ''))


def _refers(text: str, var: str) -> bool:
    return bool(re.search(rf'(?<![.\w&]){re.escape(var)}\b', text))


def retained_literal(body: List[Stmt]) -> set:
    """Variables whose length a RETAIN with a character literal fixes."""
    out = set()
    for s in body:
        if s.first_word() == 'retain':
            out.update(re.findall(r"([a-z_]\w*)\s+'", s.text))
    return out


def _split_top(text: str) -> List[str]:
    """Split on commas outside parentheses."""
    parts, depth, cur = [], 0, ''
    for ch in text:
        depth += (ch == '(') - (ch == ')')
        if ch == ',' and depth == 0:
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    return parts + [cur]


def analyze(src: str, columns: Optional[Dict[str, List[str]]] = None) -> List[Finding]:
    """``columns`` (dataset -> column names, e.g. from tables.json) enables the rules that
    need to know which variables come from an input."""
    return Analyzer(src, columns).run()


def behavior_score(findings: List[Dict], per_rule_cap: int = 3, total_cap: int = 20) -> int:
    """Capped score over finding dicts: severity weight, half for BOTH_NONDET."""
    per_rule: Dict[str, List[float]] = {}
    for f in findings:
        w = SEVERITY_WEIGHT[f['severity']] * (0.5 if f['parity'] == 'BOTH_NONDET' else 1.0)
        per_rule.setdefault(f['rule'], []).append(w)
    total = sum(sum(sorted(ws, reverse=True)[:per_rule_cap]) for ws in per_rule.values())
    return min(int(total), total_cap)


def risk_level(findings: List[Dict]) -> str:
    sev = {f['severity'] for f in findings}
    for level in ('HIGH', 'MEDIUM', 'LOW'):
        if level in sev:
            return level
    return 'NONE'
