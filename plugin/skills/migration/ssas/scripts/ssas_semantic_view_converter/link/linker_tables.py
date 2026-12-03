"""Dimension tables and the attributes published on them."""

from __future__ import annotations

from ..model import semantic as sm
from ..model.cube import CubeDimension, Dimension
from ..model.naming import sql_name
from ..model.sql_shapes import create_view, select_columns
from ..tsql import XS_TYPES
from .descriptions import attribute_description, table_description
from .member_checks import register_check


def ensure_dimension_table(builder, cube_dim_id: str, granularity: str | None) -> str | None:
    """Create (once) the logical table for a cube dimension role at a given granularity."""
    cd, dim = builder.s.cube_dim(cube_dim_id)
    key_attr = dim.key_attribute
    gran = granularity or key_attr.id
    cache_key = (cube_dim_id, gran)
    if cache_key in builder.s.dim_tables:
        return builder.s.dim_tables[cache_key]
    if gran == key_attr.id:
        return _key_table(builder, cd, dim, key_attr, cache_key)
    return _grain_table(builder, cd, dim, gran, cache_key)


def emit_attributes(
    builder, cd: CubeDimension, dim: Dimension, alias: str, key_table: str, attribute_ids: list[str]
) -> None:
    composite: list = []
    name_sorted: list = []
    for aid in attribute_ids:
        _emit_one(builder, cd, dim, alias, key_table, aid, composite, name_sorted)
    _attribute_notes(builder, cd, dim, composite, name_sorted)


def _key_table(builder, cd, dim, key_attr, cache_key: tuple[str, str]) -> str:
    key_table = key_attr.key_columns[0].table_id
    pk = [builder.s.col_of(key) for key in key_attr.key_columns]
    description = dim.description or table_description(sql_name(cd.name), "dimension")
    alias = builder.s.add_table(
        sql_name(cd.name),
        builder.s.view_for_table[key_table],
        pk,
        description,
        key_table,
        "dimension",
        builder.s.view_columns[key_table],
    )
    builder.s.dim_tables[cache_key] = alias
    builder.emit_attributes(cd, dim, alias, key_table, list(dim.attributes))
    return alias


def _grain_table(builder, cd, dim, gran: str, cache_key: tuple[str, str]) -> str | None:
    gattr = dim.attributes.get(gran)
    cols, tables = _grain_columns(builder, dim, gran)
    if gattr is None or len(tables) != 1:
        builder.s.issue(
            "error",
            "granularity",
            cd.name,
            f"Granularity attribute [{gran}] spans {len(tables)} tables; grain view not generated",
        )
        builder.s.dim_tables[cache_key] = None
        return None
    table_id = tables.pop()
    view = f"{builder.s.o.view_prefix}{sql_name(dim.name)}_BY_{sql_name(gattr.name)}"
    builder.s.add_view(
        view,
        create_view(builder.s.fq(view), select_columns(cols, builder.s.view_for_table[table_id], distinct=True)),
    )
    alias = _register_grain(builder, cd, dim, gattr, table_id, view, cols)
    builder.s.dim_tables[cache_key] = alias
    builder.emit_attributes(cd, dim, alias, table_id, dim.closure(gran))
    _grain_note(builder, cd, dim, gattr, gran, alias)
    return alias


def _grain_columns(builder, dim, gran: str) -> tuple[list[str], set[str]]:
    cols, tables = [], set()
    for aid in dim.closure(gran):
        attr = dim.attributes[aid]
        for ref in attr.key_columns + ([attr.name_column] if attr.name_column else []):
            tables.add(ref.table_id)
            column = builder.s.col_of(ref)
            if column not in cols:
                cols.append(column)
    return cols, tables


def _register_grain(builder, cd, dim, gattr, table_id: str, view: str, cols: list[str]) -> str:
    pk = [builder.s.col_of(key) for key in gattr.key_columns]
    description = dim.description or table_description(sql_name(cd.name), "grain")
    return builder.s.add_table(sql_name(cd.name), builder.s.fq(view), pk, description, table_id, "grain", cols)


def _grain_note(builder, cd, dim, gattr, gran: str, alias: str) -> None:
    closure = dim.closure(gran)
    dropped = [dim.attributes[attr].name for attr in dim.attributes if attr not in closure]
    builder.s.issue(
        "info",
        "granularity",
        cd.name,
        f"Measure groups join this role at [{gattr.name}], above the key; a DISTINCT grain view keeps the "
        f"{len(closure)} attributes that depend on it. Not available on this role: "
        + (", ".join(sorted(dropped)) or "none"),
    )


def _emit_one(
    builder, cd, dim, alias: str, key_table: str, aid: str, composite: list[str], name_sorted: list[str]
) -> None:
    attr = dim.attributes[aid]
    if not attr.visible and not builder.s.o.include_hidden_attributes:
        return
    ref = attr.display_column
    target = alias if ref.table_id == key_table else builder.ensure_outrigger(cd, alias, key_table, ref.table_id)
    if target is None:
        return
    column = builder.s.col_of(ref)
    name = builder.s.safe_name(target, sql_name(attr.name), column)
    _remember(builder, cd, dim, attr, target, name, column, composite, name_sorted)


def _remember(
    builder, cd, dim, attr, target: str, name: str, column: str, composite: list[str], name_sorted: list[str]
) -> None:
    source_type = XS_TYPES.get(getattr(builder.s.db.column(attr.display_column), "xs_type", ""), "unknown")
    notes = [f"SSAS [{cd.name}].[{attr.name}]"]
    if attr.display_folder:
        notes.append(f"folder {attr.display_folder}")
    if not attr.visible:
        notes.append("hidden in SSAS")
    if len(attr.key_columns) > 1:
        composite.append(attr.name)
    if (attr.has_separate_name or builder.converts_caption(attr)) and attr.order_by == "Key":
        name_sorted.append(attr.name)
    key = f"{target}.{name}"
    description = attr.description or attribute_description(cd, dim, attr)
    register_check(builder, attr, target)
    builder.s.tables[target].dimensions.append(
        sm.Dimension(
            name=name,
            expr=builder.caption(target, column, attr),
            description=f"{description} ({'; '.join(notes)})",
            time=source_type == "date" and not builder.converts_caption(attr),
        )
    )
    builder.s.dimension_names.setdefault((cd.id, attr.id), key)
    builder.s.attribute_tables.setdefault((cd.id, attr.id), target)


def _attribute_notes(builder, cd, dim, composite: list[str], name_sorted: list[str]) -> None:
    if composite:
        builder.s.issue(
            "warning",
            "composite_key",
            cd.name,
            "Composite-key captions require all emitted member key components to preserve identity: "
            + ", ".join(composite),
        )
    if name_sorted:
        builder.s.review_notes.append(
            f"{cd.name}: these attributes sort by key in SSAS, not alphabetically; order by the matching *_KEY "
            f"dimension when one exists: {', '.join(name_sorted)}."
        )
    if dim.unknown_member and dim.unknown_member != "None":
        builder.s.review_notes.append(
            f"{cd.name}: SSAS shows fact rows without a matching member under an Unknown member; in the semantic "
            "view they appear with a NULL value."
        )
    if dim.has_security:
        builder.s.issue(
            "info", "security", cd.name, "Dimension attribute security is not carried onto the semantic view."
        )
