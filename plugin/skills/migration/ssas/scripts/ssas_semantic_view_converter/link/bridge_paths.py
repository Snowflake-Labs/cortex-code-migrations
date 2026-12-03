"""Many-to-many link decisions and the DISTINCT bridge view.

Dimensions a measure group reaches through the same intermediate measure group and shared key resolve
jointly in SSAS: a fact row counts under a tuple (A, B) only when one intermediate row carries both
members. Such dimensions share one bridge over the intermediate group's keys; a dimension alone on its
intermediate keeps its own (shared key, member key) bridge.
"""

from __future__ import annotations

from ..model.cube import MeasureGroup, MeasureGroupDimension
from ..model.naming import BRIDGE_PREFIX, sql_name
from ..model.sql_shapes import create_view, select_columns


def link_many_to_many(
    builder, measure_group: MeasureGroup, measure_group_dimension: MeasureGroupDimension, reach: set[str]
):
    """Record the link in the bridge plan; return the pending link when a bridge can be built."""
    cd, _dim = builder.s.cube_dim(measure_group_dimension.cube_dimension_id)
    inter = builder.s.cube.measure_groups.get(measure_group_dimension.intermediate_measure_group_id or "")
    inter_name = inter.name if inter else (measure_group_dimension.intermediate_measure_group_id or "?")
    label = f"{measure_group.name}/{cd.name}"
    plan = {"measure_group": measure_group.name, "dimension": cd.name, "intermediate": inter_name}
    builder.s.bridge_plan.append(plan)
    shared = _accepted_shared(
        builder, measure_group, measure_group_dimension, reach, cd, inter, inter_name, label, plan
    )
    if shared is None or not shared_proved(builder, measure_group, inter, label, plan, shared):
        return None
    return {
        "measure_group_dimension": measure_group_dimension,
        "inter": inter,
        "inter_name": inter_name,
        "label": label,
        "plan": plan,
        "cd": cd,
        "shared": shared,
    }


def connect_many_to_many(builder, measure_group: MeasureGroup, links: list[dict]) -> None:
    """Bridge one measure group's pending links, jointly per (intermediate group, shared dimension)."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for link in links:
        groups.setdefault((link["inter"].id, link["shared"][0]), []).append(link)
    for group in groups.values():
        selected = (
            [
                (
                    link,
                    _bridge_select(
                        builder, link["inter"], link["shared"][0], link["measure_group_dimension"].cube_dimension_id
                    ),
                )
                for link in group
            ]
            if len(group) > 1
            else []
        )
        for link, select in selected:
            if select is None:
                link["plan"].update(status="unsupported", reason="many-to-many dimension table was not generated")
        joint = [(link, select) for link, select in selected if select is not None]
        if len(joint) > 1:
            _connected_joint(builder, measure_group, joint)
        elif len(group) == 1 or joint:
            _connected(builder, measure_group, group[0] if len(group) == 1 else joint[0][0])


def _accepted_shared(builder, measure_group, measure_group_dimension, reach, cd, inter, inter_name, label, plan):
    """The shared dimension to bridge, or None when this link is already recorded as unsupported."""
    fact_reach = {alias for (cid, _), alias in builder.s.dim_tables.items() if cid == cd.id and alias} & reach
    if fact_reach:
        builder.s.issue(
            "warning",
            "many_to_many",
            label,
            f"SSAS resolves this through [{inter_name}], but the semantic view already reaches it through "
            f"regular or reference relationships ({', '.join(sorted(fact_reach))}). Check both give the same result.",
        )
        plan.update(status="ambiguous", paths=sorted(fact_reach))
        return None
    if inter is None:
        builder.s.issue(
            "error",
            "many_to_many",
            label,
            f"Intermediate measure group [{inter_name}] of this many-to-many dimension is not in the cube",
        )
        plan.update(status="unsupported", reason="intermediate measure group not found")
        return None
    shared = builder._shared_regular_dimension(measure_group, inter)
    if shared is None:
        builder.s.issue(
            "error",
            "many_to_many",
            label,
            f"[{measure_group.name}] and [{inter_name}] share no regular dimension at its key; no bridge possible",
        )
        plan.update(status="unsupported", reason="no shared regular dimension at the key grain")
        return None
    if not builder._reaches(inter, measure_group_dimension.cube_dimension_id):
        builder.s.issue(
            "error",
            "many_to_many",
            label,
            f"[{cd.name}] is not a regular dimension of [{inter_name}], or a reference through one",
        )
        plan.update(status="unsupported", reason="dimension unreachable through the intermediate measure group")
        return None
    return shared


def shared_proved(builder, measure_group, inter, label, plan, shared) -> bool:
    shared_id, dropped_shared = shared
    if builder.s.dim_tables.get((shared_id, builder.s.cube_dim(shared_id)[1].key_attribute.id)) is None:
        plan.update(status="unsupported", reason="shared dimension table was not generated")
        return False
    for other in dropped_shared:
        if not builder._validate_shared_key_determines(shared_id, other, (measure_group, inter)):
            builder.s.issue(
                "error",
                "many_to_many",
                label,
                "The shared-key dependency or measure-group bindings cannot be proved from DSV metadata.",
            )
            plan.update(status="unsupported", reason="shared-key proof unavailable")
            return False
    return True


def _shared_table(builder, shared_id: str) -> str:
    return builder.s.dim_tables[(shared_id, builder.s.cube_dim(shared_id)[1].key_attribute.id)]


def _connected(builder, measure_group, link) -> None:
    measure_group_dimension, inter, cd = link["measure_group_dimension"], link["inter"], link["cd"]
    shared_id = link["shared"][0]
    shared_table = _shared_table(builder, shared_id)
    key = (inter.id, shared_id, measure_group_dimension.cube_dimension_id)
    if key not in builder._bridges:
        bridge = builder._build_bridge(inter, shared_id, shared_table, measure_group_dimension.cube_dimension_id)
        if bridge is None:
            link["plan"].update(status="unsupported", reason="many-to-many dimension table was not generated")
            return
        builder._bridges[key] = bridge
    _resolved(
        builder,
        measure_group,
        link,
        builder._bridges[key],
        f"A fact row counts under every [{cd.name}] member its shared key links to, so members can add "
        "up to more than the total, as in SSAS.",
    )


def _connected_joint(builder, measure_group, joint: list[tuple[dict, tuple]]) -> None:
    inter = joint[0][0]["inter"]
    shared_id = joint[0][0]["shared"][0]
    names = [link["cd"].name for link, _ in joint]
    key = (inter.id, shared_id, frozenset(link["measure_group_dimension"].cube_dimension_id for link, _ in joint))
    if key not in builder._bridges:
        builder._bridges[key] = _register_joint_bridge(
            builder, inter, shared_id, _shared_table(builder, shared_id), joint
        )
    bridge = builder._bridges[key]
    for link, _ in joint:
        link["plan"]["joint_with"] = [name for name in names if name != link["cd"].name]
        _resolved(
            builder,
            measure_group,
            link,
            bridge,
            f"[{link['cd'].name}] shares [{inter.name}] with {', '.join(f'[{n}]' for n in names if n != link['cd'].name)}: "
            "one bridge carries all their members, so a fact row counts under a member tuple only when "
            "one intermediate row carries every member of it, as in SSAS.",
        )


def _resolved(builder, measure_group, link, bridge: str, semantics: str) -> None:
    shared_id, dropped_shared = link["shared"]
    fact = builder.s.fact_alias[measure_group.id]
    builder._ensure_fact_key(fact)
    builder.s.fact_bridges.setdefault(fact, set()).add(bridge)
    builder.s.issue(
        "warning",
        "many_to_many",
        link["label"],
        f"Resolved through bridge {bridge} on [{link['inter_name']}]. {semantics}",
    )
    link["plan"].update(
        status="resolved",
        bridge=bridge,
        shared_dimension=builder.s.cube_dim(shared_id)[0].name,
        also_shared=[builder.s.cube_dim(other)[0].name for other in dropped_shared],
    )


def build_bridge(builder, inter: MeasureGroup, shared_id: str, shared_table: str, cube_dim_id: str) -> str | None:
    """DISTINCT (shared key, member key) over the intermediate fact, for one many-to-many dimension.

    One dimension per bridge: a bridge carrying two would repeat each pair once per member of the other.
    """
    selected = _bridge_select(builder, inter, shared_id, cube_dim_id)
    if selected is None:
        return None
    return _register_bridge(builder, inter, shared_id, shared_table, cube_dim_id, *selected)


def _bridge_select(builder, inter: MeasureGroup, shared_id: str, cube_dim_id: str, parent_alias: str = "p"):
    by_id = {item.cube_dimension_id: item for item in inter.dimensions}
    shared, measure_group_dimension = by_id[shared_id], by_id[cube_dim_id]
    target = builder.linker.ensure_dimension_table(cube_dim_id, builder._grain(measure_group_dimension))
    if target is None:
        return None
    member = builder.s.tables[target].primary_key
    shared_keys = builder.s.cube_dim(shared_id)[1].key_attribute.key_columns
    if (
        not member
        or len(shared.fact_columns) != len(shared_keys)
        or any(ref.table_id != inter.fact_table_id for ref in shared.fact_columns)
        or not builder._physical_columns(shared.fact_columns)
    ):
        return None
    keys = [builder.s.col_of(ref) for ref in shared.fact_columns]
    src = builder.s.view_for_table[inter.fact_table_id]
    if measure_group_dimension.kind == "Regular":
        if (
            len(measure_group_dimension.fact_columns) != len(member)
            or any(ref.table_id != inter.fact_table_id for ref in measure_group_dimension.fact_columns)
            or not builder._physical_columns(measure_group_dimension.fact_columns)
        ):
            return None
        fk = [builder.s.col_of(ref) for ref in measure_group_dimension.fact_columns]
        select = [f"f.{col}" for col in keys] + [
            f"f.{col}" + (f" AS {mem}" if col != mem else "") for col, mem in zip(fk, member)
        ]
        return target, member, keys, select, f"{src} f"
    return _referenced_select(builder, by_id, measure_group_dimension, keys, member, src, target, parent_alias)


def _referenced_select(builder, by_id, measure_group_dimension, keys, member, src, target, p="p"):
    parent = by_id[measure_group_dimension.intermediate_cube_dimension_id]
    parent_table = builder.linker.ensure_dimension_table(parent.cube_dimension_id, builder._grain(parent))
    if parent_table is None:
        return None
    attr = builder.linker.attribute(parent.cube_dimension_id, measure_group_dimension.intermediate_attribute_id)
    parent_keys = builder.s.tables[parent_table].primary_key
    if (
        attr is None
        or len(attr.key_columns) != len(member)
        or len(parent.fact_columns) != len(parent_keys)
        or not builder._physical_columns(parent.fact_columns + attr.key_columns)
    ):
        return None
    ref_cols = [builder.s.col_of(ref) for ref in attr.key_columns]
    if any(col not in builder.s.tables[parent_table].columns for col in ref_cols):
        return None
    join = " AND ".join(
        f"f.{builder.s.col_of(col)} = {p}.{pk}"
        for col, pk in zip(parent.fact_columns, builder.s.tables[parent_table].primary_key)
    )
    select = [f"f.{col}" for col in keys] + [
        f"{p}.{col}" + (f" AS {mem}" if col != mem else "") for col, mem in zip(ref_cols, member)
    ]
    source = f"{src} f JOIN {builder.s.tables[parent_table].view} {p} ON {join}"
    return target, member, keys, select, source


def _register_bridge(builder, inter, shared_id, shared_table, cube_dim_id, target, member, keys, select, source) -> str:
    cd = builder.s.cube_dim(cube_dim_id)[0]
    alias = builder.s.unique_alias(f"{BRIDGE_PREFIX}{sql_name(inter.name)}_{sql_name(cd.name)}")
    view = f"{builder.s.o.view_prefix}{alias}"
    bridge = builder.s.add_table(
        alias,
        builder.s.fq(view),
        keys + member,
        f"Many-to-many bridge from {cd.name} to the {builder.s.cube_dim(shared_id)[0].name} "
        f"keys it is linked to, through {inter.name}.",
        inter.fact_table_id,
        "bridge",
        keys + member,
    )
    builder.s.add_view(
        view,
        create_view(
            builder.s.fq(view),
            select_columns(
                select, source, distinct=True, where=[f"{item.split(' AS ')[0]} IS NOT NULL" for item in select]
            ),
        ),
    )
    builder.s.add_relationship(bridge, keys, shared_table, builder.s.tables[shared_table].primary_key)
    builder.s.add_relationship(bridge, member, target, builder.s.tables[target].primary_key)
    builder.s.bridge_targets[bridge] = [(shared_table, target, cube_dim_id)]
    return bridge


def _register_joint_bridge(builder, inter, shared_id, shared_table, joint: list[tuple[dict, tuple]]) -> str:
    """DISTINCT (shared key, every member key) over the intermediate fact: one row per member tuple it carries."""
    dims = [link["measure_group_dimension"].cube_dimension_id for link, _ in joint]
    # Reference members need their own parent alias; re-select so each join is distinct.
    selects = [
        _bridge_select(builder, inter, shared_id, cube_dim_id, parent_alias=f"p{index}")
        for index, cube_dim_id in enumerate(dims)
    ]
    keys = selects[0][2]
    src = builder.s.view_for_table[inter.fact_table_id]
    columns, items, joins, members = list(keys), [f"f.{col}" for col in keys], [], []
    for (link, _), (target, member, _keys, select, source) in zip(joint, selects):
        names = []
        for item, mem in zip(select[len(keys) :], member):
            name = (
                mem
                if mem.strip('"').upper() not in {c.strip('"').upper() for c in columns}
                else sql_name(f"{link['cd'].name}_{mem.strip(chr(34))}")
            )
            expr = item.split(" AS ")[0]
            items.append(expr + (f" AS {name}" if expr.split(".", 1)[1] != name else ""))
            columns.append(name)
            names.append(name)
        if source != f"{src} f":
            # LEFT: a reference member missing for one row must not hide that row from the other members.
            joins.append("LEFT " + source[len(f"{src} f ") :])
        members.append((link, target, member, names))
    alias = builder.s.unique_alias(
        f"{BRIDGE_PREFIX}{sql_name(inter.name)}_BY_{sql_name(builder.s.cube_dim(shared_id)[0].name)}"
    )
    view = f"{builder.s.o.view_prefix}{alias}"
    listed = ", ".join(link["cd"].name for link, *_ in members)
    bridge = builder.s.add_table(
        alias,
        builder.s.fq(view),
        columns,
        f"Joint many-to-many bridge from {listed} to the {builder.s.cube_dim(shared_id)[0].name} keys they are "
        f"linked to, through {inter.name}: one row per member tuple an intermediate row carries.",
        inter.fact_table_id,
        "bridge",
        columns,
    )
    # Only the shared key is required: a NULL member key leaves that row out of that member's join only.
    member_exprs = [item.split(" AS ")[0] for item in items[len(keys) :]]
    where = [f"f.{col} IS NOT NULL" for col in keys] + [
        "(" + " OR ".join(f"{expr} IS NOT NULL" for expr in member_exprs) + ")"
    ]
    builder.s.add_view(
        view,
        create_view(
            builder.s.fq(view), select_columns(items, " ".join([f"{src} f", *joins]), distinct=True, where=where)
        ),
    )
    builder.s.add_relationship(bridge, keys, shared_table, builder.s.tables[shared_table].primary_key)
    for link, target, _member, names in members:
        builder.s.add_relationship(bridge, names, target, builder.s.tables[target].primary_key)
        builder.s.bridge_targets.setdefault(bridge, []).append(
            (shared_table, target, link["measure_group_dimension"].cube_dimension_id)
        )
    return bridge
