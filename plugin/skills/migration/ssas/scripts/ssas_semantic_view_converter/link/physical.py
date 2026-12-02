"""Physical view layer: one Snowflake view per DSV table or named query, plus test-only stub tables."""

from __future__ import annotations

from dataclasses import dataclass

from ..model.cube import DsvTable
from ..model.naming import PLAIN, quote, quote_identifier, sql_name
from ..model.sql_shapes import create_view, layered, replace_columns, select_columns, with_row_id
from ..model.state import CompileState
from ..tsql import XS_TYPES, column_dependencies, single_query, translate, translate_query
from .member_text import merged_expression

ROW_ID = "SSAS_ROW_ID"

STUB_TYPES = {
    "int": "NUMBER(38,0)",
    "short": "NUMBER(38,0)",
    "long": "NUMBER(38,0)",
    "byte": "NUMBER(38,0)",
    "unsignedByte": "NUMBER(38,0)",
    "unsignedShort": "NUMBER(38,0)",
    "unsignedInt": "NUMBER(38,0)",
    "unsignedLong": "NUMBER(38,0)",
    "decimal": "NUMBER(19,4)",
    "double": "FLOAT",
    "float": "FLOAT",
    "string": "VARCHAR",
    "char": "VARCHAR",
    "dateTime": "TIMESTAMP_NTZ",
    "date": "DATE",
    "time": "TIME",
    "boolean": "BOOLEAN",
}


@dataclass
class _ViewSpec:
    table: DsvTable
    view: str
    body: str  # SELECT ... without the CREATE header
    columns: list[str]


class PhysicalLayer:
    def __init__(self, state: CompileState):
        self.s = state
        self.specs: dict[str, _ViewSpec] = {}
        self._source_names: dict[str, str] = {}

    def source_name(self, t: DsvTable) -> str:
        if t.id not in self._source_names:
            self._source_names[t.id] = self._resolve_source_name(t)
        return self._source_names[t.id]

    def _resolve_source_name(self, t: DsvTable) -> str:
        schema = self.s.o.source_schema or t.db_schema or "PUBLIC"
        if not PLAIN.fullmatch(schema):
            self.s.issue(
                "warning",
                "naming",
                t.id,
                f'Source schema {schema!r} is not a plain identifier; referenced as "{schema}". '
                "Check the migrated schema, or set --source-schema.",
            )
            schema = quote(schema)
        table_name = t.db_table or t.id
        mapping = self.s.o.target_mapping
        if mapping is not None:
            table_name = mapping.target_name(t.id, table_name)
        if self.s.o.quoted_identifiers:
            table_name = self.s.n.col(table_name)
        elif PLAIN.fullmatch(table_name):
            table_name = quote_identifier(table_name)
        elif not PLAIN.fullmatch(table_name):
            self.s.issue(
                "warning",
                "naming",
                t.id,
                f'Source table name {table_name!r} is not a plain identifier; referenced as "{table_name}". '
                "Check the migrated table name, or map it with --mapping.",
            )
            table_name = quote(table_name)
        return f"{self.s.o.source_database}.{schema}.{table_name}"

    def build(self) -> None:
        table_map = {
            t.db_table: self.source_name(t)
            for t in self.s.db.dsv_tables.values()
            if t.db_table and not t.is_named_query
        }
        for t in self.s.db.dsv_tables.values():
            view = self.s.o.view_prefix + sql_name(t.db_table or t.id)
            if self.s.o.quoted_identifiers:
                view = self.s.n.col(self.s.o.view_prefix + (t.db_table or t.id))
            self.s.view_for_table[t.id] = self.s.fq(view)
            if t.query is not None:
                try:
                    tr = translate_query(t.query, table_map)
                    body = single_query(tr.sql)
                except ValueError as e:
                    raise ValueError(f"Named query {t.id} {e}; SSAS reads a named query as one SELECT") from None
                for msg in tr.issues:
                    self.s.issue("warning", "named_query", t.id, msg)
                columns = [self.s.n.col(c.db_name) for c in t.columns.values()]
                self.specs[t.id] = _ViewSpec(t, view, body, columns)
            else:
                self.specs[t.id] = self._table_spec(t, view)
            self.s.view_columns[t.id] = self.specs[t.id].columns

    def add_row_id(self, table_id: str) -> str:
        """Give a fact view a generated unique key; many-to-many queries need one on the fact."""
        if table_id not in self.s.fact_row_ids:
            self.s.fact_row_ids.add(table_id)
            self.s.view_columns[table_id] = [ROW_ID] + self.s.view_columns[table_id]
        return ROW_ID

    def render(self) -> None:
        """Physical views go first: grain and bridge views read from them."""
        rendered = {}
        for table_id, spec in self.specs.items():
            body = spec.body
            folded = self._member_folds(table_id)
            if folded:
                body = replace_columns(folded, body)
            if table_id in self.s.fact_row_ids:
                body = with_row_id(ROW_ID, spec.columns, body)
            rendered[spec.view] = create_view(self.s.fq(spec.view), body)
        self.s.views = {**rendered, **self.s.views}

    def _member_folds(self, table_id: str) -> list[str]:
        """REPLACE items for one view: NULL-to-blank first, then the case-insensitive spelling fold."""
        merges = dict(self.s.case_merges.get(table_id, []))
        blanks = self.s.null_folds.get(table_id, [])
        items = []
        for column in [*merges, *(c for c in blanks if c not in merges)]:
            value = f"COALESCE(s.{column}, '')" if column in blanks else f"s.{column}"
            expr = merged_expression(value, merges[column]) if column in merges else value
            items.append(f"{expr} AS {column}")
        return items

    def _table_spec(self, t: DsvTable, view: str) -> _ViewSpec:
        source = self.source_name(t)
        types = {c.db_name: XS_TYPES.get(c.xs_type, "unknown") for c in t.columns.values()}
        names = {c.db_name: self.s.n.col(c.db_name) for c in t.columns.values() if not c.is_computed}
        physical = [self.s.n.col(c.db_name) for c in t.columns.values() if not c.is_computed]
        computed = self._computed_specs(t, types, names)
        columns = physical + [name for name, _, _ in computed]
        if not any(depends for _, _, depends in computed):
            items = physical + [f"{expr} AS {name}" for name, expr, _ in computed]
            return _ViewSpec(t, view, select_columns(items, source), columns)
        return _ViewSpec(t, view, layered(source, [(name, expr) for name, expr, _ in computed]), columns)

    def _computed_specs(self, table: DsvTable, types: dict, names: dict) -> list[tuple[str, str, bool]]:
        """Translate computed columns in dependency order.

        A column caught in a cycle, one that cannot be translated, and any column reading one of those
        are reported and left out.
        """
        computed = {c.db_name.strip('"').upper(): c for c in table.columns.values() if c.is_computed}
        deps = {
            key: {d.upper() for d in column_dependencies(c.expression or "")} & set(computed)
            for key, c in computed.items()
        }
        ordered: list[tuple[str, str, bool]] = []
        done: set[str] = set()
        dropped: set[str] = set()
        pending = dict(computed)
        while pending:
            ready = [key for key in pending if deps[key] <= done]
            if not ready:
                for key, column in sorted(pending.items()):
                    self.s.issue(
                        "error",
                        "computed_column",
                        f"{table.id}.{column.db_name}",
                        "Circular computed-column dependency ("
                        + ", ".join(sorted(deps[key]))
                        + "); column not emitted",
                    )
                break
            for key in ready:
                column = pending.pop(key)
                done.add(key)
                where = f"{table.id}.{column.db_name}"
                if deps[key] & dropped:
                    dropped.add(key)
                    missing = ", ".join(sorted(deps[key] & dropped))
                    self.s.issue(
                        "error", "computed_column", where, f"Reads untranslated column(s) {missing}; column not emitted"
                    )
                    continue
                rendered = translate(column.expression or "", types, names)
                if rendered.sql is None:
                    dropped.add(key)
                    for message in rendered.issues:
                        self.s.issue("error", "computed_column", where, f"{message}; column not emitted")
                    continue
                for message in rendered.issues:
                    self.s.issue("warning", "computed_column", where, message)
                name = self.s.n.col(column.db_name)
                types[column.db_name] = rendered.type
                names[column.db_name] = name
                ordered.append((name, rendered.sql, bool(deps[key])))
        return ordered

    def stub_tables(self) -> str:
        """Empty source tables shaped like the DSV, for compiling the output in a test schema."""
        stmts = [
            "-- TEST ENVIRONMENTS ONLY: empty tables shaped like the DSV, so the views and\n"
            "-- semantic views can be compiled before the real migrated tables exist."
        ]
        for t in self.s.db.dsv_tables.values():
            if t.is_named_query:
                continue
            cols = [
                f"    {self.s.n.col(c.db_name)} {STUB_TYPES.get(c.xs_type, 'VARCHAR')}"
                for c in t.columns.values()
                if not c.is_computed
            ]
            stmts.append(f"CREATE TABLE IF NOT EXISTS {self.source_name(t)} (\n" + ",\n".join(cols) + "\n);")
        return "\n\n".join(stmts) + "\n"
