"""Named-field XML front-end: projects an Oracle Data Integrator 12c export.

An ODI Smart Export IS XML, and the existing XmlDocument parses it without
complaint. It also identifies nothing, because every value sits in the text of
a <Field> child that is keyed by an attribute, not by its tag:

    <Object class="com.sunopsis.dwg.dbobj.SnpMapComp">
        <Field name="IMapComp" type="com.sunopsis.sql.DbInt"><![CDATA[26484]]></Field>
        <Field name="IOwnerMapping" type="com.sunopsis.sql.DbInt"><![CDATA[2884]]></Field>
        <Field name="Name" type="java.lang.String"><![CDATA[SRC_TABLE]]></Field>
        <Field name="TypeName" type="java.lang.String"><![CDATA[DATASTORE]]></Field>
    </Object>

MEASURED on a production ODI 12c Smart Export (208 Objects): the only attribute an
Object carries is `class`. CHILD_TEXT_XML lifts by TAG, so every Field lands on
`Field` and the first one wins (2,945 repeated-leaf-sibling collisions);
LIFT_XML copies child ATTRIBUTES, so it lifts the field's name and never its
value. Neither shape is this one.

The export is also FLAT: every Object is a direct child of <SunopsisExport>.
Containment is stated by ID fields instead -- a component names its mapping in
IOwnerMapping, a connector point names its component in IOwnerMapComp -- so the
nesting the framework's ancestry queries rely on is not in the tree.

THREE projection rules.

PROJECTION RULE 1 -- NAMED FIELD LIFT.
    The text of every <Field name="X"> under a record becomes attribute X on that
    record. Fields are NOT removed, so a citation always points at a node the
    projected tree still contains. A record's `class` is also projected to its
    TAG (last dotted segment, so SnpMapComp), because XPath selects by tag and a
    predicate on a fully qualified Java class name in every table query would be
    noise. The `class` attribute itself is kept unchanged.

    The literal text `null` is how the ODI serialiser writes a Java null, and it
    is written both bare and inside CDATA. It is a VALUELESS KEY, recorded and
    never lifted -- the same rule as ktrdoc's empty leaf. UNVERIFIED: a string
    field whose real value is the four characters "null" is indistinguishable
    from it in the file, so it is reported rather than resolved.

PROJECTION RULE 2 -- DECLARED-OWNERSHIP REPARENTING.
    Each reparent rule names a child tag, the field on the child that holds its
    owner's ID, and the owner tag and key field. Every child whose owner resolves
    is moved under it, after which a SnpMapCp sits under its SnpMapComp and
    resolving a connector to its owning component is the framework's ordinary
    ancestor walk. Driven only by values stated in the document; rules are tried
    in table order and the first one that resolves claims the child. A child
    whose owner does not resolve stays where it was and is REPORTED -- never
    attached to a guessed parent.

Three DERIVED projections follow, all table-declared and all computed only
from values the document states. Each derived attribute cites the line of the
stated value it was copied from, never a line that does not hold it.

  DEREFERENCE. A datastore component states only IMapRef; the table name is
    the QualifiedName of the SnpMapRef that ID names, and a column's datatype
    is likewise one IDataMapRef hop away. A rule copies one attribute across
    one declared ID hop. An ID that names nothing is reported, not filled.

  EDGE MARKS. ODI states no direction on a component: a DATASTORE is a
    source or a target only by which of its connector points a SnpMapConn
    touches. A rule writes the names of the connections leaving and entering
    each component onto that component, which is exactly the shape the
    framework's PIN_DIRECTION role rule reads (DataStage's InputPins /
    OutputPins). MEASURED on that export: both DATASTOREs declare INPUT1 and
    OUTPUT1 connector points, so the points alone cannot decide the role; the
    connections do.

  CHILD ANY. Runs after reparenting, on the nested tree. A rule sets one
    attribute on a record when any item inside a declared child group states
    one of the declared names with one of the declared values. ODI states a
    knowledge-module option as one record per option that differs from the
    KM default, nested under the physical node's option group, so "does this
    target replace its table" is a question over several records (TRUNCATE or
    DELETE_ALL) that no single-record rule can answer. A record with more than
    one group whose answers disagree is REPORTED and left unset -- choosing one
    group would be a guess.

ARCHITECTURAL CHANGE A3 (location oracle) and A6 (attribute citation).
    Parsed with expat for line numbers. `loc_prefix` returns "odi:LINE " and
    `attr_ref(node, "TypeName")` returns "/Field[@name='TypeName']/text()#odi:LINE",
    which is the value's real address in the file.
"""

from __future__ import annotations

import codecs
import re
import xml.etree.ElementTree as ET
import xml.parsers.expat

import docmodel


class NamedChildTextXmlDocument:
    """Front-end satisfying the contract in docmodel.py."""

    kind = "NAMED_CHILD_TEXT_XML"

    def __init__(self, path: str, cfg: dict):
        self.path = path
        self.cfg = cfg
        self.record_tag = cfg.get("record_tag", "Object")
        self.field_tag = cfg.get("field_tag", "Field")
        self.field_key_attr = cfg.get("field_key_attr", "name")
        self.retag_from_attr = cfg.get("retag_from_attr")
        self.null_literals = set(cfg.get("null_literals", ["null"]))

        self._block_line: dict[int, int] = {}            # id(node) -> start line
        self._block_end: dict[int, int] = {}             # id(node) -> end-tag line
        self._line_of: dict[tuple[int, str], int] = {}   # (id(node), attr) -> line
        self._from_field: set[tuple[int, str]] = set()   # lifted, not real attrs
        self._derived: set[tuple[int, str]] = set()      # dereferenced / marked
        self.records = 0
        self.lifted = 0
        self.dropped_fields = 0
        self.valueless_keys: list[tuple[int, str, str]] = []  # line, tag, field
        self.collisions: list[tuple[int, str, str]] = []      # line, tag, field
        self.keyless_fields: list[int] = []
        self.reparented = 0
        self.orphans: list[tuple[int, str, str, str]] = []    # line, tag, attr, id
        self.duplicate_keys: list[tuple[int, str, str, str]] = []
        self.dereferenced = 0
        self.unresolved_derefs: list[tuple[int, str, str, str]] = []
        self.absent_derefs = 0          # optional rule, target states nothing
        self.ambiguous_derefs: list[tuple[int, str, str, str, int]] = []
        self.edge_marked = 0
        self.unresolved_marks: list[tuple[int, str, str, str]] = []
        self.owner_copied = 0
        self.ambiguous_owner_copy: list[tuple[int, str, str, list[str]]] = []   # line, tag, attr, values
        self.child_any_marked = 0
        self.child_collected = 0
        self.ambiguous_child_any: list[tuple[int, str, str, int, str]] = []   # line, tag, attr, groups, element key
        self.child_ordered = 0
        self.unordered: list[tuple[int, str, str]] = []
        self.derived_source_columns: list[tuple[int, str, list[str]]] = []   # line, component, columns

        self._encoding()
        self.root = self._parse()
        self._read_lines()
        self._lift()
        self._derive_source_columns()
        self._index_all()
        self._dereference()
        self._owner_copy()
        self._mark_edges()
        self._reparent()
        self._child_order()
        self._ancestor_paths()
        self._child_any()
        self._child_collect()

    # -- parsing -----------------------------------------------------------

    def _read_lines(self) -> None:
        """ARCHITECTURAL CHANGE A9: raw text for source_text to slice.

        Decoded with the SAME encoding expat parsed with (see _encoding), so a
        cited line and the parsed value agree byte for byte. Read line by line
        rather than as one bytes object plus one decoded copy: MEASURED, the
        largest production export measured is 1.09 GB."""
        enc = self.encoding
        try:
            codecs.lookup(enc)
        except LookupError:
            enc = "utf-8"
        with open(self.path, encoding=enc, errors="replace", newline="\n") as fh:
            self.lines = [ln.removesuffix("\n") for ln in fh]

    def _encoding(self) -> None:
        """The declared encoding, and the one expat is told to use.

        ODI declares encoding="UTF8", which is not a name expat knows. expat
        then hands the name to Python's unknown-encoding hook, which accepts
        it but can only build a SINGLE-BYTE map, so every multi-byte UTF-8
        character in the file becomes `not well-formed (invalid token)`.
        MEASURED: 5 of 18 production exports fail this way, at the first
        non-ASCII character (an en dash in a description, U+FFFD and U+00FF in
        mapping expressions). The 13 that passed are pure ASCII, which is why a
        single ASCII export could not show it.

        The table declares the aliases (`encoding_aliases`); the reader never
        guesses one. Every override is reported."""
        with open(self.path, "rb") as fh:
            head = fh.read(256)
        m = re.search(rb'encoding\s*=\s*["\']([^"\']+)["\']', head)
        self.declared_encoding = m.group(1).decode("ascii", "replace") if m else None
        aliases = self.cfg.get("encoding_aliases") or {}
        self.parse_encoding = aliases.get(self.declared_encoding)
        self.encoding = self.parse_encoding or self.declared_encoding or "utf-8"

    def _parse(self):
        # An explicit encoding overrides the document's declaration in expat.
        p = xml.parsers.expat.ParserCreate(self.parse_encoding)
        root = None
        stack: list = []
        text: dict[int, list[str]] = {}

        def start(tag, attrs):
            nonlocal root
            node = ET.Element(tag)
            for k, v in attrs.items():
                node.set(k, v)
                self._line_of[(id(node), k)] = p.CurrentLineNumber
            self._block_line[id(node)] = p.CurrentLineNumber
            if stack:
                stack[-1].append(node)
            else:
                root = node
            stack.append(node)
            text[id(node)] = []

        def chars(data):
            if stack:
                text[id(stack[-1])].append(data)

        def end(tag):
            node = stack.pop()
            node.text = "".join(text.pop(id(node), []))
            self._block_end[id(node)] = p.CurrentLineNumber

        p.StartElementHandler = start
        p.EndElementHandler = end
        p.CharacterDataHandler = chars
        with open(self.path, "rb") as fh:
            head = fh.read(64)
            if head.startswith(b"version https://git-lfs"):
                # MEASURED: 4 of 22 production project files are Git LFS pointers whose
                # content was never fetched. Named, so it is not read as a
                # malformed ODI export.
                raise ValueError(f"{self.path} is a Git LFS pointer, not an ODI "
                                 "export; fetch it with `git lfs pull`")
            fh.seek(0)
            try:
                p.ParseFile(fh)
            except xml.parsers.expat.ExpatError as e:
                raise ValueError(f"{self.path} is not well-formed XML: {e}") from e
        return root

    # -- projection --------------------------------------------------------

    def _lift(self) -> None:
        """PROJECTION RULE 1."""
        for rec in list(self.root.iter(self.record_tag)):
            self.records += 1
            if self.retag_from_attr and rec.get(self.retag_from_attr):
                rec.tag = rec.get(self.retag_from_attr).rsplit(".", 1)[-1]
            seen: set[str] = set()
            for f in rec:
                if f.tag != self.field_tag:
                    continue
                line = self._block_line[id(f)]
                key = f.get(self.field_key_attr)
                if not key:
                    self.keyless_fields.append(line)
                    continue
                # Field text is carried verbatim: a CDATA value is the exact
                # string the repository stored, and an expression's leading or
                # trailing whitespace is part of it.
                val = f.text or ""
                if val.strip() in self.null_literals or val == "":
                    self.valueless_keys.append((line, rec.tag, key))
                    continue
                if key in seen or rec.get(key) is not None:
                    # A second Field of the same name, or one named like a real
                    # attribute (`class`): the first value wins and the collision is
                    # reported, since silently keeping one of two would fabricate.
                    self.collisions.append((line, rec.tag, key))
                    continue
                seen.add(key)
                rec.set(key, val)
                self._line_of[(id(rec), key)] = line
                self._from_field.add((id(rec), key))
                self.lifted += 1
            if not self.cfg.get("keep_field_elements", True):
                # A lifted Field is a value cited by _line_of, so its node is dropped: keeping
                # Fields cost per-node structures ~16x (143,999 of 152,948 nodes in the largest
                # export). Unlifted Fields (null, keyless, colliding) are reported above.
                fields = [f for f in rec if f.tag == self.field_tag]
                rec[:] = [c for c in rec if c.tag != self.field_tag]
                for f in fields:
                    self._block_line.pop(id(f), None)
                    self._block_end.pop(id(f), None)
                    for k in f.attrib:
                        self._line_of.pop((id(f), k), None)
                    self.dropped_fields += 1

    def _derive_source_columns(self) -> None:
        """SOURCE COLUMNS FROM EXPRESSION TEXT (DERIVED). Runs on the flat document,
        before indexing. An ODI export names a datastore's columns only through the
        attributes some mapping expression references. When columns are auto-mapped
        by name, the source datastore declares NO attribute and no
        SnpMapExprRef exists, yet every target expression states its source column as
        text (SRC_B.ID). Without a declared column the source projects nothing
        and the filter after it has no model to read.

        For an expression that has no reference record, whose text is exactly
        <COMPONENT>.<COLUMN> and whose COMPONENT is a datastore component declaring no
        attribute at all, the column is declared on that component's output connector
        point and the expression gets a reference to it, which is what an export that
        states them carries. Nothing is read beyond the text the document states: no
        expression is written, no type is copied. Every component so filled is recorded
        in derived_source_columns, so the derivation is reported, never silent."""
        for rule in self.cfg.get("expression_text_sources", []):
            comps = [n for n in self.root.iter(rule["comp_tag"])
                     if n.get(rule["comp_type_attr"]) == rule["comp_type"]
                     and n.get(rule["comp_name_attr"]) and n.get(rule["comp_key_attr"])]
            cps = [n for n in self.root.iter(rule["cp_tag"])]
            attr_cps = {a.get(rule["attr_owner_attr"]) for a in self.root.iter(rule["attr_tag"])}
            has_ref = {r.get(rule["ref_owner_attr"]) for r in self.root.iter(rule["ref_tag"])}
            pat = re.compile(rule["text_pattern"])
            # Ownership runs through every component (an EXPRESSION or FILTER can own the expression);
            # only a DATASTORE is a source candidate.
            mapping_of = self._expression_mappings(rule, list(self.root.iter(rule["comp_tag"])), cps)
            # A component name is local to its mapping: key by (mapping, name), and a name two
            # components share inside one mapping names neither.
            out_cp: dict[tuple[str, str], ET.Element | None] = {}
            for c in comps:
                scope = (c.get(rule["comp_mapping_attr"]) or "", c.get(rule["comp_name_attr"]))
                if scope in out_cp:
                    out_cp[scope] = None
                    continue
                mine = [cp for cp in cps if cp.get(rule["cp_owner_attr"]) == c.get(rule["comp_key_attr"])]
                outs = [cp for cp in mine if cp.get(rule["cp_direction_attr"]) == rule["cp_direction"]]
                declares = any(cp.get(rule["cp_key_attr"]) in attr_cps for cp in mine)
                out_cp[scope] = outs[0] if len(outs) == 1 and not declares else None
            made: dict[tuple[str, str, str], str] = {}
            order: dict[tuple[str, str], list[str]] = {}
            lines: dict[tuple[str, str], int] = {}
            top = self.root
            for e in list(self.root.iter(rule["expr_tag"])):
                key = e.get(rule["expr_key_attr"])
                if not key or key in has_ref or not e.get(rule["expr_owner_attr"]):
                    continue
                m = pat.match(e.get(rule["text_attr"]) or "")
                mapping = mapping_of.get(e.get(rule["expr_owner_attr"]))
                cp = out_cp.get((mapping, m.group(1))) if m and mapping else None
                if cp is None:
                    continue
                comp, col = m.group(1), m.group(2)
                line = self._block_line.get(id(e), 0)
                if (mapping, comp, col) not in made:
                    aid = f"derived:{cp.get(rule['cp_key_attr'])}:{col}"
                    made[(mapping, comp, col)] = aid
                    order.setdefault((mapping, comp), []).append(col)
                    lines.setdefault((mapping, comp), line)
                    a = ET.SubElement(top, rule["attr_tag"])
                    a.set(rule["attr_key_attr"], aid)
                    a.set(rule["attr_owner_attr"], cp.get(rule["cp_key_attr"]))
                    a.set(rule["attr_name_attr"], col)
                    a.set(rule["attr_sort_attr"], str(len(order[(mapping, comp)])))
                    self._block_line[id(a)] = line
                    self._block_end[id(a)] = self._block_end.get(id(e), line)
                r = ET.SubElement(top, rule["ref_tag"])
                r.set(rule["ref_key_attr"], f"derived:{key}")
                r.set(rule["ref_owner_attr"], key)
                r.set(rule["ref_attr_attr"], made[(mapping, comp, col)])
                r.set(rule["ref_text_attr"], f"{comp}.{col}")
                self._block_line[id(r)] = line
                self._block_end[id(r)] = self._block_end.get(id(e), line)
            for scope, cols in order.items():
                self.derived_source_columns.append((lines[scope], scope[1], cols))

    def _expression_mappings(self, rule: dict, comps: list[ET.Element], cps: list[ET.Element]) -> dict[str, str]:
        """{expression owner attribute: its mapping}, through attribute -> connector point -> component.

        An attribute whose chain names no single record maps to nothing, so its expression derives nothing.
        """
        def unique(records: list[ET.Element], key: str, value: str) -> dict[str, str]:
            seen: dict[str, str | None] = {}
            for n in records:
                k = n.get(key)
                if k:
                    seen[k] = None if k in seen else n.get(value)
            return {k: v for k, v in seen.items() if v}
        comp_mapping = unique(comps, rule["comp_key_attr"], rule["comp_mapping_attr"])
        cp_comp = unique(cps, rule["cp_key_attr"], rule["cp_owner_attr"])
        attr_cp = unique(list(self.root.iter(rule["attr_tag"])), rule["attr_key_attr"], rule["attr_owner_attr"])
        return {a: comp_mapping[cp_comp[cp]] for a, cp in attr_cp.items() if cp in cp_comp and cp_comp[cp] in comp_mapping}

    def _index_all(self) -> None:
        """One ID index per (tag, key attr) any rule names, built from the FLAT
        document before anything moves. Every record carrying a value is kept,
        so a value stated by more than one record is visible to the caller:
        an owner or an endpoint that is ambiguous is REPORTED and resolves to
        nothing, and a dereference that names several records fills nothing.
        Choosing one of them would be a guess.

        A dereference target is legitimately many-to-one in ODI: MEASURED on a
        production export, a SET component states one SnpMapExpr per input
        branch for each output attribute (A.X on INGRP2, B.X on INGRP1). That is
        not a duplicate key, so it is not reported as one."""
        owner_keys = set()
        for r in self.cfg.get("reparent", []):
            owner_keys.add((r["parent_tag"], r["parent_key_attr"]))
        for r in self.cfg.get("edge_marks", []):
            owner_keys.add((r["endpoint_tag"], r["endpoint_key_attr"]))
            owner_keys.add((r["owner_tag"], r["owner_key_attr"]))
        self._all: dict[tuple[str, str], dict[str, list[ET.Element]]] = {}
        keys = set()
        for r in self.cfg.get("reparent", []):
            keys.add((r["parent_tag"], r["parent_key_attr"]))
        for r in self.cfg.get("dereference", []):
            keys.add((r["target_tag"], r["target_key_attr"]))
        for r in self.cfg.get("edge_marks", []):
            keys.add((r["endpoint_tag"], r["endpoint_key_attr"]))
            keys.add((r["owner_tag"], r["owner_key_attr"]))
        self._index: dict[tuple[str, str], dict[str, ET.Element]] = {}
        for tag, attr in keys:
            many: dict[str, list[ET.Element]] = {}
            for n in self.root:
                v = n.get(attr)
                if n.tag == tag and v is not None:
                    many.setdefault(v, []).append(n)
            self._all[(tag, attr)] = many
            unique: dict[str, ET.Element] = {}
            for v, ns in many.items():
                if len(ns) == 1:
                    unique[v] = ns[0]
                elif (tag, attr) in owner_keys:
                    for n in ns[1:]:
                        self.duplicate_keys.append(
                            (self._block_line[id(n)], tag, attr, v))
            self._index[(tag, attr)] = unique

    def _set_derived(self, node, attr: str, val: str, line: int) -> bool:
        if node.get(attr) is not None:
            self.collisions.append((line, node.tag, attr))
            return False
        node.set(attr, val)
        self._line_of[(id(node), attr)] = line
        self._derived.add((id(node), attr))
        return True

    def _dereference(self) -> None:
        """DEREFERENCE: copy_attr of the record via_attr names, onto onto_attr."""
        for rule in self.cfg.get("dereference", []):
            many = self._all[(rule["target_tag"], rule["target_key_attr"])]
            for n in self.root.iter(rule["on_tag"]):
                ref = n.get(rule["via_attr"])
                if ref is None:
                    continue
                ts = many.get(ref, [])
                if len(ts) > 1:
                    self.ambiguous_derefs.append(
                        (self._block_line[id(n)], n.tag, rule["via_attr"], ref,
                         len(ts)))
                    continue
                t = ts[0] if ts else None
                val = t.get(rule["copy_attr"]) if t is not None else None
                if val is None:
                    if rule.get("optional"):
                        # The rule says the target may state nothing (an
                        # attribute with no mapping expression). Counted, not
                        # reported as a broken reference.
                        self.absent_derefs += 1
                        continue
                    self.unresolved_derefs.append(
                        (self._block_line[id(n)], n.tag, rule["via_attr"], ref))
                    continue
                line = self._line_of.get((id(t), rule["copy_attr"]), 0)
                if self._set_derived(n, rule["onto_attr"], val, line):
                    self.dereferenced += 1

    def _owner_copy(self) -> None:
        """OWNER COPY: copy_attr of the records of from_tag whose owner_attr names an owner_tag
        record, onto that record as onto_attr. The reverse of a dereference, for an owner that
        does not name the records that describe it (a component does not name its physical
        nodes). A record that states no copy_attr is passed over, and skip_when {attr, values}
        leaves out the records whose attr is one of values. Owners whose records state more than
        one distinct value are left unset and listed in ambiguous_owner_copy."""
        for rule in self.cfg.get("owner_copy", []):
            skip = rule.get("skip_when")
            values: dict[str, list[str]] = {}
            for n in self.root.iter(rule["from_tag"]):
                owner = n.get(rule["owner_attr"])
                val = n.get(rule["copy_attr"])
                if owner is None or val is None:
                    continue
                if skip and n.get(skip["attr"]) in skip["values"]:
                    continue
                seen = values.setdefault(owner, [])
                if val not in seen:
                    seen.append(val)
            for o in self.root.iter(rule["owner_tag"]):
                seen = values.get(o.get(rule["owner_key_attr"]) or "")
                if not seen:
                    continue
                if len(seen) > 1:
                    self.ambiguous_owner_copy.append(
                        (self._block_line[id(o)], o.tag, rule["onto_attr"], seen))
                    continue
                if self._set_derived(o, rule["onto_attr"], seen[0], self._block_line[id(o)]):
                    self.owner_copied += 1

    def _mark_edges(self) -> None:
        """EDGE MARKS: for every edge record, append its label to the
        out-list of the component owning its start point and the in-list of
        the component owning its end point. The list separator is declared, so
        the role rule's "non-empty list" test is all the framework reads."""
        for rule in self.cfg.get("edge_marks", []):
            eps = self._index[(rule["endpoint_tag"], rule["endpoint_key_attr"])]
            owners = self._index[(rule["owner_tag"], rule["owner_key_attr"])]
            sep = rule.get("separator", " ")
            marks: dict[tuple[int, str], list[str]] = {}
            nodes: dict[int, ET.Element] = {}
            for e in self.root.iter(rule["edge_tag"]):
                label = e.get(rule.get("label_attr", "")) or e.get(
                    rule["from_attr"], "")
                for end_attr, onto in ((rule["from_attr"], rule["out_attr"]),
                                       (rule["to_attr"], rule["in_attr"])):
                    ref = e.get(end_attr)
                    ep = eps.get(ref) if ref is not None else None
                    own = (owners.get(ep.get(rule["endpoint_owner_attr"]))
                           if ep is not None else None)
                    if own is None:
                        self.unresolved_marks.append(
                            (self._block_line[id(e)], e.tag, end_attr, ref))
                        continue
                    marks.setdefault((id(own), onto), []).append(label)
                    nodes[id(own)] = own
            for (nid, onto), labels in marks.items():
                line = self._block_line.get(id(nodes[nid]), 0)
                if self._set_derived(nodes[nid], onto, sep.join(labels), line):
                    self.edge_marked += 1

    def _reparent(self) -> None:
        """PROJECTION RULE 2. Uses the flat-document indexes, so the result
        does not depend on rule order beyond "first rule that resolves claims
        the child"."""
        rules = self.cfg.get("reparent", [])
        if not rules:
            return
        top = list(self.root)
        index = self._index

        moves: list[tuple[ET.Element, ET.Element]] = []
        for child in top:
            applicable = [r for r in rules if r["child_tag"] == child.tag]
            if not applicable:
                continue
            owner, stated = None, []
            for rule in applicable:
                ref = child.get(rule["via_attr"])
                if ref is None:
                    continue
                stated.append((rule["via_attr"], ref))
                cand = index[(rule["parent_tag"], rule["parent_key_attr"])].get(ref)
                if cand is not None and cand is not child:
                    owner = cand
                    break
            if owner is not None:
                moves.append((owner, child))
            else:
                for attr, ref in stated:
                    self.orphans.append(
                        (self._block_line[id(child)], child.tag, attr, ref))
        for owner, child in moves:
            self.root.remove(child)
            owner.append(child)
            self.reparented += 1

    def _child_any(self) -> None:
        """CHILD ANY (DERIVED): onto_attr = value on a record of on_tag when an
        item of a group_xpath child group states name_attr in names and
        value_attr in values. Values compare case-insensitively. An optional
        skip_group_when {attr, values} leaves out the groups whose attr is one of
        values; a group without the attr is kept."""
        for rule in self.cfg.get("child_any", []):
            names = set(rule["names"])
            values = {v.lower() for v in rule["values"]}
            owners = {id(c): p for p in self.root.iter() for c in p}
            for n in self.root.iter(rule["on_tag"]):
                groups = n.findall(rule["group_xpath"])
                skip = rule.get("skip_group_when")
                if skip:
                    groups = [g for g in groups if g.get(skip["attr"]) not in skip["values"]]
                if not groups:
                    continue
                hits = []
                for g in groups:
                    hits.append(next(
                        (it for it in g.findall(rule["item_xpath"])
                         if it.get(rule["name_attr"]) in names
                         and (it.get(rule["value_attr"]) or "").lower() in values),
                        None))
                found = [h for h in hits if h is not None]
                if not found:
                    continue
                if len(found) != len(hits):
                    self.ambiguous_child_any.append(
                        (self._block_line[id(n)], n.tag, rule["onto_attr"], len(groups),
                         self._child_any_key(n, owners)))
                    continue
                line = self._line_of.get((id(found[0]), rule["value_attr"]), 0)
                if self._set_derived(n, rule["onto_attr"], rule["value"], line):
                    self.child_any_marked += 1

    def _child_collect(self) -> None:
        """CHILD COLLECT (DERIVED): onto_attr = the collect_attr values, joined by
        separator in document order, of the item_xpath records under a record of
        on_tag that hold a flag_xpath child stating name_attr in names and
        value_attr in values (case-insensitively). Nothing is set when no item
        is flagged."""
        for rule in self.cfg.get("child_collect", []):
            names = set(rule["names"])
            values = {v.lower() for v in rule["values"]}
            sep = rule.get("separator", ",")
            for n in self.root.iter(rule["on_tag"]):
                hits = []
                for it in n.findall(rule["item_xpath"]):
                    flag = next(
                        (f for f in it.findall(rule["flag_xpath"])
                         if f.get(rule["name_attr"]) in names
                         and (f.get(rule["value_attr"]) or "").lower() in values),
                        None)
                    if flag is not None and it.get(rule["collect_attr"]):
                        hits.append((it, flag))
                if not hits:
                    continue
                line = self._line_of.get((id(hits[0][1]), rule["value_attr"]), 0)
                if self._set_derived(n, rule["onto_attr"],
                                     sep.join(it.get(rule["collect_attr"]) for it, _ in hits), line):
                    self.child_collected += 1

    @staticmethod
    def _child_any_key(n, owners) -> str:
        """The record's name, led by its owner's odi_path when it has one (the IR node key)."""
        up = owners.get(id(n))
        path = up.get("odi_path") if up is not None else None
        name = n.get("Name") or ""
        return f"{path}\\{name}" if path else name

    def _child_order(self) -> None:
        """CHILD ORDER (DERIVED). Runs after reparenting: the children of one tag
        under a record are put in the order a stated integer gives them. ODI
        keeps a target's column order in SnpMapAttr SortPos, not in file order.
        A record whose values are missing, not integers or repeated keeps file
        order and is REPORTED -- any order chosen for it would be a guess."""
        for rule in self.cfg.get("child_order", []):
            attr = rule["sort_attr"]
            for parent in list(self.root.iter(rule["parent_tag"])):
                slots = [i for i, c in enumerate(parent) if c.tag == rule["child_tag"]]
                kids = [parent[i] for i in slots]
                if len(kids) < 2:
                    continue
                vals = [k.get(attr) or "" for k in kids]
                if not all(v.isdigit() for v in vals) or len({int(v) for v in vals}) < len(vals):
                    self.unordered.append((self._block_line[id(parent)], parent.tag, attr))
                    continue
                for i, k in zip(slots, sorted(kids, key=lambda k: int(k.get(attr)))):
                    parent[i] = k
                self.child_ordered += 1

    def _ancestor_paths(self) -> None:
        """ANCESTOR PATH (DERIVED). After reparenting, a record's path is the
        declared names of its ancestors of the listed tags, outermost first.
        ODI mapping names are unique only within a FOLDER, and folders nest
        (ParIFolder). MEASURED: a production export holds the same mapping name
        in both 'Load' and its copy 'Copy of Load', and another export lost
        1,633 elements to key collisions scoped by the bare name.

        A record any of whose path steps has no name gets NO path and is
        reported, rather than a shorter path that might collide."""
        self.unnamed_paths: list[tuple[int, str]] = []
        for rule in self.cfg.get("ancestor_paths", []):
            names = rule["name_attrs"]
            sep = rule.get("separator", "/")
            parent = {c: p for p in self.root.iter() for c in p}
            for n in self.root.iter(rule["on_tag"]):
                parts, cur, ok = [], n, True
                while cur is not None:
                    if cur.tag in names:
                        v = cur.get(names[cur.tag])
                        if v is None:
                            ok = False
                            break
                        parts.append(v)
                    cur = parent.get(cur)
                if not ok:
                    self.unnamed_paths.append((self._block_line[id(n)], n.tag))
                    continue
                line = self._line_of.get((id(n), names.get(n.tag, "")),
                                         self._block_line[id(n)])
                # A declared prefix keeps paths of different object types apart (a production
                # export has a mapping and a procedure both named TARGET/REFRESH_FACT); it
                # asserts the type the record's class already states.
                path = rule.get("prefix", "") + sep.join(reversed(parts))
                self._set_derived(n, rule["onto_attr"], path, line)

    # -- location oracle ---------------------------------------------------

    def loc_prefix(self, node: ET.Element) -> str:
        """Return `odi:<line> ` for a node whose source block line is known, else an empty string."""
        ln = self._block_line.get(id(node))
        return f"odi:{ln} " if ln else ""

    def attr_ref(self, node: ET.Element, attr: str) -> str:
        """ARCHITECTURAL CHANGE A6. A lifted value's real address is the text of
        a keyed <Field>; a real attribute (`class`) keeps the XML form."""
        ln = self._line_of.get((id(node), attr))
        if (id(node), attr) in self._from_field:
            return (f"/{self.field_tag}[@{self.field_key_attr}='{attr}']/text()"
                    + (f"#odi:{ln}" if ln else ""))
        if (id(node), attr) in self._derived:
            # Not an address in this record: the value was copied from the
            # line cited, by a table rule. Marked so a reviewer reads it as such.
            return f"/@{attr}[derived]" + (f"#odi:{ln}" if ln else "")
        return "/@" + attr

    def source_text(self, node: ET.Element) -> str:
        """ARCHITECTURAL CHANGE A9. RAW BYTES of every Object this node's
        subtree covers, in file order. `ET.tostring` would serialise the lifted
        attributes, which the file does not contain; and because reparenting
        gathers records from across the file, the gaps are marked."""
        ranges = [(self._block_line.get(id(n), 0), self._block_end.get(id(n), 0))
                  for n in node.iter()]
        return docmodel.raw_block_text(self.lines, ranges)

    def report(self) -> list[str]:
        """Return the front-end's summary lines: encoding, projection counts and what was lifted."""
        out = [
            f"front-end      : {self.kind}  encoding={self.encoding} "
            f"(declared {self.declared_encoding!r}"
            + (f", parsed as {self.parse_encoding!r} by table alias"
               if self.parse_encoding else "")
            + "; XML parsed by expat for line numbers)",
            (f"projection     : {self.lifted} named fields lifted across "
             f"{self.records} records; {self.reparented} records reparented by "
             f"declared ownership; {self.dereferenced} values dereferenced, "
             f"{self.edge_marked} edge-mark lists derived, {self.child_any_marked} "
             f"child-any flags derived, {self.child_collected} child lists collected, {self.child_ordered} child lists ordered; "
             f"{self.dropped_fields} "
             f"lifted Field elements dropped from the tree (values kept, cited by line)"),
            (f"unaccounted    : {len(self.valueless_keys)} fields stated as null "
             f"or empty (ODI writes Java null as the text 'null'), "
             f"{len(self.collisions)} field collisions, "
             f"{len(self.keyless_fields)} fields with no name, "
             f"{len(self.orphans)} ownership references that did not resolve, "
             f"{len(self.duplicate_keys)} duplicate owner keys, "
             f"{len(self.unresolved_derefs)} dereferences and "
             f"{len(self.unresolved_marks)} edge endpoints that did not resolve, "
             f"{len(self.ambiguous_derefs)} dereferences left unfilled because "
             f"they name more than one record ({self.absent_derefs} optional "
             f"dereferences found no value), {len(self.ambiguous_child_any)} "
             f"child-any flags left unset because their groups disagree, "
             f"{len(self.unordered)} child lists left in file order because their "
             f"sort values are missing or repeated"),
        ]
        for ln, comp, cols in self.derived_source_columns:
            out.append(f"                 line {ln}: {len(cols)} columns of datastore {comp} "
                       f"derived by name from expression text")
        for ln, tag, attr, k, _ in self.ambiguous_child_any[:5]:
            out.append(f"                 line {ln}: {tag} {attr} has {k} groups that disagree")
        for ln, tag, attr, ref, k in self.ambiguous_derefs[:5]:
            out.append(f"                 line {ln}: {tag} {attr}={ref} names {k} records")
        if getattr(self, "unnamed_paths", None):
            out.append(f"                 {len(self.unnamed_paths)} records with an "
                       f"unnamed ancestor got no path")
        for ln, tag, key in self.collisions[:5]:
            out.append(f"                 line {ln}: second Field {key!r} on {tag}")
        for ln, tag, attr, ref in self.orphans[:5]:
            out.append(f"                 line {ln}: {tag} {attr}={ref} has no owner")
        return out
