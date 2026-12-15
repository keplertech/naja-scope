# SPDX-License-Identifier: Apache-2.0
"""Bit-level electrical diagnostics shared by cone and endpoint queries."""

from dataclasses import dataclass

from . import snl
from .resolve import Resolved
from .source_index import SrcRange, sv_condition_reads

MAX_ALIAS_NETS = 64
MAX_DIAGNOSTIC_PINS = 8
NOTES = {
    "no_loads": "This bit has no loads in the elaborated netlist.",
    "no_drivers": "This bit has no drivers in the elaborated netlist.",
    "constant": "This bit is tied to a constant in the elaborated netlist.",
    "port_only": "The elaborated bit connects only to top-level ports.",
    "aliased": "Reached elaborated endpoints through pass-through cells from this bit.",
    "no_path": "No endpoint was reached in the requested direction.",
}


def bit_index(bit):
    return bit.getBit() if type(bit).__name__ in ("SNLBusNetBit", "SNLBusTermBit") else None


def net_seed(net, owner):
    return Resolved("net", net, owner.path + [snl.object_segment(net, "net")],
                    owner, bit_index(net))


def _key(seed):
    return tuple(seed.path), seed.bit


def pin_key(pin):
    obj, ids = pin
    term = obj.getBitTerm() if ids is not None else obj
    return (tuple(ids) if ids is not None else (), term.getID(), bit_index(term))


def _net_ref(seed, fields):
    return {"path": seed.path, **seed.selection(fields), "label": snl.object_label(seed.obj, "net")}


def _pin_ref(pin, fields):
    obj, ids = pin
    if ids is None:
        return {"path": [snl.top_design().getName(), snl.object_segment(obj, "term")],
                "pin": snl.bit_label(obj), **fields.annotations(obj)}
    inst = obj.getInstance()
    term = obj.getBitTerm()
    out = {"path": snl.path_from_ids(ids), "model": inst.getModel().getName(),
           "pin": snl.bit_label(term), **fields.annotations(term)}
    loc = snl.source_loc(inst)
    if loc:
        out["src"] = SrcRange.from_loc(loc).to_ref()
    return out


@dataclass
class Connections:
    drivers: list
    loads: list
    constant: str | None


def _connections(resolved, bit):
    eq = snl.build_equipotential(resolved.kind, resolved.owner, bit, traverse_assigns=False)
    pins = list(snl.equi_leaf_occurrences(eq)) if eq is not None else []
    ports = list(snl.equi_top_terms(eq)) if eq is not None else []
    drivers = [(pin, ids) for pin, ids in pins if pin.getDirection() != snl.DIR_INPUT]
    drivers.extend((port, None) for port in ports if port.getDirection() != snl.DIR_OUTPUT)
    loads = [(pin, ids) for pin, ids in pins if pin.getDirection() != snl.DIR_OUTPUT]
    loads.extend((port, None) for port in ports if port.getDirection() != snl.DIR_INPUT)
    net = bit if resolved.kind == "net" else bit.getNet()
    constant = snl.net_constant_value(net) or snl.equipotential_constant_value(eq)
    if constant is None and len(drivers) == 1 and drivers[0][1] is not None:
        driver = drivers[0][0]
        model = driver.getInstance().getModel()
        constant = snl.assign_constant_value(driver)
        if constant is None:
            for predicate, value in (("isConst0", "0"), ("isConst1", "1")):
                check = getattr(model, predicate, None)
                if check and check():
                    constant = value
                    break
    return Connections(drivers, loads, constant)


def _peer(pin):
    """Other side of a one-input, one-output identity primitive."""
    term, ids = pin
    if ids is None:
        return None
    inst = term.getInstance()
    model = inst.getModel()
    if not (model.isAssign() or (model.isPrimitive() and model.isBuf())):
        return None
    peers = list(inst.getInstTerms())
    if (len(peers) != 2 or {p.getDirection() for p in peers}
            != {snl.DIR_INPUT, snl.DIR_OUTPUT}):
        return None
    return next(p for p in peers if p.getDirection() != term.getDirection())


def _constant_through_assigns(connections):
    seen = set()
    while connections.constant is None and len(connections.drivers) == 1:
        pin, ids = connections.drivers[0]
        if ids is None or not pin.getInstance().getModel().isAssign():
            return None
        key = tuple(ids)
        if key in seen or len(seen) >= MAX_ALIAS_NETS:
            return None
        seen.add(key)
        peer = _peer((pin, ids))
        if peer is None or peer.getNet() is None:
            return None
        net = peer.getNet()
        connections = _connections(net_seed(net, snl.node_from_ids(ids[:-1])), net)
    return connections.constant


@dataclass
class Recovery:
    anchor: Resolved
    endpoints: list
    chain: list
    truncated: bool


def _recover(seed, connections, want, fields):
    """Walk against the query first, then look for useful endpoints in its direction."""
    opposite = "drivers" if want == "loads" else "loads"
    visited = {_key(seed)}
    pending = []
    chain = []
    truncated = False

    def cross(current, pin, peer):
        nonlocal truncated
        net = peer.getNet()
        if net is None:
            return None
        peer = net_seed(net, snl.node_from_ids(pin[1][:-1]))
        key = _key(peer)
        if key in visited:
            return None
        if len(visited) >= MAX_ALIAS_NETS:
            truncated = True
            return None
        visited.add(key)
        chain.append({"from": _net_ref(current, fields), "to": _net_ref(peer, fields),
                      "cell": _pin_ref(pin, fields)})
        return peer, _connections(peer, peer.obj)

    anchor = seed
    while len(pins := getattr(connections, opposite)) == 1:
        pin = pins[0]
        peer = _peer(pin)
        adjacent = cross(anchor, pin, peer) if peer else None
        if adjacent is None:
            break
        anchor, connections = adjacent
        pending.append((anchor, connections))

    endpoints = {}
    for current, adjacent in pending:
        for pin in getattr(adjacent, want):
            peer = _peer(pin)
            if peer is None or (want == "drivers" and snl.assign_constant_value(pin[0]) is not None):
                endpoints[pin_key(pin)] = pin
            else:
                next_connections = cross(current, pin, peer)
                if next_connections is not None:
                    pending.append(next_connections)
    return Recovery(anchor, list(endpoints.values()), chain, truncated)


def diagnose_bits(resolved, bits, want, session, fields):
    evidence = None
    for bit in bits:
        info, recovery = _explain(resolved, bit, want, fields)
        if resolved.kind == "net" and info["seed_status"] == "no_loads":
            # Source ranges and lowered cells refer to the declaration as a whole.
            if evidence is None:
                evidence = _read_sites(resolved, bit, session)
            info.update(evidence)
        yield bit, info, recovery


def _explain(resolved, bit, want, fields):
    """Return original-bit counts and any recovery; both use raw SNL connectivity."""
    connections = _connections(resolved, bit)
    drivers, loads = connections.drivers, connections.loads
    recovery = None
    extra = {}
    constant = _constant_through_assigns(connections)
    if constant is not None:
        status = "constant"
        extra["constant"] = constant
    elif not getattr(connections, want):
        status = "no_" + want
        if resolved.kind == "net":
            recovery = _recover(net_seed(bit, resolved.owner), connections, want, fields)
            if recovery.endpoints:
                status = "aliased"
                extra["alias_chain"] = recovery.chain
                extra["alias_endpoints"] = [
                    _pin_ref(pin, fields) for pin in recovery.endpoints[:MAX_DIAGNOSTIC_PINS]]
                if len(recovery.endpoints) > MAX_DIAGNOSTIC_PINS:
                    extra["alias_endpoints_truncated"] = True
            if recovery.truncated:
                extra["alias_truncated"] = True
        if status != "aliased":
            pins = drivers if want == "loads" else loads
            key = "drivers" if want == "loads" else "loads"
            extra[key] = [_pin_ref(pin, fields) for pin in pins[:MAX_DIAGNOSTIC_PINS]]
            if len(pins) > MAX_DIAGNOSTIC_PINS:
                extra[key + "_truncated"] = True
    elif all(ids is None for _, ids in drivers + loads):
        status = "port_only"
    else:
        status = "ok"
    note = NOTES.get(status)
    if extra.get("alias_truncated"):
        note += " The alias walk reached its limit."
    return {"bit": bit_index(bit), "driver_count": len(drivers), "load_count": len(loads),
            "seed_status": status, "note": note, **fields.annotations(bit), **extra}, recovery


def summarize(diagnostics):
    statuses = {row["seed_status"] for row in diagnostics}
    status = next(iter(statuses)) if len(statuses) == 1 else "mixed"
    notes = {row["note"] for row in diagnostics}
    note = next(iter(notes)) if len(notes) == 1 else "See seed_diagnostics for each bit's status."
    return {"seed_status": status, "note": note, "seed_diagnostics": diagnostics}


def _read_sites(resolved, bit, session):
    declaration = snl.source_loc(bit.getBus() if bit_index(bit) is not None else bit)
    module = snl.source_loc(resolved.owner.design)
    if not declaration or not module or declaration[0] != module[0]:
        return {}
    name = resolved.path[-1]
    lines = sv_condition_reads(session, name, SrcRange.from_loc(declaration),
                               SrcRange.from_loc(module))
    if not lines:
        return {}
    sites = {}
    for inst in resolved.owner.design.getInstances():
        loc = snl.source_loc(inst)
        if not loc or loc[0] != module[0] or loc[1] not in lines or loc[3] != lines[loc[1]][0]:
            continue
        site = sites.setdefault(loc[1], {
            "src": SrcRange(loc[0], loc[1], loc[1]).to_ref(),
            "statement": lines[loc[1]][1],
            "cells": [],
        })
        if len(site["cells"]) >= MAX_DIAGNOSTIC_PINS:
            site["cells_truncated"] = True
            continue
        path = resolved.owner.path + [snl.inst_segment(inst)]
        cell = {"path": path, "model": inst.getModel().getName(),
                "src": SrcRange.from_loc(loc).to_ref()}
        for term in inst.getModel().getBitTerms():
            if term.getDirection() == snl.DIR_OUTPUT and inst.getInstTerm(term).getNet() is not None:
                # Fan-in from the actual output pin inspects the sourced cell.
                cell["follow_up"] = {"tool": "trace_cone", "arguments": {
                    "path": path + [snl.object_segment(term, "term")],
                    "bit": bit_index(term), "kind": "term", "direction": "fanin",
                }}
                break
        site["cells"].append(cell)
    if not sites:
        return {}
    return {"rtl_reads": [sites[i] for i in sorted(sites)[:MAX_DIAGNOSTIC_PINS]],
            "rtl_reads_truncated": len(sites) > MAX_DIAGNOSTIC_PINS}
