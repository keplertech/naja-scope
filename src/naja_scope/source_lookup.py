# SPDX-License-Identifier: Apache-2.0
"""From lines of a source file to the objects they became in the design.

The reverse of get_source. Objects carry their source ranges (declaration and
origins) and, since najaeda 0.8.13, the whole continuous assignment they were
lowered from. Every model is scanned once per loaded design, however often it
is instantiated; the index is dropped when the design changes. The source file
itself is never read.
"""

from __future__ import annotations

import os
from collections import defaultdict
from typing import Callable, Dict, Iterator, List, Optional, Tuple

from . import snl
from .errors import ScopeError
from .runtime import add_change_listener
from .source_index import SrcRange

_MAX_FILE_HINTS = 10


def _parts(path: str) -> Tuple[str, ...]:
    parts = path.replace("\\", "/").split("/")
    return tuple(p for i, p in enumerate(parts) if p != "." and (p or i == 0))


class _Index:
    """Source ranges of the design's objects, by file as the design spells it.

    One table per category, scanned when first needed: {file: [(first line,
    last line, model key, object, range)]}.
    """

    def __init__(self, top):
        self.models: Dict[object, object] = {top.getNLID(): top}
        self.children: Dict[object, list] = {}  # non-leaf instances, with their model key
        queue = [top]
        for design in queue:
            children = self.children[design.getNLID()] = []
            for inst in snl.non_assign_instances(design):
                model = inst.getModel()
                if model.isLeaf():
                    continue
                key = model.getNLID()
                children.append((inst, key))
                if key not in self.models:
                    self.models[key] = model
                    queue.append(model)
        self._tables: Dict[str, Dict[str, list]] = {}

    def below(self, design) -> set:
        """Keys of the design and of every non-leaf model below it."""
        keys = [design.getNLID()]
        seen = set(keys)
        for key in keys:
            for _inst, child in self.children.get(key, ()):  # a leaf has no entry
                if child not in seen:
                    seen.add(child)
                    keys.append(child)
        return seen

    def table(self, category: str) -> Dict[str, list]:
        if category not in self._tables:
            objects, locs = _CATEGORIES[category]
            table = defaultdict(list)
            for key, design in self.models.items():
                for obj in objects(design):
                    for loc in locs(obj):
                        if loc[1]:
                            table[loc[0]].append((loc[1], max(loc[1], loc[2]), key, obj, loc))
            self._tables[category] = dict(table)
        return self._tables[category]

    def files(self) -> set:
        return set(self.table("module")) | set(self.table("cell"))


def _statement_locs(obj) -> list:
    statement = snl.source_statement(obj)
    return [statement[1]] if statement else []


def _declaration_locs(obj) -> list:
    loc = snl.source_loc(obj)
    return [loc] if loc else []


def _signals(design) -> Iterator:
    """Ports, then the named nets that are not a port's own net."""
    ports = set()
    for term in design.getTerms():
        ports.add(term.getName())
        yield term
    for net in design.getNets():
        if net.getName() and net.getName() not in ports:
            yield net


_CATEGORIES: Dict[str, Tuple[Callable, Callable]] = {
    "module": (lambda design: (design,), _declaration_locs),
    "cell": (snl.non_assign_instances, snl.source_locs),
    "statement": (snl.non_assign_instances, _statement_locs),
    "assign": (snl.assign_instances, snl.source_locs),
    "declaration": (_signals, _declaration_locs),
}

_index: Optional[_Index] = None


def _drop_index():
    global _index
    _index = None


add_change_listener(_drop_index)


def _get_index() -> _Index:
    global _index
    if _index is None:
        _index = _Index(snl.top_design())
    return _index


def _select_files(session, file: str, referenced: set) -> set:
    """The design's spellings of one source file.

    An exact spelling or the same file on disk wins; otherwise a trailing part
    of a path ("uart.sv", "rtl/uart.sv") must name a single file.
    """
    # Files on disk are compared by real path, others by their spelling.
    real = {}
    for ref in referenced:
        found = session.find_source_file(ref)
        real[ref] = os.path.realpath(found) if found else ref
    if file in referenced:
        target = real[file]
    elif os.path.isfile(file) and os.path.realpath(file) in real.values():
        target = os.path.realpath(file)
    else:
        wanted = _parts(file)
        targets = {path for ref, path in real.items()
                   if wanted in (_parts(ref)[-len(wanted):], _parts(path)[-len(wanted):])}
        if len(targets) > 1:
            raise ScopeError(f"Source file {file!r} is ambiguous; give a longer path.",
                             suggestions=sorted(targets)[:_MAX_FILE_HINTS])
        if not targets:
            by_name = defaultdict(list)
            for ref in sorted(referenced):
                by_name[_parts(ref)[-1]].append(ref)
            names = snl.close_names(wanted[-1], by_name)
            raise ScopeError(f"Nothing in the design comes from {file!r}.",
                             suggestions=[r for n in names for r in by_name[n]][:_MAX_FILE_HINTS])
        target, = targets
    return {ref for ref, path in real.items() if path == target}


class _Search:
    """Objects of the searched models that come from some lines of a file.
    Results are {model key: [(object, range, ...)]}."""

    def __init__(self, index: _Index, models: set, files: set, line: int, end_line: int):
        self.index, self.models, self.files = index, models, files
        self.line, self.end_line = line, end_line

    def _entries(self, category: str) -> Iterator[tuple]:
        table = self.index.table(category)
        for file in self.files:
            for entry in table.get(file, ()):
                if entry[2] in self.models:
                    yield entry

    def narrowest(self, category: str) -> dict:
        """The objects whose range fits the lines the closest: those within
        them, else those with the narrowest range reaching past them."""
        best, found = None, {}
        for first, last, key, obj, loc in self._entries(category):
            if first > self.end_line or last < self.line:
                continue
            inside = first >= self.line and last <= self.end_line
            span = 0 if inside else last - first + 1
            if best is not None and span > best:
                continue
            if best is None or span < best:
                best, found = span, {}
            # An object with several fitting ranges is one match.
            found.setdefault(key, {}).setdefault(obj.getNLID(), (obj, loc))
        return {key: list(objects.values()) for key, objects in found.items()}

    def modules(self) -> dict:
        """Instances of the modules whose definition starts on the lines."""
        defined = {key: loc for first, _last, key, _design, loc in self._entries("module")
                   if self.line <= first <= self.end_line}
        found = {}
        for parent in self.models if defined else ():
            instances = [(inst, defined[key]) for inst, key in self.index.children.get(parent, ())
                         if key in defined]
            if instances:
                found[parent] = instances
        return found

    def assigned(self) -> dict:
        """Signals driven by the plain `assign a = b` glue made from the
        lines, as (net, range, driven bits)."""
        found = {}
        for key, assigns in self.narrowest("assign").items():
            signals = {}
            for inst, loc in assigns:
                for inst_term in inst.getInstTerms():
                    net = inst_term.getNet()
                    if inst_term.getDirection() != snl.DIR_OUTPUT or net is None:
                        continue
                    bus = net.getBus() if hasattr(net, "getBus") else None
                    entry = signals.setdefault((bus or net).getNLID(), (bus or net, loc, []))
                    if bus is not None:
                        entry[2].append(net.getBit())
            found[key] = list(signals.values())
        return found


class _Occurrences:
    """Occurrences below `root` of objects given per model, in tree order.
    Only subtrees holding some are walked."""

    def __init__(self, index: _Index, root, found: dict):
        self._index, self._root, self._found = index, root, found
        self._counts: Dict[object, int] = {}
        self.total = self._count(root.design.getNLID())

    def _count(self, key) -> int:
        if key not in self._counts:
            self._counts[key] = len(self._found.get(key, ())) + sum(
                self._count(child) for _inst, child in self._index.children.get(key, ()))
        return self._counts[key]

    def __iter__(self) -> Iterator[tuple]:
        yield from self._walk(self._root, self._root.design.getNLID())

    def _walk(self, node, key):
        for entry in self._found.get(key, ()):
            yield node, entry
        for inst, child in self._index.children.get(key, ()):
            if self._count(child):
                yield from self._walk(snl.instance_node(node, inst), child)


def _record(node, entry, kind: str) -> dict:
    obj, loc = entry[0], entry[1]
    out = {"kind": kind}
    if kind == "instance":
        model = obj.getModel()
        out.update(path=node.path + [snl.inst_segment(obj)], bit=None,
                   label=snl.friendly_label(obj), model=model.getName(),
                   is_leaf=model.isLeaf())
        statement = snl.source_statement(obj)
        if statement and statement[1] != loc:
            out["statement"] = SrcRange.from_loc(statement[1]).to_ref()
    else:
        out["kind"] = kind = "term" if type(obj).__name__.endswith("Term") else "net"
        out.update(path=node.path + [snl.object_segment(obj, kind)], bit=None,
                   label=snl.object_label(obj, kind), width=snl.obj_width(obj))
        if len(entry) > 2 and entry[2] and len(entry[2]) < snl.obj_width(obj):
            out["bits"] = sorted(entry[2])
    out["src"] = SrcRange.from_loc(loc).to_ref()
    return out


def find_source(session, root, file: str, line: int, end_line: int):
    """(relation, total, iterator of records) for the first of these there is.

    cell         instances written on the lines or made from them, keeping
                 those whose range fits the closest: a line's operators rather
                 than the registers of the always block around it
    statement    cells of a continuous assignment covering the lines
    module       instances of a module whose definition starts there
    assign       signals driven by plain assignments, which make no cell
    declaration  ports and nets declared there
    """
    index = _get_index()
    models = index.below(root.design)
    files = _select_files(session, file, index.files())
    search = _Search(index, models, files, line, end_line)
    for relation, find in (("cell", lambda: search.narrowest("cell")),
                           ("statement", lambda: search.narrowest("statement")),
                           ("module", search.modules),
                           ("assign", search.assigned),
                           ("declaration", lambda: search.narrowest("declaration"))):
        occurrences = _Occurrences(index, root, find())
        if occurrences.total:
            kind = "instance" if relation in ("cell", "statement", "module") else "signal"
            return relation, occurrences.total, (
                _record(node, entry, kind) for node, entry in occurrences)
    return None, 0, iter(())
