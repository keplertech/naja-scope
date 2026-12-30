# SPDX-License-Identifier: Apache-2.0
"""Raw SNL access layer.

naja-scope is built directly on the raw `naja` bindings — the Python interface
to the SNL C++ API — not on the najaeda high-level `netlist` wrappers. The
high-level layer is a human-ergonomics simplification; the raw layer is more
complete (parameters, design/library enumeration, occurrence/path control) and
is the natural substrate for the slang-AST coupling behind the intent layer.

This module centralises every raw-SNL primitive the tools need:

* universe / top / design enumeration,
* source locations (getSourceDeclaration / getSourceOrigins / getSourceLoc),
* `InstNode` — a hierarchical instance occurrence carrying both a name-path
  (for display) and an `SNLPath` (for occurrence/equipotential construction),
* term/net bit handling,
* equipotential construction and leaf/top classification.

High-level najaeda is used only at the load boundary (session.py) and inside
the query_python escape hatch.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Iterator, List, Optional, Tuple

from najaeda import naja

# Direction enum values (verified: Input == 0, Output == 1, Inout == 2).
DIR_INPUT = naja.SNLTerm.Direction.Input
DIR_OUTPUT = naja.SNLTerm.Direction.Output

# Literal assignments are represented by naja as assign primitives whose
# input is connected to a typed anonymous net.  AssignX/AssignZ complete the
# four-state set in najaeda 0.7.17; supply nets carry the same driven values.
_NET_CONSTANT_VALUES = {
    naja.SNLNet.Type.Assign0: "0",
    naja.SNLNet.Type.Assign1: "1",
    naja.SNLNet.Type.AssignX: "X",
    naja.SNLNet.Type.AssignZ: "Z",
    naja.SNLNet.Type.Supply0: "0",
    naja.SNLNet.Type.Supply1: "1",
}

_BUS_TYPES = {"SNLBusTerm", "SNLBusNet"}


# -- universe / designs ------------------------------------------------------

def universe():
    return naja.NLUniverse.get()


def has_top() -> bool:
    u = universe()
    return u is not None and u.getTopDesign() is not None


def top_design():
    u = universe()
    return u.getTopDesign() if u is not None else None


def top_db():
    u = universe()
    return u.getTopDB() if u is not None else None


def iter_designs(include_primitives: bool = False) -> Iterator:
    """Every SNLDesign in the top DB (non-primitive libraries by default)."""
    db = top_db()
    if db is None:
        return
    for lib in db.getLibraries():
        if not include_primitives and lib.isPrimitives():
            continue
        for design in lib.getSNLDesigns():
            yield design


def design_names(include_primitives: bool = False) -> List[str]:
    return [d.getName() for d in iter_designs(include_primitives)]


def find_design(name: str):
    for design in iter_designs(include_primitives=True):
        if design.getName() == name:
            return design
    return None


def close_names(name: str, names, n: int = 8) -> List[str]:
    return difflib.get_close_matches(name, sorted(names), n=n, cutoff=0.5)


def suggest_designs(name: str, n: int = 8) -> List[str]:
    return difflib.get_close_matches(name, design_names(), n=n, cutoff=0.5)


# -- source locations --------------------------------------------------------

Loc = Tuple[str, int, int, int, int]


def _norm(raw) -> Optional[Loc]:
    """Raw (file, line, column, end_line, end_column) -> normalised Loc.

    We reorder so the line span leads, matching SrcRange."""
    if not raw or not raw[0]:
        return None
    file, line, column, end_line, end_column = raw
    return (file, line, end_line, column, end_column)


def _source_refs(obj) -> Tuple[Optional[Loc], List[Loc]]:
    """(declaration, origins) from najaeda>=0.7.29's language-neutral source
    references. Each raw reference is ((file, line, col, end_line, end_col),
    provider, language, representation)."""
    if obj is None or not hasattr(obj, "getSourceDeclaration"):
        return None, []
    try:
        decl = obj.getSourceDeclaration()
        origins = obj.getSourceOrigins()
    except Exception:
        return None, []
    decl_loc = _norm(decl[0]) if decl else None
    origin_locs = [loc for loc in (_norm(o[0]) for o in origins or []) if loc]
    return decl_loc, origin_locs


def _legacy_loc(obj) -> Optional[Loc]:
    if obj is None or not hasattr(obj, "hasSourceLoc"):
        return None
    try:
        if not obj.hasSourceLoc():
            return None
        return _norm(obj.getSourceLoc())
    except Exception:
        return None


def source_loc(obj) -> Optional[Loc]:
    """Normalised (file, line, end_line, column, end_column), or None.

    Prefers the source declaration (SystemVerilog, VHDL and gate-level
    Verilog netlists), then the legacy getSourceLoc, then the first
    source origin (SV cells inferred from a process carry only an origin).
    """
    decl, origins = _source_refs(obj)
    return decl or _legacy_loc(obj) or (origins[0] if origins else None)


def source_origins(obj) -> List[Loc]:
    """Upstream source origins beyond source_loc(obj) — e.g. the RTL lines a
    Yosys `(* src = ... *)` attribute points back to from a synthesized
    netlist (load_verilog with yosys_source_attributes=True)."""
    _decl, origins = _source_refs(obj)
    primary = source_loc(obj)
    out: List[Loc] = []
    for loc in origins:
        if loc != primary and loc not in out:
            out.append(loc)
    return out


def source_locs(obj) -> List[Loc]:
    """Every source range of an object: declaration and origins, else legacy."""
    decl, origins = _source_refs(obj)
    locs = ([decl] if decl else []) + origins
    if not locs:
        legacy = _legacy_loc(obj)
        locs = [legacy] if legacy else []
    return locs


def source_statement(obj) -> Optional[Tuple[str, Loc]]:
    """(kind, range) of the whole statement an object was lowered from.

    Najaeda records it for continuous (SystemVerilog) and concurrent (VHDL)
    assignments. Origins point at the sub-expression of a single cell;
    procedural logic has no statement."""
    statement = obj.getSourceStatement() if obj is not None else None
    if not statement:
        return None
    kind, reference = statement
    loc = _norm(reference[0])
    return (kind, loc) if loc else None


def direction_str(direction) -> str:
    if direction == DIR_INPUT:
        return "input"
    if direction == DIR_OUTPUT:
        return "output"
    return str(direction).split(".")[-1].lower()


# SNLTermRole values are plain ints (pybind11 class attrs, not a real Python
# enum), so there's no built-in name lookup -- build one from the class dir().
_ROLE_NAMES = {
    getattr(naja.SNLTermRole, name): name
    for name in dir(naja.SNLTermRole)
    if not name.startswith("_")
}


def role_str(role) -> Optional[str]:
    """Primitive pin role name, or None for unset/"Other"/unrecognized."""
    name = _ROLE_NAMES.get(role)
    if name is None or name == "Other":
        return None
    return name


# -- identity & display labels -----------------------------------------------
#
# SV lowering leaves primitive instances (FFs, gates) anonymous. Rather than an
# O(netlist) eager naming pass, an anonymous instance is addressed by its stable
# per-design id (`#<id>` == getID(), resolved via getInstanceByID, snapshot-
# stable) and a human-readable label is derived lazily, only for the few objects
# a response surfaces. Named instances keep their SV name as the path segment.
#
# A hierarchical object reference is, canonically, the top design's NLID
# DesignReference + a vector of instanceIDs (this `#<id>` chain).

def object_segment(obj, kind: str) -> str:
    """Literal name or collision-safe id segment for a term/net (or its bit)."""
    if type(obj).__name__ in ("SNLBusTermBit", "SNLBusNetBit"):
        obj = obj.getBus()
    if obj.getName():
        return obj.getName()
    segment = f"#{obj.getID()}"
    getter = obj.getDesign().getTerm if kind == "term" else obj.getDesign().getNet
    while getter(segment) is not None:
        segment = "#" + segment
    return segment


def object_by_segment(design, segment: str, kind: str):
    """Resolve literal names first, then ids; never interpret display labels."""
    getter = design.getTerm if kind == "term" else design.getNet
    named = getter(segment)
    if named is not None:
        return named
    if re.fullmatch(r"#+[0-9]+", segment):
        value = int(segment.lstrip("#"))
        if value >= 2**32:
            return None
        getter_id = design.getTermByID if kind == "term" else design.getNetByID
        try:
            obj = getter_id(value)
        except RuntimeError:  # the raw binding rejects ids from 2**31 up
            return None
        if obj is not None and (segment == f"#{value}" or object_segment(obj, kind) == segment):
            return obj
    return None


def object_label(obj, kind: str) -> str:
    """Display-only term/net label, including a bus bit when selected."""
    suffix = ""
    if type(obj).__name__ in ("SNLBusTermBit", "SNLBusNetBit"):
        suffix = f"[{obj.getBit()}]"
        obj = obj.getBus()
    noun = "pin" if kind == "term" else "net"
    return (obj.getName() or f"<{noun} #{obj.getID()}>") + suffix


def inst_segment(inst) -> str:
    """The addressable path segment for an instance: its SV name, or `#<id>`
    for an anonymous (lowered) instance. Stable across snapshot reload."""
    name = inst.getName()
    if name:
        return name
    segment = f"#{inst.getID()}"
    # Keep anonymous addresses distinct from literal names such as "#0".
    while inst.getDesign().getInstance(segment) is not None:
        segment = "#" + segment
    return segment


def friendly_label(inst) -> str:
    """Display-only instance name or anonymous id label."""
    return inst.getName() or f"<#{inst.getID()}>"


def output_net_labels(inst, limit=8):
    """Bounded display labels of actual output nets, separate from identity."""
    labels = []
    for it in inst.getInstTerms():
        if it.getDirection() != DIR_OUTPUT or it.getNet() is None:
            continue
        label = object_label(it.getNet(), "net")
        if label not in labels:
            labels.append(label)
            if len(labels) >= limit:
                break
    return labels


def instance_by_segment(design, segment: str):
    """Inverse of inst_segment: resolve a path segment to a child instance —
    `#<id>` via getInstanceByID, otherwise by SV name."""
    named = design.getInstance(segment)
    if named is not None:
        return named
    if segment.startswith("#"):
        try:
            inst = design.getInstanceByID(int(segment.lstrip("#")))
            return inst if inst is not None and not inst.getName() and inst_segment(inst) == segment else None
        except (ValueError, RuntimeError):
            return None
    return None


# -- hierarchical instance occurrences ---------------------------------------

def source_model_name(design) -> str:
    """Use the HDL frontend's source identity, also stored in snapshots."""
    for attr in design.getAttributes():
        if attr.getName() == "naja.source_module" and attr.getValue():
            return attr.getValue()
    return design.getName()


@dataclass
class InstNode:
    """A hierarchical instance occurrence.

    `names` is the tuple of exact names including the top name (("uart_top", "u_tx"));
    `design` is the model (the contents of this instance); `snl_instance` is the
    SNLInstance (None for the top); `snlpath` is the matching SNLPath used to
    build occurrences/equipotentials.
    """
    names: Tuple[str, ...]
    design: object
    snl_instance: object        # None for the top
    snlpath: object             # naja.SNLPath (empty for the top)

    @property
    def is_top(self) -> bool:
        return self.snl_instance is None

    @property
    def name(self) -> str:
        return self.names[-1]

    @property
    def path(self) -> List[str]:
        return list(self.names)

    @property
    def model_name(self) -> str:
        return self.design.getName()

    def is_leaf(self) -> bool:
        return self.design.isLeaf()

    def is_primitive(self) -> bool:
        return self.design.isPrimitive()

    def is_sequential(self) -> bool:
        return self.design.isSequential()

    def is_assign(self) -> bool:
        return self.design.isAssign()

    def child_count(self) -> int:
        return sum(1 for _ in self.design.getInstances())

    def source_loc(self):
        return source_loc(self.snl_instance if not self.is_top else self.design)

    def source_origins(self):
        return source_origins(self.snl_instance if not self.is_top else self.design)


def top_node() -> InstNode:
    d = top_design()
    return InstNode((d.getName(),), d, None, naja.SNLPath())


def child_node(node: InstNode, segment: str) -> Optional[InstNode]:
    inst = instance_by_segment(node.design, segment)
    if inst is None:
        return None
    return InstNode(node.names + (inst_segment(inst),), inst.getModel(), inst,
                    naja.SNLPath(node.snlpath, inst))


def instance_node(node: InstNode, inst) -> InstNode:
    """The InstNode of a direct child, given its raw instance."""
    return InstNode(node.names + (inst_segment(inst),), inst.getModel(), inst,
                    naja.SNLPath(node.snlpath, inst))


def child_nodes(node: InstNode) -> Iterator[InstNode]:
    for inst in node.design.getInstances():
        yield InstNode(node.names + (inst_segment(inst),), inst.getModel(), inst,
                       naja.SNLPath(node.snlpath, inst))


def non_assign_instances(design) -> Iterator:
    """A design's direct instances minus the `assign` glue (naja
    `getNonAssignInstances()`). Leaf primitives are still included —
    leaf/non-leaf is a separate axis (use `InstNode.is_leaf`)."""
    return design.getNonAssignInstances()


def assign_instances(design) -> Iterator:
    """A design's `assign` glue instances — the complement of
    non_assign_instances() (naja `getAssignInstances()`)."""
    return design.getAssignInstances()


def non_assign_child_nodes(node: InstNode) -> Iterator[InstNode]:
    """child_nodes() restricted to non-assign children (submodules + leaves)."""
    for inst in non_assign_instances(node.design):
        yield InstNode(node.names + (inst_segment(inst),), inst.getModel(), inst,
                       naja.SNLPath(node.snlpath, inst))


def assign_count(design) -> int:
    return sum(1 for _ in assign_instances(design))


def node_from_ids(id_list: List[int]) -> InstNode:
    """Build an InstNode from a top-rooted instance-id list."""
    design = top_design()
    names = [design.getName()]
    snlpath = naja.SNLPath()
    inst = None
    for i in id_list:
        inst = design.getInstanceByID(i)
        snlpath = naja.SNLPath(snlpath, inst)
        names.append(inst_segment(inst))
        design = inst.getModel()
    return InstNode(tuple(names), design, inst, snlpath)


def path_from_ids(id_list: List[int]) -> List[str]:
    design = top_design()
    parts = [design.getName()]
    for i in id_list:
        inst = design.getInstanceByID(i)
        if inst is None:
            break
        parts.append(inst_segment(inst))
        design = inst.getModel()
    return parts


# -- terms / nets ------------------------------------------------------------

def is_bus(obj) -> bool:
    return type(obj).__name__ in _BUS_TYPES


def obj_bits(obj) -> list:
    """Bit-level components of a term/net (itself if already a bit/scalar)."""
    if is_bus(obj):
        try:
            return list(obj.getBits())
        except Exception:
            return [obj]
    return [obj]


def obj_width(obj) -> int:
    if is_bus(obj):
        try:
            return abs(obj.getMSB() - obj.getLSB()) + 1
        except Exception:
            return 1
    return 1


def net_bit(net, index: int):
    if is_bus(net):
        try:
            return net.getBit(index)
        except Exception:
            return None
    return None


def term_bit(term, index: int):
    if not is_bus(term):
        return None
    try:
        for b in term.getBits():
            if b.getBit() == index:
                return b
    except Exception:
        return None
    return None


def net_constant_value(net) -> Optional[str]:
    """Four-state value carried by a constant/supply bit-net, if any."""
    if net is None or not hasattr(net, "getType"):
        return None
    try:
        return _NET_CONSTANT_VALUES.get(net.getType())
    except Exception:
        return None


def assign_constant_value(inst_term) -> Optional[str]:
    """Literal value driving an assign primitive's output inst-term.

    Slang lowering creates one scalar assign instance per driven bit.  Its
    anonymous input net is typed Assign0/Assign1/AssignX/AssignZ, so inspecting
    that input preserves four-state literals without reading source text.
    """
    try:
        inst = inst_term.getInstance()
        if not inst.getModel().isAssign():
            return None
        for peer in inst.getInstTerms():
            if peer.getDirection() == DIR_INPUT:
                value = net_constant_value(peer.getNet())
                if value is not None:
                    return value
    except Exception:
        return None
    return None


# -- equipotentials ----------------------------------------------------------

def build_equipotential(kind: str, owner: InstNode, bit_obj,
                        traverse_assigns: bool = True):
    """Raw SNLEquipotential for a bit-level term or net in ``owner``'s scope.

    Connectivity queries treat lowered assign primitives as transparent glue.
    Callers that need the adjacent assign occurrence itself (notably constant
    driver rendering) can request the standard, non-traversing mode.
    """
    mode = (naja.SNLEquipotential.Mode.TraverseAssigns
            if traverse_assigns else naja.SNLEquipotential.Mode.Standard)

    def equipotential(component):
        return naja.SNLEquipotential(component, mode=mode)

    try:
        if kind == "term":
            if owner.is_top:
                return equipotential(bit_obj)
            inst_term = owner.snl_instance.getInstTerm(bit_obj)
            occ = naja.SNLOccurrence(owner.snlpath.getHeadPath(), inst_term)
            return equipotential(occ)
        # net bit: reach the equipotential through a connected component.
        inst_terms = list(bit_obj.getInstTerms())
        if inst_terms:
            occ = naja.SNLOccurrence(owner.snlpath, inst_terms[0])
            return equipotential(occ)
        bit_terms = list(bit_obj.getBitTerms()) if hasattr(
            bit_obj, "getBitTerms") else []
        if bit_terms:
            if owner.is_top:
                return equipotential(bit_terms[0])
            inst_term = owner.snl_instance.getInstTerm(bit_terms[0])
            occ = naja.SNLOccurrence(owner.snlpath.getHeadPath(), inst_term)
            return equipotential(occ)
    except Exception:
        return None
    return None


def equipotential_constant_value(eq) -> Optional[str]:
    """Four-state constant value propagated across an equipotential."""
    try:
        for predicate, value in (
            (eq.isConst0, "0"),
            (eq.isConst1, "1"),
            (eq.isConstX, "X"),
            (eq.isConstZ, "Z"),
        ):
            if predicate():
                return value
    except Exception:
        pass
    return None


def equi_leaf_occurrences(eq):
    """Yield (inst_term, id_list) for leaf-instance inst-term occurrences."""
    for occ in eq.getInstTermOccurrences():
        it = occ.getInstTerm()
        inst = it.getInstance()
        if not inst.getModel().isLeaf():
            continue
        ids = list(occ.getPath().getInstanceIDs())
        ids.append(inst.getID())
        yield it, ids


def equi_top_terms(eq):
    """Yield top-level design terms on the equipotential."""
    return eq.getTerms()


def equi_size(eq, cap: int) -> object:
    n = 0
    try:
        for _ in eq.getInstTermOccurrences():
            n += 1
            if n >= cap:
                return f"{cap}+"
    except Exception:
        return None
    return n


# -- logical cones (SNLLogicalCone) ------------------------------------------

def seed_occurrence(kind: str, owner: InstNode, bit_obj):
    """SNLOccurrence for a bit-level term/net in `owner`'s scope — the seed a
    SNLLogicalCone is rooted at. Mirrors build_equipotential's occurrence
    construction (term vs net, top vs nested)."""
    try:
        if kind == "term":
            if owner.is_top:
                return naja.SNLOccurrence(bit_obj)
            inst_term = owner.snl_instance.getInstTerm(bit_obj)
            return naja.SNLOccurrence(owner.snlpath.getHeadPath(), inst_term)
        inst_terms = list(bit_obj.getInstTerms())
        if inst_terms:
            return naja.SNLOccurrence(owner.snlpath, inst_terms[0])
        bit_terms = list(bit_obj.getBitTerms()) if hasattr(
            bit_obj, "getBitTerms") else []
        if bit_terms:
            if owner.is_top:
                return naja.SNLOccurrence(bit_terms[0])
            inst_term = owner.snl_instance.getInstTerm(bit_terms[0])
            return naja.SNLOccurrence(owner.snlpath.getHeadPath(), inst_term)
    except Exception:
        return None
    return None


def occurrence_leaf(occ):
    """(SNLInstance, top-rooted instance-id list, model bit term) for a cone
    term-node occurrence, or (None, None, None).

    Since najaeda 0.8.5 a LogicCone Internal/Flop/Blackbox node carries the
    encountered ``SNLInstTerm`` occurrence (one node per crossed pin), with
    getPath() the path to the instance's parent. Root/Ports nodes carry plain
    term occurrences, for which getInstTerm() returns None.
    """
    inst_term = occ.getInstTerm()
    if inst_term is None:
        return None, None, None
    inst = inst_term.getInstance()
    ids = list(occ.getPath().getInstanceIDs())
    return inst, ids + [inst.getID()], inst_term.getBitTerm()


def bit_label(bit_term) -> str:
    """Display label for a scalar term or bus-term bit."""
    return object_label(bit_term, "term")
