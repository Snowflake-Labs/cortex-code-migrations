"""Parent-child attributes as a recursive view of depth, path and level columns.

A semantic view cannot relate a table to itself, so the recursion lives in a view and the
dimension joins that view on its key. A role joined above the key is left unflattened.
"""

from __future__ import annotations

from ..model import semantic as sm
from ..model.cube import Attribute, CubeDimension, Dimension
from ..model.naming import QuotedIdent, sql_name
from ..model.sql_shapes import create_view
from ..model.state import CompileState
from ..model.vocabulary import CheckColumn

MAX_DEPTH = 50


class ParentChildBuilder:
    def __init__(self, state: CompileState):
        self.s = state

    def build(self) -> None:
        for cd in self.s.cube.dimensions.values():
            dim = self.s.db.dimensions[cd.dimension_id]
            self._dimension(cd, dim)

    def _dimension(self, cd: CubeDimension, dim: Dimension) -> None:
        parents = [attr for attr in dim.attributes.values() if attr.usage == "Parent"]
        if not parents:
            return
        unsupported = [
            attr.name
            for attr in dim.attributes.values()
            if attr.rollup_bindings
            or attr.unary_operator_column is not None
            or attr.custom_rollup_column is not None
            or attr.custom_rollup_properties_column is not None
        ]
        if unsupported:
            for parent in parents:
                self.s.issue(
                    "error",
                    "parent_child",
                    f"{dim.name}.{parent.name}",
                    f"Unary/custom rollup metadata on {', '.join(unsupported)} is unsupported; "
                    "hierarchy not flattened. Plain SUM cannot preserve SSAS rollup semantics.",
                )
            return
        if not dim.key_attribute.key_columns:
            self.s.issue("error", "parent_child", dim.name, "Missing member key columns; not flattened")
            return
        alias = self.s.dim_tables.get((cd.id, dim.key_attribute.id))
        if not alias:
            self._above_key(cd, parents)
            return
        key_table = dim.key_attribute.key_columns[0].table_id
        for parent in parents:
            self._one(cd, dim, alias, key_table, parent)

    def _above_key(self, cd: CubeDimension, parents: list[Attribute]) -> None:
        for parent in parents:
            self.s.issue(
                "warning",
                "parent_child",
                f"{cd.name}.{parent.name}",
                f"Measure groups join [{cd.name}] above the key, so the parent-child hierarchy was not flattened",
            )

    def _one(self, cd: CubeDimension, dim: Dimension, alias: str, key_table: str, parent: Attribute) -> None:
        label = f"{dim.name}.{parent.name}"
        bound = _bindings(dim, parent, key_table)
        if bound is None:
            self.s.issue(
                "error",
                "parent_child",
                label,
                "Key, parent and name columns must share one table and the same number of columns; not flattened",
            )
            return
        key_refs, parent_refs, name_ref = bound
        columns = (
            [self.s.col_of(ref) for ref in key_refs],
            [self.s.col_of(ref) for ref in parent_refs],
            self.s.col_of(name_ref),
        )
        self._emit(cd, dim, alias, key_table, parent, label, columns)

    def _emit(
        self,
        cd: CubeDimension,
        dim: Dimension,
        alias: str,
        key_table: str,
        parent: Attribute,
        label: str,
        bound: tuple[list[str], list[str], str],
    ) -> None:
        keys, parents, name = bound
        levels = self.s.o.hierarchy_levels
        if not 1 <= levels <= MAX_DEPTH:
            self.s.issue(
                "error",
                "parent_child",
                label,
                f"Exposed hierarchy levels must be between 1 and {MAX_DEPTH}; not flattened",
            )
            return
        generated = {"HIERARCHY_DEPTH", "HIERARCHY_PATH"}
        generated.update(f"HIERARCHY_LEVEL_{level}" for level in range(1, levels + 1))
        generated.update(_level_keys(keys, levels))
        if any(key.strip('"').upper() in generated for key in keys):
            self.s.issue(
                "error", "parent_child", label, "Member key collides with generated hierarchy columns; not flattened"
            )
            return
        view_name = f"{self.s.o.view_prefix}{sql_name(dim.name)}_{sql_name(parent.name)}_HIERARCHY"
        source = self.s.view_for_table[key_table]
        first = view_name not in self.s.views
        self.s.add_view(view_name, flattened_ddl(self.s.fq(view_name), source, keys, parents, name, levels))
        if first:
            self._check(alias + "__HIERARCHY", source, self.s.fq(view_name), keys, parents, levels)
        hier = self._table(alias, view_name, keys, key_table, dim, parent, levels)
        self.s.add_relationship(alias, keys, hier, keys)
        self._columns(hier, cd, parent, levels)
        if first:
            self.s.review_notes.append(
                f"Parent-child [{dim.name}].[{parent.name}] requires mandatory data preflight before "
                "attaching or using the main semantic view: run its ordered structural checks in "
                "03_validation.sql and require every count to be 0. Generated metadata is not data proof. "
                "Group/filter each caption with ALL HIERARCHY_LEVEL_<level>_KEY_<component> columns "
                "at that level; captions and HIERARCHY_PATH alone are not member identities. "
                "This is a member-grain ancestor projection, not a descendant rollup/closure."
            )
        self.s.flattened_parent_child.add((dim.name, parent.name))
        self.s.issue(
            "info",
            "parent_child",
            label,
            f"Flattened into {view_name} with depth, caption path and {levels} caption/key-component levels "
            "(default exposure: 8); mandatory structural preflight must pass before attach/use. "
            f"Members deeper than {levels} fail exposure validation. "
            f"Chains deeper than {MAX_DEPTH} are cut off and fail reachability validation.",
        )

    def _table(
        self,
        alias: str,
        view_name: str,
        keys: list[str],
        key_table: str,
        dim: Dimension,
        parent: Attribute,
        levels: int,
    ) -> str:
        columns = keys + ["HIERARCHY_DEPTH", "HIERARCHY_PATH"] + [f"HIERARCHY_LEVEL_{i}" for i in range(1, levels + 1)]
        columns += _level_keys(keys, levels)
        return self.s.add_table(
            f"{alias}__HIERARCHY",
            self.s.fq(view_name),
            keys,
            f"Flattened parent-child hierarchy [{parent.name}] of {dim.name}.",
            key_table,
            "outrigger",
            columns,
        )

    def _columns(self, hier: str, cd: CubeDimension, parent: Attribute, levels: int) -> None:
        texts = [
            ("HIERARCHY_DEPTH", "Depth of the member in the parent-child hierarchy (1 = root)."),
            ("HIERARCHY_PATH", "Names from the root to the member, separated by '|'."),
        ]
        texts += [
            (f"HIERARCHY_LEVEL_{i}", f"Name of the member's ancestor at level {i}.") for i in range(1, levels + 1)
        ]
        texts += [
            (column, "Native ancestor key component; group with every key component at this level, not caption alone.")
            for column in _level_keys(self.s.tables[hier].primary_key, levels)
        ]
        for column, text in texts:
            name = self.s.safe_name(hier, column, column)
            self.s.tables[hier].dimensions.append(
                sm.Dimension(
                    name=name, expr=f"{hier}.{column}", description=f"{text} SSAS [{cd.name}].[{parent.name}]."
                )
            )
        for level in range(1, levels + 1):
            caption = f"{hier}.HIERARCHY_LEVEL_{level}"
            self.s.member_identities[caption] = [
                f"{hier}.HIERARCHY_LEVEL_{level}_KEY_{component}"
                for component in range(1, len(self.s.tables[hier].primary_key) + 1)
            ]

    def _check(
        self, hier: str, source: QuotedIdent, view: QuotedIdent, keys: list[str], parents: list[str], levels: int
    ) -> None:
        self.s.validation.extend(validation_sql(hier, source, view, keys, parents, levels))


def _bindings(dim: Dimension, parent: Attribute, key_table: str):
    key_attr = dim.key_attribute
    key_refs, parent_refs, name_ref = key_attr.key_columns, parent.key_columns, key_attr.display_column
    if not key_refs or len(key_refs) != len(parent_refs) or name_ref is None:
        return None
    if any(ref.table_id != key_table for ref in [*key_refs, *parent_refs, name_ref]):
        return None
    return key_refs, parent_refs, name_ref


def _level_keys(keys: list[str], levels: int) -> list[str]:
    return [
        f"HIERARCHY_LEVEL_{level}_KEY_{component}"
        for level in range(1, levels + 1)
        for component in range(1, len(keys) + 1)
    ]


def _root(keys: list[str], parents: list[str], alias: str = "") -> str:
    nulls = " AND ".join(f"{alias}{column} IS NULL" for column in parents)
    same = " AND ".join(f"{alias}{parent} = {alias}{key}" for parent, key in zip(parents, keys))
    return f"(({nulls}) OR ({same}))"


def validation_sql(
    hier: str, source: QuotedIdent, view: QuotedIdent, keys: list[str], parents: list[str], levels: int
) -> list[str]:
    grouped = ", ".join(keys)
    join = " AND ".join(f"c.{parent} = p.{key}" for parent, key in zip(parents, keys))
    reachable = " AND ".join(f"c.{key} = h.{key}" for key in keys)
    null_keys = " OR ".join(f"{key} IS NULL" for key in keys)
    some_null = " OR ".join(f"{parent} IS NULL" for parent in parents)
    some_value = " OR ".join(f"{parent} IS NOT NULL" for parent in parents)
    return [
        f"-- {hier}: MANDATORY preflight before main semantic-view attach/use. Run in order; ALL counts must be 0.\n"
        "-- Stop on source errors before querying the recursive view (duplicate keys can multiply paths).\n"
        f"SELECT COUNT(*) AS {CheckColumn.DUPLICATE_KEYS} FROM (SELECT {grouped} FROM {source} "
        f"GROUP BY {grouped} HAVING COUNT(*) > 1);",
        f"SELECT COUNT(*) AS {CheckColumn.NULL_MEMBER_KEYS} FROM {source} WHERE {null_keys};",
        f"SELECT COUNT(*) AS {CheckColumn.PARTIAL_NULL_PARENTS} FROM {source} WHERE ({some_null}) AND ({some_value});",
        f"SELECT COUNT(*) AS {CheckColumn.ORPHAN_PARENTS} FROM {source} c WHERE NOT COALESCE({_root(keys, parents, 'c.')}, FALSE) "
        f"AND NOT EXISTS (SELECT 1 FROM {source} p WHERE {join});",
        f"-- With unique non-null keys and no orphans, unreachable members indicate a cycle or depth > {MAX_DEPTH}.\n"
        "-- No all-pairs closure: use the existing bounded root reachability. Self-parent members are roots.\n"
        f"SELECT COUNT(*) AS {CheckColumn.MISSING_MEMBERS} FROM {source} c "
        f"WHERE NOT EXISTS (SELECT 1 FROM {view} h WHERE {reachable});",
        f"SELECT COUNT(*) AS {CheckColumn.DEEPER_THAN_EXPOSED} FROM {view} WHERE HIERARCHY_DEPTH > {levels};",
    ]


def flattened_ddl(
    view: QuotedIdent, source: QuotedIdent, keys: list[str], parents: list[str], name: str, levels: int
) -> str:
    ids = [f"member_key_{i}" for i in range(1, len(keys) + 1)]
    same = " AND ".join(f"c.{parent} = c.{key}" for parent, key in zip(parents, keys))
    join = " AND ".join(f"c.{parent} = h.{ident}" for parent, ident in zip(parents, ids))
    levels_sql = ",\n    ".join(
        f"hierarchy_names[{i - 1}]::VARCHAR AS HIERARCHY_LEVEL_{i}" for i in range(1, levels + 1)
    )
    label = f"COALESCE(CAST({name} AS VARCHAR), '')"
    child_label = f"COALESCE(CAST(c.{name} AS VARCHAR), '')"
    selected = ",\n    ".join(f"{ident} AS {key}" for ident, key in zip(ids, keys))
    ancestor_columns = _level_keys(keys, levels)
    # Carry native scalar keys rather than concatenating/casting them, preserving composite identity.
    root_keys = [
        key if level == 1 else f"CASE WHEN 1 = 0 THEN {key} ELSE NULL END"
        for level in range(1, levels + 1)
        for key in keys
    ]
    child_keys = [
        f"CASE WHEN h.hierarchy_depth + 1 = {level} THEN c.{key} ELSE h.{column} END"
        for level in range(1, levels + 1)
        for key, column in zip(keys, ancestor_columns[(level - 1) * len(keys) : level * len(keys)])
    ]
    return create_view(
        view,
        f"WITH RECURSIVE h ({', '.join(ids)}, hierarchy_depth, hierarchy_names, {', '.join(ancestor_columns)}) AS (\n"
        f"    SELECT {', '.join(keys)}, 1, ARRAY_CONSTRUCT({label}), {', '.join(root_keys)} FROM {source}\n"
        f"    WHERE {_root(keys, parents)}\n"
        f"    UNION ALL\n"
        f"    SELECT {', '.join(f'c.{key}' for key in keys)}, h.hierarchy_depth + 1, "
        f"ARRAY_APPEND(h.hierarchy_names, {child_label}), {', '.join(child_keys)}\n"
        f"    FROM {source} c JOIN h ON {join}\n"
        f"    WHERE NOT ({same}) AND h.hierarchy_depth < {MAX_DEPTH}\n"
        f")\nSELECT\n    {selected},\n    hierarchy_depth AS HIERARCHY_DEPTH,\n"
        f"    ARRAY_TO_STRING(hierarchy_names, '|') AS HIERARCHY_PATH,\n    {levels_sql},\n"
        f"    {', '.join(ancestor_columns)}\nFROM h",
    )
