"""Case-insensitive member merges and NULL folds registered on the compile state."""

from __future__ import annotations

from ..model.cube import Attribute, ColumnRef, MemberDataItem
from ..model.vocabulary import CheckColumn
from .member_checks import case_collision_sql


def _name_as_key(attribute: Attribute) -> bool:
    """A non-key attribute whose only key is a case-insensitive text column that is also its caption."""
    if attribute.is_key or len(attribute.key_columns) != 1 or len(attribute.key_items) != 1:
        return False
    item = attribute.key_items[0]
    return item.is_text and item.case_insensitive and not attribute.has_separate_name


def _refs(refs: list[ColumnRef]) -> set[tuple[str, str]]:
    return {(ref.table_id, ref.column_id) for ref in refs}


def case_merges(state) -> dict[tuple[str, str], MemberDataItem]:
    """Columns whose spellings SSAS folds into one member and that no join, key or other attribute reads."""
    eligible: dict[tuple[str, str], MemberDataItem] = {}
    blocked: set[tuple[str, str]] = set()
    for cd in state.cube.dimensions.values():
        for attribute in state.db.dimensions[cd.dimension_id].attributes.values():
            if not _name_as_key(attribute):
                blocked |= _refs(attribute.key_columns + ([attribute.name_column] if attribute.name_column else []))
                continue
            ref = attribute.key_columns[0]
            if not _source_is_text(state, (ref.table_id, ref.column_id)):
                blocked.add((ref.table_id, ref.column_id))
                continue
            if eligible.setdefault((ref.table_id, ref.column_id), attribute.key_items[0]) != attribute.key_items[0]:
                blocked.add((ref.table_id, ref.column_id))
    blocked |= _join_columns(state)
    return {key: item for key, item in eligible.items() if key not in blocked}


def _join_columns(state) -> set[tuple[str, str]]:
    """Columns that join tables or key a measure group; their NULLs mean 'no member', not a value."""
    blocked: set[tuple[str, str]] = set()
    for group in state.cube.measure_groups.values():
        for usage in group.dimensions:
            blocked |= _refs(usage.fact_columns)
            if usage.granularity_attribute_id:
                _, dimension = state.cube_dim(usage.cube_dimension_id)
                granularity = dimension.attributes.get(usage.granularity_attribute_id)
                blocked |= _refs(granularity.key_columns) if granularity else set()
    for relation in state.db.dsv_relationships:
        blocked |= {(relation.child_table, column) for column in relation.child_columns}
        blocked |= {(relation.parent_table, column) for column in relation.parent_columns}
    return blocked


_BLANK_MODES = {"Automatic", "ZeroOrBlank"}


def _attribute_items(attribute: Attribute) -> list[tuple[ColumnRef, MemberDataItem]]:
    items = list(zip(attribute.key_columns, attribute.key_items, strict=False))
    if attribute.name_column is not None and attribute.name_item is not None:
        items.append((attribute.name_column, attribute.name_item))
    return items


def null_folds(state) -> tuple[set[tuple[str, str]], dict[tuple[str, str], str]]:
    """Text member columns SSAS stores as '' when NULL (NullProcessing Automatic/ZeroOrBlank).

    Returns the columns to fold and, for columns left alone, why: SSAS would also store a non-text
    NULL as zero, which the converter does not reproduce. Join and key columns are never folded:
    there NULL means "no member", which the semantic view must keep.
    """
    modes: dict[tuple[str, str], set[tuple[str, bool]]] = {}
    for cd in state.cube.dimensions.values():
        for attribute in state.db.dimensions[cd.dimension_id].attributes.values():
            for ref, item in _attribute_items(attribute):
                modes.setdefault((ref.table_id, ref.column_id), set()).add((item.null_processing, item.is_text))
    joins = _join_columns(state)
    folds, skipped = set(), {}
    for key, seen in modes.items():
        if key in joins or not any(mode in _BLANK_MODES for mode, _ in seen):
            continue
        if any(mode not in _BLANK_MODES for mode, _ in seen):
            skipped[key] = "attributes on this column disagree on NullProcessing"
        elif not all(is_text for _, is_text in seen):
            skipped[key] = "non-text NullProcessing ZeroOrBlank stores NULL as zero in SSAS; kept as NULL"
        elif not _source_is_text(state, key):
            skipped[key] = "text member over a non-text source column; '' cannot be stored, kept as NULL"
        else:
            folds.add(key)
    return folds, skipped


def _source_is_text(state, key: tuple[str, str]) -> bool:
    """COALESCE(col, '') only type-checks when the DSV column itself is a string."""
    table = state.db.dsv_tables.get(key[0])
    column = table.columns.get(key[1]) if table else None
    return column is not None and column.xs_type == "string"


def register_null_folds(state) -> None:
    folds, skipped = null_folds(state)
    for table_id, column_id in sorted(folds):
        column = state.col_of(ColumnRef(table_id, column_id))
        state.null_folds.setdefault(table_id, []).append(column)
        view = state.view_for_table[table_id]
        state.validation.append(
            f"-- {view}.{column}: SSAS stores a NULL member value as ''\n"
            f"SELECT COUNT(*) AS {CheckColumn.NULL_MEMBERS} FROM {view} WHERE {column} IS NULL;"
        )
    by_reason: dict[str, list[str]] = {}
    for table_id, column_id in sorted(skipped):
        by_reason.setdefault(skipped[(table_id, column_id)], []).append(f"{table_id}.{column_id}")
    for reason, columns in by_reason.items():
        state.issue("warning", "null_processing", f"{len(columns)} member columns", f"{reason}: {', '.join(columns)}")


def register_case_merges(state) -> None:
    for (table_id, column_id), item in case_merges(state).items():
        column = state.col_of(ColumnRef(table_id, column_id))
        state.case_merges.setdefault(table_id, []).append((column, item))
        view = state.view_for_table[table_id]
        state.validation.append(
            f"-- {view}.{column}: one spelling per case-insensitive member\n" + case_collision_sql(view, column, item)
        )
