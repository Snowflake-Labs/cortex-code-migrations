"""Boolean, arithmetic, and primary expression rules."""

from __future__ import annotations

from .rules import RuleBase
from .tokens import (
    BOOL,
    DATE,
    NUM,
    STR,
    UNKNOWN,
    Result,
    Tok,
    quote_ident,
    snowflake_string,
    tsql_string_value,
)


class ExpressionRules(RuleBase):
    """Recursive-descent rules from OR down to primaries; each returns the Snowflake SQL and its type family."""

    def or_expr(self) -> Result:
        left = self.and_expr()
        while self.is_("kw", "OR"):
            self.take()
            right = self.and_expr()
            left = Result(f"{left.sql} OR {right.sql}", BOOL)
        return left

    def and_expr(self) -> Result:
        left = self.not_expr()
        while self.is_("kw", "AND"):
            self.take()
            right = self.not_expr()
            left = Result(f"{left.sql} AND {right.sql}", BOOL)
        return left

    def not_expr(self) -> Result:
        if self.is_("kw", "NOT"):
            self.take()
            inner = self.not_expr()
            return Result(f"NOT {inner.sql}", BOOL)
        return self.comparison()

    def comparison(self) -> Result:
        left = self.additive()
        while True:
            if self.peek_value("op") in ("=", "<>", "!=", "<", ">", "<=", ">="):
                op = self.take().value
                right = self.additive()
                left = Result(f"{left.sql} {op} {right.sql}", BOOL)
            elif self.is_("kw", "IS"):
                self.take()
                neg = " NOT" if self.is_("kw", "NOT") else ""
                if neg:
                    self.take()
                self.take("kw", "NULL")
                left = Result(f"{left.sql} IS{neg} NULL", BOOL)
            elif self.is_("kw", "NOT") and (
                self.is_("kw", "IN", 1) or self.is_("kw", "LIKE", 1) or self.is_("kw", "BETWEEN", 1)
            ):
                self.take()
                left = self.postfix_predicate(left, negate=True)
            elif self.is_("kw", "IN") or self.is_("kw", "LIKE") or self.is_("kw", "BETWEEN"):
                left = self.postfix_predicate(left, negate=False)
            else:
                return left

    def postfix_predicate(self, left: Result, negate: bool) -> Result:
        neg = "NOT " if negate else ""
        kw = self.take("kw").value
        if kw == "IN":
            self.take("op", "(")
            items = [self.or_expr().sql]
            while self.is_("op", ","):
                self.take()
                items.append(self.or_expr().sql)
            self.take("op", ")")
            return Result(f"{left.sql} {neg}IN ({', '.join(items)})", BOOL)
        if kw == "LIKE":
            pattern = self.additive()
            return Result(f"{left.sql} {neg}LIKE {pattern.sql}", BOOL)
        low = self.additive()
        self.take("kw", "AND")
        high = self.additive()
        return Result(f"{left.sql} {neg}BETWEEN {low.sql} AND {high.sql}", BOOL)

    def additive(self) -> Result:
        left = self.multiplicative()
        while self.peek_value("op") in ("+", "-", "||"):
            op = self.take().value
            right = self.multiplicative()
            left = self.combine(left, op, right)
        return left

    def combine(self, left: Result, op: str, right: Result) -> Result:
        if op == "+":
            if left.type == STR and right.type == STR:
                return Result(f"{left.sql} || {right.sql}", STR)
            if STR in (left.type, right.type) and UNKNOWN in (left.type, right.type):
                self.issues.append(
                    f"'+' between a string and an operand of unknown type was translated as concatenation: {left.sql} + {right.sql}"
                )
                return Result(f"{left.sql} || {right.sql}", STR)
            if STR in (left.type, right.type):
                self.issues.append(
                    f"'+' between a string and a {NUM if NUM in (left.type, right.type) else 'non-string'} value: SQL Server converts the string to a number here. Kept as addition: {left.sql} + {right.sql}"
                )
            if DATE in (left.type, right.type):
                self.issues.append(
                    f"Date arithmetic with '+' (adds days in SQL Server); verify: {left.sql} + {right.sql}"
                )
            return Result(f"{left.sql} + {right.sql}", NUM if left.type != DATE else DATE)
        if op == "||":
            return Result(f"{left.sql} || {right.sql}", STR)
        return Result(f"{left.sql} - {right.sql}", NUM)

    def multiplicative(self) -> Result:
        left = self.unary()
        while self.peek_value("op") in ("*", "/", "%"):
            op = self.take().value
            right = self.unary()
            left = Result(f"{left.sql} {op} {right.sql}", NUM)
        return left

    def unary(self) -> Result:
        if self.is_("op", "-") or self.is_("op", "+"):
            op = self.take().value
            inner = self.unary()
            return Result(f"{op}{inner.sql}", NUM)
        return self.primary()

    def primary(self) -> Result:
        t = self.peek()
        if t is None:
            raise ValueError("Unexpected end of expression")
        if t.kind == "str":
            return self._string_literal()
        if t.kind == "num":
            self.take()
            return Result(t.value, NUM)
        if t.kind == "kw":
            return self._keyword(t)
        if t.kind == "op" and t.value == "(":
            return self._parenthesized()
        if t.kind in ("ident", "bracket"):
            if t.kind == "ident" and self.is_("op", "(", 1):
                return self.function_call()
            return self.column_ref()
        raise ValueError(f"Unexpected token {t.value!r}")

    def _string_literal(self) -> Result:
        return Result(snowflake_string(tsql_string_value(self.take().value)), STR)

    def _keyword(self, token) -> Result:
        if token.value == "NULL":
            self.take()
            return Result("NULL", UNKNOWN)
        if token.value == "CASE":
            return self.case_expr()
        if token.value == "CAST":
            return self.cast_expr()
        if token.value == "CONVERT":
            return self.convert_expr()
        raise ValueError(f"Unexpected token {token.value!r}")

    def _parenthesized(self) -> Result:
        self.take()
        inner = self.or_expr()
        self.take("op", ")")
        return Result(f"({inner.sql})", inner.type)

    def column_ref(self) -> Result:
        parts = [self._ident(self.take())]
        while self.is_("op", ".") and (self.is_("ident", offset=1) or self.is_("bracket", offset=1)):
            self.take()
            parts.append(self._ident(self.take()))
        name = parts[-1]
        self.dependencies.add(name)
        col_type = self.column_types.get(name.lower(), UNKNOWN)
        mapped = self.column_names.get(name.lower(), name)
        rendered = mapped if mapped.startswith('"') else quote_ident(mapped)
        return Result(".".join(parts[:-1] + [rendered]), col_type)

    @staticmethod
    def _ident(tok: Tok) -> str:
        return tok.value[1:-1] if tok.kind == "bracket" else tok.value

    def case_expr(self) -> Result:
        self.take("kw", "CASE")
        base = None
        if not self.is_("kw", "WHEN"):
            base = self.or_expr()
        parts, types = [], []
        while self.is_("kw", "WHEN"):
            self.take()
            cond = self.or_expr()
            self.take("kw", "THEN")
            val = self.or_expr()
            parts.append(f"WHEN {cond.sql} THEN {val.sql}")
            types.append(val.type)
        if self.is_("kw", "ELSE"):
            self.take()
            val = self.or_expr()
            parts.append(f"ELSE {val.sql}")
            types.append(val.type)
        self.take("kw", "END")
        known = [t for t in types if t != UNKNOWN]
        out_type = known[0] if known else UNKNOWN
        head = f"CASE {base.sql} " if base else "CASE "
        return Result(head + " ".join(parts) + " END", out_type)
