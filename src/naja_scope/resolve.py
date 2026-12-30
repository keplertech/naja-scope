# SPDX-License-Identifier: Apache-2.0
"""Literal hierarchical paths with optional signal bit or packed member selects."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import List, Optional

from . import snl
from .errors import ResolveError, ScopeError
from .packed import PackedFields
from .source_index import SrcRange

_MAX_SUGGESTION_SCAN = 2000
_BIT_RANGE = re.compile(r"(-?[0-9]+):(-?[0-9]+)")


def validate_path(path: List[str]) -> List[str]:
    if not isinstance(path, list) or any(not isinstance(n, str) or not n for n in path):
        raise ScopeError("path must be a JSON list of non-empty exact names; string paths are not accepted.")
    return path


@dataclass
class Resolved:
    kind: str                  # "instance" | "term" | "net"
    obj: object                # snl.InstNode | raw SNL term/net (bit if selected)
    path: List[str]            # literal names/id segments including top
    owner: snl.InstNode        # InstNode owning the term/net (or the parent)
    bit: Optional[int] = None  # explicit bit select, if any
    bit_range: Optional[tuple[int, int]] = None  # inclusive (high, low)

    def bits(self):
        bits = snl.obj_bits(self.obj)
        if self.bit_range is None:
            return bits
        high, low = self.bit_range
        return [bit for bit in bits if low <= bit.getBit() <= high]

    def selection(self, fields=None):
        out = {"bit": self.bit}
        if self.bit_range is not None:
            out["bit_range"] = list(self.bit_range)
        if self.kind in ("term", "net"):
            out.update((fields or PackedFields()).annotations(self.obj))
        return out


def _safe(fn):
    try:
        return fn()
    except Exception:
        return None


def describe(resolved: Resolved, session=None) -> dict:
    """Compact descriptor dict for one resolved object."""
    out = {"kind": resolved.kind, "path": resolved.path, **resolved.selection()}
    obj = resolved.obj
    if resolved.kind == "instance":
        out["label"] = obj.name if obj.is_top else snl.friendly_label(obj.snl_instance)
        out["model"] = obj.model_name
        out["is_leaf"] = obj.is_leaf()
        if obj.is_leaf():
            out["is_sequential"] = _safe(obj.is_sequential)
        else:
            out["children"] = obj.child_count()
    elif resolved.kind == "term":
        out["dir"] = snl.direction_str(obj.getDirection())
        out["width"] = snl.obj_width(obj)
        role = snl.role_str(_safe(lambda: obj.getRole()))
        if role:
            out["role"] = role
    elif resolved.kind == "net":
        out["width"] = snl.obj_width(obj)
    if resolved.kind in ("term", "net"):
        out["label"] = snl.object_label(obj, resolved.kind)
        out[f"{resolved.kind}_id"] = obj.getID()
        if resolved.bit_range is not None:
            out["width"] = resolved.bit_range[0] - resolved.bit_range[1] + 1
    src = source_ref(resolved, session)
    if src:
        out["src"] = src
    origins = [r.to_ref() for r in source_origins(resolved)[:MAX_ORIGINS]]
    if origins:
        out["origins"] = origins
    return out


def source_range(resolved: Resolved) -> Optional[SrcRange]:
    """SrcRange for a resolved object, straight from its SNL source refs."""
    if resolved.kind == "instance":
        loc = resolved.obj.source_loc()
    else:
        loc = snl.source_loc(resolved.obj)
        if loc is None and resolved.owner is not None:
            loc = resolved.owner.source_loc()
    return SrcRange.from_loc(loc) if loc else None


def source_ref(resolved: Resolved, session=None) -> Optional[str]:
    """`file:start-end` for a resolved object, straight from its SNL source refs."""
    rng = source_range(resolved)
    return rng.to_ref() if rng else None


# Cap on upstream origins listed per object (a Yosys src attribute can merge
# many RTL locations into one cell).
MAX_ORIGINS = 8


def source_origins(resolved: Resolved) -> List[SrcRange]:
    """Upstream source origins (e.g. Yosys src -> RTL) beyond source_range."""
    if resolved.kind == "instance":
        locs = resolved.obj.source_origins()
    else:
        locs = snl.source_origins(resolved.obj)
    return [SrcRange.from_loc(loc) for loc in locs]


def _level_names(node: snl.InstNode, cap: int = _MAX_SUGGESTION_SCAN):
    """(child names, term names, net names) visible at one hierarchy level."""
    children, terms, nets = [], [], []
    for inst in node.design.getInstances():
        children.append(snl.inst_segment(inst))
        if len(children) >= cap:
            break
    for term in node.design.getTerms():
        terms.append(snl.object_segment(term, "term"))
        if len(terms) >= cap:
            break
    for net in node.design.getNets():
        nets.append(snl.object_segment(net, "net"))
        if len(nets) >= cap:
            break
    return children, terms, nets


def _suggest(segment: str, node: snl.InstNode) -> List[str]:
    import difflib
    children, terms, nets = _level_names(node)
    pool = list(dict.fromkeys(name for name in children + terms + nets if name))
    close = difflib.get_close_matches(segment, pool, n=8, cutoff=0.5)
    lowered = segment.lower()
    for name in pool:
        if lowered in name.lower() and name not in close:
            close.append(name)
        if len(close) >= 8:
            break
    return close[:8]


def _glob_literal(name: str) -> str:
    """Escape a literal name for find's per-element fnmatch patterns."""
    return re.sub(r"([*?[])", r"[\1]", name)


def _next_step(segment: str, node: snl.InstNode) -> str:
    """The call to try when no name at this level is close to segment."""
    def call(tool, argument, value):
        return f"{tool}({argument}={json.dumps(value, ensure_ascii=False)})"

    if node.is_leaf():
        # Nothing below a leaf but its pins and nets.
        return call("find", "pattern", [_glob_literal(n) for n in node.path] + ["*"])
    if re.fullmatch(r"#+[0-9]+", segment):
        # Ids are local to one parent, so searching for one elsewhere is useless.
        return call("get_hierarchy", "path", node.path)
    return call("find", "pattern", ["**", f"*{_glob_literal(segment)}*"])


def _select(node, name, kind, obj, bounds, member=None):
    path = node.path + [name]
    if bounds is None:
        return Resolved(kind, obj, path, node)
    high, low = bounds
    if member is not None:
        base, width = member
        if not 0 <= low <= high < width:
            return None
        high, low = high + base, low + base
        if not snl.is_bus(obj):
            return Resolved(kind, obj, path, node)
    if not snl.is_bus(obj):
        return None
    end_high, end_low = sorted((obj.getMSB(), obj.getLSB()), reverse=True)
    if not end_low <= low <= high <= end_high:
        return None
    if high == low:
        pick = snl.term_bit if kind == "term" else snl.net_bit
        selected = pick(obj, high)
        return Resolved(kind, selected, path, node, high) if selected is not None else None
    return Resolved(kind, obj, path, node, bit_range=(high, low))


def _field_matches(node, name, kind, bounds):
    if "." not in name:
        return []
    fields = PackedFields()
    # Keep dots inside literal object names. Try the longest base first.
    for split in reversed([i for i, char in enumerate(name) if char == "."]):
        base, member = name[:split], name[split + 1:]
        matches = []
        for obj_kind in ("term", "net"):
            if kind not in (None, obj_kind) or not base:
                continue
            obj = snl.object_by_segment(node.design, base, obj_kind)
            if obj is None:
                continue
            span = fields.span(obj, member)
            if span is not None:
                match = _select(node, base, obj_kind, obj, bounds or (span[1] - 1, 0), span)
                if match is not None:
                    matches.append(match)
        if matches:
            return matches
    return []


def resolve_path(session, path: List[str], kind: Optional[str] = None,
                 bit: int | str | None = None) -> List[Resolved]:
    """Walk exact names, then try a packed member suffix on the final element."""
    validate_path(path)
    bounds = None
    if type(bit) is int:
        bounds = bit, bit
    elif isinstance(bit, str) and (match := _BIT_RANGE.fullmatch(bit)):
        try:
            high, low = sorted(map(int, match.groups()), reverse=True)
        except ValueError as exc:
            raise ScopeError("bit range indices are too large.") from exc
        bounds = high, low
    elif bit is not None:
        raise ScopeError("bit must be an integer, an inclusive range such as '7:4', or null.")
    if kind not in (None, "instance", "term", "net"):
        raise ScopeError("kind must be instance, term or net.")
    session.require_top()
    node = snl.top_node()
    start = int(bool(path) and path[0] == node.name)
    if start == len(path):
        if bit is not None or kind not in (None, "instance"):
            raise ScopeError("The top is an instance and cannot have a bit select.")
        return [Resolved("instance", node, node.path, node)]
    for index in range(start, len(path)):
        name = path[index]
        last = index == len(path) - 1
        matches = []
        child = snl.child_node(node, name)
        if child is not None and bit is None:
            matches.append(Resolved("instance", child, child.path, node))
        if last:
            literal = child is not None
            for obj_kind in ("term", "net"):
                obj = snl.object_by_segment(node.design, name, obj_kind)
                literal |= obj is not None
                if kind not in (None, obj_kind):
                    continue
                if obj is not None:
                    if (bit is None and not obj.getName()
                            and type(obj).__name__ in ("SNLBusTerm", "SNLBusNet")):
                        if matches and kind is None:
                            continue
                        raise ScopeError(f"{snl.object_label(obj, obj_kind)} is an unnamed bus; select a bit with bit.")
                    match = _select(node, name, obj_kind, obj, bounds)
                    if match is not None:
                        matches.append(match)
            matches = [m for m in matches if kind is None or m.kind == kind]
            if not matches and not literal and kind != "instance":
                matches = _field_matches(node, name, kind, bounds)
            if matches:
                return matches
        elif child is not None:
            node = child
            continue
        suggestions = _suggest(name, node)
        raise ResolveError(path, index, node.path, suggestions,
                           None if suggestions else _next_step(name, node))
