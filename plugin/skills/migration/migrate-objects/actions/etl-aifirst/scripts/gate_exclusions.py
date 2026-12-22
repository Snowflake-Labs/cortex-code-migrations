"""The platform table's `gate_a_exclusions`, read and matched without the source document.

Gate A and the integrity gate apply the same rule. It lives here, apart from gate_a.py, so the
integrity gate (which never reads the document) does not import Gate A's document front-end.
"""

from __future__ import annotations


class ExclusionError(ValueError):
    """A `gate_a_exclusions` entry the table cannot support."""


def table_exclusions(table: dict) -> list[dict]:
    """The platform table's `gate_a_exclusions`: things that reach Gate A and are not data BY DESIGN.

    NOT a verdict and not a way to shrink the denominator quietly. Each entry names a `kind` the
    table's own kind_dispatch declares `supported: false` (checked here -- an exclusion for a kind
    the table claims to translate is refused, because then its absence would be a loss), states a
    `reason`, and matches narrowly: an IR node by its exact `_unsupported` kind (plus an optional id
    prefix), a residue group by one record class AND one field value. Matched obligations are still
    RAISED and counted; they are discharged as EXCLUDED_BY_TABLE with the rule id and reason printed
    in pack output, obligations.json and the ledger. Re-read from the table on every score.
    """
    out = []
    kd = table.get("kind_dispatch") or {}
    for x in table.get("gate_a_exclusions") or []:
        xid, kind, reason = x.get("id"), x.get("kind"), (x.get("reason") or "").strip()
        if not xid or not reason:
            raise ExclusionError(f"gate_a_exclusions entry {xid!r} has no id or no reason; an exclusion with no stated reason is a silent drop")
        decl = kd.get(kind)
        if not isinstance(decl, dict) or decl.get("supported") is not False:
            raise ExclusionError(f"gate_a_exclusions {xid} names kind {kind!r}, which kind_dispatch does not declare supported:false; refusing to exclude a kind the table claims to translate")
        if not (x.get("ir_node") or x.get("residue")):
            raise ExclusionError(f"gate_a_exclusions {xid} matches nothing (no ir_node, no residue)")
        out.append(dict(x, role=decl.get("role")))
    return out


def exclusion_for_node(excl: list[dict], n: dict) -> dict | None:
    """The exclusion that matches IR node *n*, or None."""
    el = n.get("element") or {}
    for x in excl:
        m = x.get("ir_node")
        if not m or el.get("_unsupported") != m.get("unsupported"):
            continue
        if m.get("id_prefix") and not str(n.get("id") or "").startswith(m["id_prefix"]):
            continue
        return x
    return None
