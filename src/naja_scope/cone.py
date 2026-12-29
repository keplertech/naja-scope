# SPDX-License-Identifier: Apache-2.0
"""Cone tracing on top of naja's native `LogicCone`.

`LogicCone(seed_occurrence, FanIn|FanOut)` builds, in C++, the rooted DAG
of combinational logic between the seed bit and the surrounding sequential /
port / black-box barriers, crossing hierarchy and following combinatorial arcs
only. naja-scope no longer hand-rolls the equipotential BFS; it seeds the cone,
then turns the DAG into a token-bounded summary:

* `getNodeCount()` / `getNodes()` kinds  -> size + counts_by_kind,
* `getNodes()` internal leaf-cell pins     -> cell_count (unique cells),
* `getLeaves()`                             -> the stop-at-flops frontier
  (flops, top ports, opaque black boxes), categorised and bounded, each
  frontier instance listing the pins the cone reached,
* the flop frontier grouped by top-level submodule, naming the registers that
  lie OUTSIDE the cone root's own subtree -> the cross-hierarchy answer.

Token-bounding here is a correctness requirement: counts
are always exact, but every materialised list is capped with a truncation
marker — never a full node/edge dump.

The native cone is intrinsically stop-at-flops (a flop's D->Q is not a
combinatorial arc), so there is no `stop=none` mode and no traversal cap; size
bounding is the caller's job and lives here.

Since najaeda 0.8.5 the cone is pin-level: every crossed pin (both ends of a
cell arc, and hierarchy pins) is its own node, carrying an SNLInstTerm
occurrence. `node_count`/`counts_by_kind` therefore count pins; `cell_count`
gives the number of distinct leaf cells crossed.
"""

from __future__ import annotations

from typing import Dict, List

from najaeda import naja

from . import seed, snl
from .errors import ScopeError
from .packed import PackedFields
from .resolve import Resolved
from .source_index import SrcRange

DEFAULT_MAX_FRONTIER = 50
HARD_MAX_FRONTIER = 200
MAX_ATTRIBUTION_PAIRS = 2000

_DIRECTIONS = {
    "fanin": naja.LogicCone.FanIn,
    "fanout": naja.LogicCone.FanOut,
}
# getLeaves() kinds that are barriers, by category.
_LEAF_KINDS = {"flop", "ports", "blackbox"}


def _bits_of(resolved: Resolved) -> List:
    if resolved.kind in ("term", "net"):
        return resolved.bits()
    raise ScopeError(f"'{resolved.path}' is an instance; trace_cone expects a "
                     "term or net.")


def _subtree_key(path):
    return tuple(path[:2] if len(path) >= 3 else path[:1])


def _port_label(netcomp):
    return (snl.top_design().getName(), snl.object_segment(netcomp, "term"),
            netcomp.getBit() if type(netcomp).__name__ == "SNLBusTermBit" else None)


def _leaf_record(inst, ids) -> dict:
    entry = {"path": snl.path_from_ids(ids), "kind": "instance", "bit": None,
             "label": snl.friendly_label(inst),
             "output_nets": snl.output_net_labels(inst),
             "model": inst.getModel().getName(),
             "pins": []}
    loc = snl.source_loc(inst)
    if loc:
        entry["src"] = SrcRange.from_loc(loc).to_ref()
    return entry


def _seeds(resolved: Resolved, bit, *, traverse_assigns=True):
    """(occurrence, driver) cone seeds for one bit of the queried object.

    A term (top port, submodule port or leaf-cell pin) is traced
    directionally from that pin, as naja's pin-level LogicCone does: fanout of
    a submodule input stays inside the submodule. `driver` is set when the
    pin itself drives the root (a leaf output or a top input), so a register
    or opaque cell output, or a top input port, reports itself as the frontier
    when the cone cannot go further.

    A net names the whole equipotential, so its cone is seeded at every
    driver (leaf output pins and top input ports), covering loads on both
    sides of hierarchy boundaries. Undriven nets fall back to the net itself.
    `driver` is ``(inst_term, ids)`` for a leaf pin, ``(bit_term, None)`` for
    a top port.
    """
    owner = resolved.owner
    if resolved.kind == "term":
        occ = snl.seed_occurrence(resolved.kind, owner, bit)
        if occ is None:
            return []
        driver = None
        if owner.is_top:
            if bit.getDirection() != snl.DIR_OUTPUT:
                driver = (bit, None)
        elif owner.is_leaf():
            it = occ.getInstTerm()
            if it is not None and it.getDirection() != snl.DIR_INPUT:
                driver = (it, snl.occurrence_leaf(occ)[1])
        return [(occ, driver)]
    seeds = []
    eq = snl.build_equipotential(resolved.kind, owner, bit, traverse_assigns=traverse_assigns)
    if eq is not None:
        for occ in eq.getInstTermOccurrences():
            it = occ.getInstTerm()
            inst = it.getInstance()
            if not inst.getModel().isLeaf() or it.getDirection() == snl.DIR_INPUT:
                continue
            ids = list(occ.getPath().getInstanceIDs()) + [inst.getID()]
            seeds.append((naja.SNLOccurrence(occ.getPath(), it), (it, ids)))
        for term in eq.getTerms():
            if term.getDirection() == snl.DIR_OUTPUT:
                continue
            seeds.append((naja.SNLOccurrence(term), (term, None)))
    if not seeds:
        occ = snl.seed_occurrence(resolved.kind, owner, bit)
        if occ is not None:
            seeds.append((occ, None))
    return seeds


def _driver_seed(obj, ids):
    if ids is None:
        return naja.SNLOccurrence(obj), (obj, None)
    owner = snl.node_from_ids(ids[:-1])
    return naja.SNLOccurrence(owner.snlpath, obj), (obj, ids)


def _driver_frontier(driver, add_frontier, add_port):
    obj, ids = driver
    if ids is None:
        add_port(obj)
        return True
    inst = obj.getInstance()
    model = inst.getModel()
    if model.isBlackBox():
        add_frontier("blackbox", inst, ids, obj.getBitTerm())
        return True
    elif model.isSequential():
        add_frontier("flop", inst, ids, obj.getBitTerm())
        return True
    # A constant/tie cell with no input arcs is not a frontier.
    return False


def _selection(high, low):
    return high if high == low else f"{high}:{low}"


def _driver_traces(drivers):
    """Export targets for driver pins, with adjacent bus bits as ranges."""
    pins = {}
    for obj, ids in drivers:
        term = obj if ids is None else obj.getBitTerm()
        path = ([snl.top_design().getName()] if ids is None
                else snl.path_from_ids(ids)) + [snl.object_segment(term, "term")]
        pins.setdefault(tuple(path), set()).add(seed.bit_index(term))
    traces = []
    for path, bits in pins.items():
        if None in bits:
            traces.append({"path": list(path)})
            continue
        runs = []
        for bit in sorted(bits, reverse=True):
            if runs and runs[-1][1] == bit + 1:
                runs[-1][1] = bit
            else:
                runs.append([bit, bit])
        traces += [{"path": list(path), "bit": _selection(*run)} for run in runs]
    return traces, sum(map(len, pins.values()))


def _next_step(resolved, drivers):
    """How to draw this fan-in cone. Schematic targets are pins and ports, so
    a net is drawn from the pins that drive it, which gives the same cone."""
    from .schematic import trace_step
    if resolved.kind == "net":
        return trace_step(*_driver_traces(drivers))
    target = {"path": resolved.path}
    if resolved.bit_range is not None:
        target["bit"] = _selection(*resolved.bit_range)
    elif resolved.bit is not None:
        target["bit"] = resolved.bit
    return trace_step([target], len(resolved.bits()))


def _pin_sort_key(label: str):
    name, _, rest = label.partition("[")
    return (name, int(rest[:-1]) if rest else -1)


def _cross_hierarchy(root_path, flops):
    root_subtree = _subtree_key(root_path)
    groups = {}
    for rec in flops.values():
        key = _subtree_key(rec["path"])
        bucket = groups.setdefault(key, {"path": list(key), "count": 0, "examples": []})
        bucket["count"] += 1
        if len(bucket["examples"]) < 3:
            bucket["examples"].append(rec["path"])
    outside = [v for k, v in groups.items() if k != root_subtree]
    return {
        "root_subtree": list(root_subtree),
        "by_subtree": sorted(groups.values(), key=lambda v: -v["count"])[:20],
        "outside_root_subtree": {
            "count": sum(v["count"] for v in outside),
            "subtrees": sorted(v["path"] for v in outside),
            "examples": [p for v in outside for p in v["examples"]][:10],
        },
    }


def _attribute(frontier, memberships, seed_indices):
    """Emit the same capped pairs in both directions. Count all pairs first."""
    total = sum(mask.bit_count() for mask in memberships.values())
    remaining = MAX_ATTRIBUTION_PAIRS
    by_seed = {}
    for kind in ("ports", "flops", "blackboxes"):
        for row, rec in enumerate(frontier[kind]):
            reached = set()
            pins = [None] if kind == "ports" else rec["pins"]
            for index, pin in enumerate(pins):
                mask = memberships[id(rec), pin]
                ref = [kind, row] if pin is None else [kind, row, index]
                while mask and remaining:
                    flag = mask & -mask
                    bit = flag.bit_length() - 1
                    by_seed.setdefault(bit, []).append(ref)
                    reached.add(bit)
                    remaining -= 1
                    mask ^= flag
            rec["seed_bits"] = [seed_indices[i] for i in sorted(reached)]
    count = MAX_ATTRIBUTION_PAIRS - remaining
    return {
        "by_seed_bit": [{"bit": seed_indices[i], "frontier": by_seed[i]}
                        for i in sorted(by_seed)],
        "seed_bit_total": len(seed_indices),
        "frontier_bit_total": len(memberships),
        "pair_total": total,
        "pair_count": count,
        "truncated": count < total,
    }


def trace_cone(resolved: Resolved, session, direction: str,
               max_frontier: int = DEFAULT_MAX_FRONTIER, attribute_bits: bool = False) -> dict:
    if direction not in _DIRECTIONS:
        raise ScopeError("direction must be 'fanin' or 'fanout'.")
    max_frontier = max(1, min(max_frontier, HARD_MAX_FRONTIER))
    cone_dir = _DIRECTIONS[direction]

    bits = _bits_of(resolved)
    node_count = 0
    counts_by_kind: Dict[str, int] = {}
    counts_by_model: Dict[str, int] = {}
    # Distinct crossed leaf cells (hierarchy pins excluded), by id path.
    cells = set()
    # Frontier deduped across seed bits by identity (path / port label).
    flops: Dict[str, dict] = {}
    blackboxes: Dict[str, dict] = {}
    ports: Dict[str, dict] = {}
    fields = PackedFields()
    memberships = {} if attribute_bits else None
    seed_mask = 0

    def add_frontier(kind, inst, ids, term):
        pin = snl.bit_label(term)
        bucket = flops if kind == "flop" else blackboxes
        key = tuple(ids)
        rec = bucket.get(key)
        if rec is None:
            rec = bucket[key] = _leaf_record(inst, ids)
            if kind == "flop":
                counts_by_model[rec["model"]] = (
                    counts_by_model.get(rec["model"], 0) + 1)
        if pin not in rec["pins"]:
            rec["pins"].append(pin)
            annotation = fields.annotations(term)
            if annotation:
                rec.setdefault("pin_details", []).append({"label": pin, **annotation})
        if memberships is not None:
            identity = id(rec), pin
            memberships[identity] = memberships.get(identity, 0) | seed_mask

    def add_port(netcomp):
        label = _port_label(netcomp)
        if label not in ports:
            ports[label] = {"port": list(label[:2]),
                            "path": list(label[:2]), "bit": label[2],
                            "kind": "term", "term_id": netcomp.getID(),
                            "label": snl.object_label(netcomp, "term"),
                            **fields.annotations(netcomp)}
        if memberships is not None:
            identity = id(ports[label]), None
            memberships[identity] = memberships.get(identity, 0) | seed_mask

    diagnostics = []
    drivers = []
    want = "drivers" if direction == "fanin" else "loads"
    for index, (bit, info, recovery) in enumerate(
            seed.diagnose_bits(resolved, bits, want, session, fields)):
        if memberships is not None:
            seed_mask = 1 << index
        if info["seed_status"] == "aliased":
            if direction == "fanin":
                starts = [_driver_seed(*pin) for pin in recovery.endpoints]
            else:
                starts = _seeds(recovery.anchor, recovery.anchor.obj, traverse_assigns=False)
        else:
            starts = _seeds(resolved, bit, traverse_assigns=info["seed_status"] not in
                            ("no_drivers", "no_loads"))
        advanced = False
        drivers += [driver for _occ, driver in starts if driver is not None]
        for occ, driver in starts:
            cone = naja.LogicCone(occ, cone_dir)
            if direction == "fanin" and driver is not None \
                    and not cone.getRoot()[3]:
                # The driver itself is the barrier: a register or opaque cell
                # output, or a top input port. Report it as the frontier.
                advanced |= _driver_frontier(driver, add_frontier, add_port)
            node_count += cone.getNodeCount()
            advanced |= cone.getNodeCount() > 1
            for (_id, node_occ, kind, _nx, _pv) in cone.getNodes():
                counts_by_kind[kind] = counts_by_kind.get(kind, 0) + 1
                if kind == "internal":
                    inst, ids, _term = snl.occurrence_leaf(node_occ)
                    if inst is not None and inst.getModel().isLeaf():
                        cells.add(tuple(ids))
            for (_id, leaf_occ, kind, _nx, _pv) in cone.getLeaves():
                if kind not in _LEAF_KINDS:
                    continue
                if kind == "ports":
                    nc = leaf_occ.getNetComponent()
                    if nc is not None:
                        add_port(nc)
                    continue
                inst, ids, term = snl.occurrence_leaf(leaf_occ)
                if inst is not None:
                    add_frontier(kind, inst, ids, term)
        if not advanced and info["seed_status"] == "ok":
            info.update(seed_status="no_path", note=seed.NOTES["no_path"])
        diagnostics.append(info)

    for rec in list(flops.values()) + list(blackboxes.values()):
        rec["pins"].sort(key=_pin_sort_key)
    flop_list = sorted(flops.values(), key=lambda r: r["path"])
    bb_list = sorted(blackboxes.values(), key=lambda r: r["path"])
    port_list = sorted(ports.values(), key=lambda r: r["port"])
    frontier_truncated = (len(flop_list) > max_frontier
                          or len(bb_list) > max_frontier
                          or len(port_list) > max_frontier)

    out = {
        "root": resolved.path, **resolved.selection(fields), "kind": resolved.kind,
        "label": snl.object_label(resolved.obj, resolved.kind),
        "direction": direction,
        "stop": "flops",  # native cone always stops at flops/ports/black boxes
        "seed": "pin" if resolved.kind == "term" else "net",
        "seed_bits": len(bits),
        "node_count": node_count,
        "node_count_summed_over_bits": len(bits) > 1,
        "cell_count": len(cells),
        "counts_by_kind": dict(
            sorted(counts_by_kind.items(), key=lambda kv: -kv[1])),
        "frontier": {
            "flop_count": len(flop_list),
            "port_count": len(port_list),
            "blackbox_count": len(bb_list),
            "flops": flop_list[:max_frontier],
            "ports": port_list[:max_frontier],
            "blackboxes": bb_list[:max_frontier],
            "truncated": frontier_truncated,
        },
        "counts_by_model": dict(
            sorted(counts_by_model.items(), key=lambda kv: -kv[1])[:20]),
        "cross_hierarchy": _cross_hierarchy(resolved.path, flops),
        "truncated": frontier_truncated,
        **seed.summarize(diagnostics),
    }
    if memberships is not None:
        attribution = _attribute(out["frontier"], memberships, [d["bit"] for d in diagnostics])
        out["bit_attribution"] = attribution
        out["truncated"] |= attribution["truncated"]
    if direction == "fanin" and (flop_list or port_list or bb_list):
        step = _next_step(resolved, drivers)
        if step:
            out["next_step"] = step
    return out
