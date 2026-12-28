# SPDX-License-Identifier: Apache-2.0
"""Tool implementations. server.py registers these as MCP tools; tests call
them directly. Every list is paginated, every blob capped (CLAUDE.md rule)."""

from __future__ import annotations

import contextlib
import fnmatch
import io
import os
from collections import Counter, defaultdict
from typing import List, Optional, Union

from najaeda import naja

from . import cards as cards_mod
from . import cone as cone_mod
from . import connectivity
from . import loader
from . import snl, source_lookup, storage
from .errors import ResolveError, ScopeError
from .paging import clamp_limit, paginate
from .resolve import (MAX_ORIGINS, Resolved, describe, resolve_path,
                      source_origins, source_range, source_ref, validate_path)
from .session import SESSION
from .source_index import SrcRange, read_source_lines
from .runtime import serialized, design_mutation

MAX_SOURCE_LINES = 120
DEFAULT_SOURCE_CONTEXT = 3
QUERY_OUTPUT_CAP = 8000
# Declaration-aware get_source: how far above a net/term declaration to look for
# an inline enum/struct/typedef block whose members to pull in.
_DECL_MAX_UP = 20
_DECL_KEYWORDS = ("enum", "struct", "union", "typedef")


# -- lifecycle ----------------------------------------------------------------

def _summary(node: snl.InstNode) -> dict:
    return {
        "name": node.name,
        "model": node.model_name,
        "children": node.child_count(),
        "terms": sum(1 for _ in node.design.getTerms()),
        "nets": sum(1 for _ in node.design.getNets()),
    }


# Env opt-in: auto-load the warm intent layer on every load, so a deployment can
# enable get_intent without changing each load call (cf. NAJA_SCOPE_DISABLE_PYTHON).
_INTENT_ENV = "NAJA_SCOPE_INTENT"


def _auto_intent() -> bool:
    return os.environ.get(_INTENT_ENV, "").lower() in ("1", "true", "yes", "on")


def _attach_intent(out: dict, explicit: bool) -> dict:
    """Bring the warm intent layer up for a COLD load (snapshot) by
    re-elaborating from the persisted load_spec, and annotate `out`.

    `explicit` (intent=True passed by the caller) surfaces failures; the env
    opt-in is best-effort — a missing flist must not fail the load, only leave
    get_intent in its graceful "not loaded" state. (Warm SystemVerilog loads
    enable intent inline via keep_ast_link and do not use this path.)
    """
    if not (explicit or _auto_intent()):
        return out
    try:
        SESSION.load_intent()
        out["intent_loaded"] = SESSION.intent_available
    except ScopeError as e:
        if explicit:
            raise
        out["intent_loaded"] = False
        out["intent_note"] = e.message
    return out


@serialized
def status() -> dict:
    if not SESSION.has_top():
        return {"loaded": False}
    top = SESSION.require_top()
    out = {
        "loaded": True,
        "top": _summary(top),
        "loaded_files": SESSION.loaded_files[:20],
        # Intent layer (get_intent): warm-only, so report whether it is
        # live in this session and whether the inputs to (re)load it are known.
        "intent_loaded": SESSION.intent_available,
        "intent_loadable": bool(SESSION.load_spec.get("flist")
                                or SESSION.load_spec.get("files")),
    }
    return out


@serialized
def load_systemverilog(files: Optional[List[str]] = None,
                       flist: Optional[str] = None,
                       top: Optional[str] = None,
                       keep_assigns: bool = True,
                       intent: bool = False,
                       defines: Optional[List[str]] = None,
                       allow_unknown_designs: bool = False,
                       blackbox_multi_writer_memories: bool = False,
                       default_timescale: Optional[str] = None) -> dict:
    # Warm load: retain the slang AST link inline (keep_ast_link) when intent is
    # requested — no separate elaboration step. Off by default (the Compilation
    # is GB-class on large designs).
    want = bool(intent or _auto_intent())
    top_instance = SESSION.load_systemverilog(files or [], flist=flist,
                                              top=top,
                                              keep_assigns=keep_assigns,
                                              keep_ast_link=want,
                                              defines=defines,
                                              allow_unknown_designs=allow_unknown_designs,
                                              blackbox_multi_writer_memories=blackbox_multi_writer_memories,
                                              default_timescale=default_timescale)
    out = {"top": _summary(top_instance)}
    if want:
        out["intent_loaded"] = SESSION.intent_available
        if intent and not SESSION.intent_available:
            out["intent_note"] = ("intent requested but the live AST link is "
                                   "unavailable in this naja build.")
    return out


@serialized
def load_intent(flist: Optional[str] = None, files: Optional[List[str]] = None,
                top: Optional[str] = None, env: Optional[dict] = None) -> dict:
    """Make the warm intent layer available (naja's in-engine SNL↔slang link).
    A no-op if a load already retained it; otherwise re-elaborates WITH the link
    from the inputs captured at SNL load (or the flist/top passed here). A cold
    snapshot does not carry them, so they must be supplied there."""
    SESSION.require_top()
    SESSION.load_intent(flist=flist, files=files, top=top, env=env)
    return {"intent_loaded": SESSION.intent_available}


@serialized
def load_verilog(files: List[str], keep_assigns: bool = True,
                 allow_unknown_designs: bool = False,
                 yosys_source_attributes: bool = False) -> dict:
    top_instance = SESSION.load_verilog(
        files, keep_assigns=keep_assigns,
        allow_unknown_designs=allow_unknown_designs,
        yosys_source_attributes=yosys_source_attributes)
    return {"top": _summary(top_instance)}


@serialized
def load_vhdl(file: Union[str, List[str]], top: Optional[str] = None,
              intent: bool = False, library: Optional[str] = None) -> dict:
    """Load one VHDL file, or a batch in any order, with najaeda's beta frontend."""
    want = bool(intent or _auto_intent())
    node = SESSION.load_vhdl(file, top=top, keep_ast_link=want, library=library)
    out = {"top": _summary(node) if node is not None else None,
           "language": "vhdl", "beta": True,
           "intent_loaded": SESSION.intent_available}
    if node is None:
        out["note"] = ("Source retained without elaborating a top; package-only "
                       "files and entities with required generics can do this. "
                       "Load the dependent top file next.")
    return out


@design_mutation
def load_liberty(files: List[str]) -> dict:
    loader.load_liberty(files)
    return {"ok": True}


@design_mutation
def load_primitives(name: Optional[str] = None,
                    file: Optional[str] = None) -> dict:
    if name:
        loader.load_primitives(name)
    elif file:
        loader.load_primitives_from_file(file)
    else:
        raise ScopeError("Provide 'name' (xilinx|yosys) or 'file'.")
    return {"ok": True}


@serialized
def save_snapshot(directory: str) -> dict:
    return SESSION.save_snapshot(directory)


@serialized
def load_snapshot(directory: str, intent: bool = False) -> dict:
    top_instance = SESSION.load_snapshot(directory)
    # intent re-elaborates from the flist persisted in the snapshot sidecar
    # (the Compilation itself never serializes — see intent.py).
    return _attach_intent({"top": _summary(top_instance)}, explicit=intent)


@serialized
def reset_universe() -> dict:
    SESSION.reset()
    return {"ok": True}


# -- navigation ----------------------------------------------------------------

@serialized
def resolve(path: List[str], kind: Optional[str] = None,
            limit: Optional[int] = None, bit: int | str | None = None) -> dict:
    limit = clamp_limit(limit, default=20)
    matches = resolve_path(SESSION, path, kind=kind, bit=bit)
    described = [describe(m, SESSION) for m in matches[:limit]]
    return {"matches": described,
            "truncated": len(matches) > limit}


def _instance_match(node, source_model):
    names = [inst.getName() for inst in node.snlpath.getInstances()]
    # Kepler resolves by literal name, with slash and backslash escaped.
    boundary_path = ("/".join(name.replace("\\", "\\\\").replace("/", "\\/")
                              for name in names) if all(names) else None)
    parameters = {param.getName(): param.getValue()
                  for param in node.design.getParameters()}
    parameters.update((param.getName(), param.getValue())
                      for param in node.snl_instance.getInstParameters())
    return {
        "kind": "instance", "path": node.path, "bit": None,
        "model": node.model_name, "source_model": source_model(node.design),
        "parameters": parameters, "is_leaf": node.is_leaf(),
        "id_path": list(node.snlpath.getInstanceIDs()), "boundary_path": boundary_path,
        "label": snl.friendly_label(node.snl_instance),
    }


@serialized
def find(pattern: Optional[List[str]] = None, kind: str = "any",
         limit: Optional[int] = None, cursor: Optional[str] = None, *,
         model_pattern: Optional[str] = None, exact_model: bool = False,
         scope: Optional[List[str]] = None, leaf: Optional[bool] = None) -> dict:
    """Find objects by path glob or instances by model glob.

    Example: find(model_pattern="tc_sram_wrapper", scope=["i_cva6"]).
    """
    if kind not in ("instance", "net", "port", "module", "any"):
        raise ScopeError("kind must be instance|net|port|module|any.")
    instance_filter = model_pattern is not None or scope is not None or leaf is not None
    if instance_filter:
        if kind not in ("any", "instance"):
            raise ScopeError("model_pattern, scope, and leaf require instance search.")
        kind = "instance"
    if exact_model and model_pattern is None:
        raise ScopeError("exact_model requires model_pattern.")
    if model_pattern is not None and (not isinstance(model_pattern, str) or not model_pattern):
        raise ScopeError("model_pattern must be a non-empty glob string.")
    if pattern is None and not instance_filter and kind != "instance":
        raise ScopeError("Provide a path pattern or select instance search.")
    pattern = ["**"] if pattern is None else validate_path(pattern)
    root = (SESSION.require_top() if scope is None else
            resolve_path(SESSION, scope, kind="instance")[0].obj)

    def match_elements(names, pats):
        if not pats:
            return not names
        if pats[0] == "**":
            return match_elements(names, pats[1:]) or bool(names) and match_elements(names[1:], pats)
        return bool(names) and fnmatch.fnmatchcase(names[0], pats[0]) and match_elements(names[1:], pats[1:])

    def matches_name(path):
        # Patterns may include the top level or start directly beneath it.
        return match_elements(path, pattern) or match_elements(path[1:], pattern)

    def matches_model(child):
        if model_pattern is None:
            return True
        name = child.model_name if exact_model else source_model(child.design)
        return fnmatch.fnmatchcase(name, model_pattern)

    source_names = {}

    def source_model(design):
        key = design.getNLID()
        if key not in source_names:
            source_names[key] = snl.source_model_name(design)
        return source_names[key]

    def walk():
        if kind in ("module", "any"):
            for design in snl.iter_designs():
                name = design.getName()
                if match_elements([name], pattern):
                    yield {"kind": "module", "name": name}
        stack = [root]
        while stack:
            node = stack.pop()
            path = node.path
            if kind in ("net", "any"):
                for net in node.design.getNets():
                    n = snl.object_segment(net, "net")
                    p = path + [n]
                    if matches_name(p):
                        yield {"kind": "net", "path": p, "bit": None,
                               "width": snl.obj_width(net), "net_id": net.getID(),
                               "label": snl.object_label(net, "net")}
            if kind in ("port", "any"):
                for term in node.design.getTerms():
                    n = snl.object_segment(term, "term")
                    p = path + [n]
                    if matches_name(p):
                        yield {"kind": "term", "path": p, "bit": None,
                               "dir": snl.direction_str(term.getDirection()), "term_id": term.getID(),
                               "label": snl.object_label(term, "term")}
            children = []
            for child in snl.child_nodes(node):
                if (kind in ("instance", "any") and matches_model(child)
                        and matches_name(child.names)
                        and (leaf is None or child.is_leaf() == leaf)):
                    yield child
                # Primitive pins and nets are addressable too.
                children.append(child)
            stack.extend(reversed(children))

    matches = walk()
    totals = {}
    if kind == "instance":
        matches = sorted(matches, key=lambda node: node.names)
        totals["total"] = len(matches)
    page, envelope = paginate(matches, limit=clamp_limit(limit, default=20),
                               cursor=cursor)
    page = [_instance_match(item, source_model) if isinstance(item, snl.InstNode)
            else item for item in page]
    out = {"pattern": pattern, "kind": kind, "matches": page, **totals, **envelope}
    if not page and cursor is None and not instance_filter and SESSION.intent_available:
        hint = SESSION.intent.search_hint(pattern[-1]) if pattern else None
        if hint:
            out["hint"] = hint
    return out


@serialized
def get_model_inventory(path: Optional[List[str]] = None, limit: Optional[int] = None,
                        cursor: Optional[str] = None) -> dict:
    """Count descendant instances by source model and elaborated variant.

    Example: get_model_inventory(path=["i_cva6"], limit=20).
    """
    root = (SESSION.require_top() if path is None else
            resolve_path(SESSION, path, kind="instance")[0].obj)
    # Count direct child models once per parent model. Propagate occurrence
    # counts in reverse postorder, with every parent visited before its children.
    designs = {}
    children = {}
    postorder = []

    def visit(design):
        key = design.getNLID()
        if key not in designs:
            designs[key] = design
            children[key] = Counter(visit(inst.getModel()) for inst in design.getInstances())
            postorder.append(key)
        return key

    root_key = visit(root.design)
    counts = Counter({root_key: 1})
    for key in reversed(postorder):
        for child, count in children[key].items():
            counts[child] += counts[key] * count
    counts[root_key] -= 1

    groups = defaultdict(Counter)
    for key, count in counts.items():
        if count:
            design = designs[key]
            groups[snl.source_model_name(design)][design.getName()] += count
    page, envelope = paginate(sorted(groups), limit=clamp_limit(limit, default=20),
                              cursor=cursor)
    return {
        "path": root.path, "total_models": len(groups),
        "total_instances": sum(counts.values()),
        "models": [
            {"source_model": name, "instance_count": sum(groups[name].values()),
             "variants": [{"model": variant, "instance_count": count}
                          for variant, count in sorted(groups[name].items())]}
            for name in page
        ],
        **envelope,
    }


@serialized
def get_hierarchy(path: Optional[List[str]] = None, depth: int = 1,
                  limit: Optional[int] = None,
                  cursor: Optional[str] = None) -> dict:
    depth = max(1, min(depth, 5))
    limit = clamp_limit(limit, default=20, maximum=100)
    if path is not None:
        matches = resolve_path(SESSION, path, kind="instance")
        root = matches[0]
    else:
        top = SESSION.require_top()
        root = Resolved("instance", top, top.path, top)

    def node(resolved: Resolved, level: int) -> dict:
        inst = resolved.obj
        out = {"name": inst.name, "model": inst.model_name, "path": resolved.path, "bit": None, "kind": "instance",
               "label": inst.name if inst.is_top else snl.friendly_label(inst.snl_instance)}
        src = source_ref(resolved, SESSION)
        if src:
            out["src"] = src
        if inst.is_leaf():
            out["leaf"] = True
            return out
        total = inst.child_count()
        out["children_total"] = total
        if level >= depth:
            return out
        # Enumerate only the non-assign children (real submodules + leaf
        # primitives); `assign` glue — the overwhelming majority on a lowered
        # top — is summarized as a count, never dumped. leaf/non-leaf stays a
        # separate axis: each child carries its own `leaf` flag so the agent can
        # tell the 10 submodules from the leaf primitives.
        na = list(snl.non_assign_child_nodes(inst))
        out["assign_count"] = total - len(na)
        out["non_assign_total"] = len(na)
        # Pagination cursor only at the root (unambiguous there); deeper levels
        # fall back to a truncation count.
        page, envelope = paginate(na, limit=limit,
                                  cursor=cursor if level == 0 else None)
        children = [node(Resolved("instance", c, c.path, inst), level + 1)
                    for c in page]
        out["children"] = children
        if level == 0:
            out["next_cursor"] = envelope["next_cursor"]
            out["has_more"] = envelope["has_more"]
        elif envelope["has_more"]:
            out["children_truncated"] = len(na) - len(children)
        return out

    return {"root": node(root, 0), "depth": depth}


# -- connectivity ---------------------------------------------------------------

def _resolve_signal(path, bit, kind) -> Resolved:
    if kind not in (None, "term", "net"):
        raise ScopeError("kind must be 'term' or 'net'.")
    if kind is not None:
        return resolve_path(SESSION, path, kind=kind, bit=bit)[0]
    for candidate in ("term", "net"):
        try:
            return resolve_path(SESSION, path, kind=candidate, bit=bit)[0]
        except ResolveError:
            continue
    return resolve_path(SESSION, path, bit=bit)[0]


@serialized
def get_drivers(path: List[str], limit: Optional[int] = None, bit: int | str | None = None,
                kind: Optional[str] = None) -> dict:
    """Return upstream endpoints and per-bit seed diagnostics."""
    resolved = _resolve_signal(path, bit, kind)
    return connectivity.endpoints(resolved, SESSION, "drivers",
                                  clamp_limit(limit, default=20))


@serialized
def get_loads(path: List[str], limit: Optional[int] = None, bit: int | str | None = None,
              kind: Optional[str] = None) -> dict:
    """Return downstream endpoints and per-bit seed diagnostics."""
    resolved = _resolve_signal(path, bit, kind)
    return connectivity.endpoints(resolved, SESSION, "loads",
                                  clamp_limit(limit, default=20))


@serialized
def trace_cone(path: List[str], direction: str,
               max_frontier: int = cone_mod.DEFAULT_MAX_FRONTIER, bit: int | str | None = None,
               kind: Optional[str] = None, attribute_bits: bool = False) -> dict:
    """Trace a combinational cone from an index, inclusive range, or packed member.

    With attribute_bits, frontier rows list reaching seed bits and
    bit_attribution indexes those rows and their pins from each seed bit.
    """
    resolved = _resolve_signal(path, bit, kind)
    return cone_mod.trace_cone(resolved, SESSION, direction,
                               max_frontier=max_frontier, attribute_bits=attribute_bits)


# -- source -----------------------------------------------------------------------

@serialized
def get_source(path: List[str], context_lines: int = DEFAULT_SOURCE_CONTEXT,
               origin: Optional[int] = None, bit: int | str | None = None) -> dict:
    context_lines = max(0, min(context_lines, 20))
    matches = resolve_path(SESSION, path, bit=bit)
    resolved = matches[0]
    rng = source_range(resolved)
    origins = source_origins(resolved)[:MAX_ORIGINS]
    extra = resolved.selection()
    if origins:
        extra["origins"] = [r.to_ref() for r in origins]
    statement = None
    if resolved.kind == "instance" and not resolved.obj.is_top:
        found = snl.source_statement(resolved.obj.snl_instance)
        if found:
            statement = SrcRange.from_loc(found[1])
            extra["statement"] = {"kind": found[0], "src": statement.to_ref()}
    if origin is not None:
        if not 0 <= origin < len(origins):
            return {"object": resolved.path, "path": resolved.path,
                    "kind": resolved.kind, **extra,
                    "error": f"No source origin #{origin} for this object "
                             f"({len(origins)} known)."}
        rng = origins[origin]
        extra["origin"] = origin
    if rng is None:
        return {
            "object": resolved.path, "path": resolved.path,
            "kind": resolved.kind, **extra,
            "error": "No source range known for this object.",
            "hint": ("Source ranges come from SystemVerilog, VHDL and "
                     "Verilog netlist loading; synthesized anonymous "
                     "objects may have none."),
        }
    file_path = SESSION.find_source_file(rng.file)
    if file_path is None:
        return {"object": resolved.path, "path": resolved.path,
                "kind": resolved.kind, "src": rng.to_ref(), **extra,
                "error": f"Source file not found: {rng.file}"}
    lines = read_source_lines(file_path)
    start = max(1, rng.line - context_lines)
    end = min(len(lines), rng.end_line + context_lines)
    # A cell's range is often one operator of a longer assignment: show it all.
    if statement and origin is None and statement.file == rng.file:
        start = max(1, min(start, statement.line))
        end = min(len(lines), max(end, statement.end_line))
    # Declaration-aware upward window: a net/term source range is a *declaration*
    # (e.g. `} state_q, state_d;`). When an inline `enum`/`struct`/`typedef` block
    # opens just above it, pull that block in so its members (FSM state names,
    # etc.) are visible in one call. Stops at a blank line, and does nothing when
    # the type is referenced (e.g. a package typedef `riscv::priv_lvl_t x;`) with
    # no block above — exactly the case that needs the intent layer.
    if resolved.kind in ("net", "term") and origin is None:
        lo = max(1, rng.line - _DECL_MAX_UP)
        probe = rng.line
        while probe > lo:
            probe -= 1
            stripped = lines[probe - 1].strip()
            if not stripped:
                break
            if any(stripped.startswith(kw) or f" {kw} " in stripped
                   for kw in _DECL_KEYWORDS):
                start = min(start, probe)
                break
    selected = lines[start - 1:end]
    truncated = False
    if len(selected) > MAX_SOURCE_LINES:
        head = selected[:MAX_SOURCE_LINES // 2]
        tail = selected[-MAX_SOURCE_LINES // 2:]
        omitted = len(selected) - len(head) - len(tail)
        selected = head + [f"... ({omitted} lines omitted) ...\n"] + tail
        truncated = True
    return {
        "object": resolved.path, "path": resolved.path,
        "kind": resolved.kind,
        "file": file_path,
        "start": start,
        "end": end,
        "src": rng.to_ref(),
        **extra,
        "text": "".join(selected),
        "truncated": truncated,
    }


@serialized
def find_source(file: str, line: int, end_line: Optional[int] = None,
                scope: Optional[List[str]] = None, limit: Optional[int] = None,
                cursor: Optional[str] = None) -> dict:
    """Find what source lines became in the design; the reverse of get_source.

    Example: find_source("uart.sv", 42, end_line=45, scope=["top", "u_uart"]).
    """
    if not isinstance(file, str) or not file:
        raise ScopeError("file must be a non-empty source path.")
    end_line = line if end_line is None else end_line
    if type(line) is not int or type(end_line) is not int or not 1 <= line <= end_line:
        raise ScopeError("Lines are 1-based integers, with line <= end_line.")
    root = (SESSION.require_top() if scope is None else
            resolve_path(SESSION, scope, kind="instance")[0].obj)
    relation, total, records = source_lookup.find_source(SESSION, root, file, line, end_line)
    page, envelope = paginate(records, limit=clamp_limit(limit, default=20), cursor=cursor)
    out = {"file": file, "line": line, "end_line": end_line, "relation": relation,
           "total": total, "matches": page, **envelope}
    if relation is None:
        out["note"] = ("The searched design has objects from this file, but none from "
                       "these lines: the logic may be optimized away, inactive in this "
                       "configuration, or the lines hold no elaborated construct. "
                       "The top module itself has no instance.")
    return out


# -- summaries ---------------------------------------------------------------------

@serialized
def get_module_card(module: str) -> dict:
    return cards_mod.module_card(SESSION, module)


@serialized
def get_content_hash(module: Optional[str] = None) -> dict:
    """Hash a model's live elaborated content, including descendant models.

    This is an explicit query because hashing a large hierarchy can be costly.
    Names and IDs participate; primitive definitions and source metadata do
    not. Compare only hashes with the same format version, and track the engine
    separately when primitive semantics matter. This is not HDL equivalence.
    """
    top = SESSION.require_top()
    design = cards_mod.find_design(module) if module is not None else top.design
    return {
        "module": design.getName(),
        "content_hash": design.getContentHash(),
        "algorithm": "sha256",
        "format_version": naja.getContentHashVersion(),
        "naja_git_hash": naja.getGitHash(),
    }


def _model_label(name: str) -> str:
    return name or "(unnamed)"


def _safe_seq(model) -> bool:
    try:
        return bool(model.isSequential())
    except Exception:
        return False


def _collect_model_stats(design, memo: dict, sequential_models: dict) -> dict:
    """Hierarchical stats memoized per model. Deliberately avoids
    najaeda.stats: its is_basic_primitive crashes the process on multi-output
    primitives like naja_fa."""
    model_id = storage.model_key(design)
    if model_id in memo:
        return memo[model_id]
    entry = {
        "model": _model_label(design.getName()),
        "assigns": 0,
        "leaf_by_model": {},
        "children_by_model": {},
        "flat_leaves": 0,
        "flat_sequential": 0,
        **{"flat_" + field: 0 for field in storage.COUNT_FIELDS},
    }
    memo[model_id] = entry
    for child in design.getInstances():
        model = child.getModel()
        if model.isAssign():
            entry["assigns"] += 1
        elif model.isLeaf():
            name = _model_label(model.getName())
            entry["leaf_by_model"][name] = (
                entry["leaf_by_model"].get(name, 0) + 1)
            entry["flat_leaves"] += 1
            counts = storage.empty_counts()
            storage.add_instance(counts, child, sequential_models)
            for field, value in counts.items():
                entry["flat_" + field] += value
            if _safe_seq(model):
                entry["flat_sequential"] += 1
        else:
            sub = _collect_model_stats(model, memo, sequential_models)
            name = _model_label(model.getName())
            entry["children_by_model"][name] = (
                entry["children_by_model"].get(name, 0) + 1)
            entry["flat_leaves"] += sub["flat_leaves"]
            entry["flat_sequential"] += sub["flat_sequential"]
            for field in storage.COUNT_FIELDS:
                entry["flat_" + field] += sub["flat_" + field]
    return entry


@serialized
def get_stats(path: Optional[List[str]] = None, limit: Optional[int] = None,
              cursor: Optional[str] = None) -> dict:
    """Summary totals; pass limit or cursor to include per-model details."""
    summary_only = limit is None and cursor is None
    if path is not None:
        matches = resolve_path(SESSION, path, kind="instance")
        design = matches[0].obj.design
    else:
        design = SESSION.require_top().design
    memo: dict = {}
    root = _collect_model_stats(design, memo, {})
    models = sorted(memo.values(), key=lambda m: -m["flat_leaves"])
    for m in models:
        m["leaf_by_model"] = dict(sorted(
            m["leaf_by_model"].items(), key=lambda kv: -kv[1])[:12])
    if summary_only:
        page = []
        envelope = {"count": 0, "has_more": bool(models),
                    "next_cursor": "0" if models else None}
    else:
        page, envelope = paginate(models, limit=clamp_limit(limit, default=25),
                                   cursor=cursor)
    return {
        "root_model": root["model"],
        "flat_leaves": root["flat_leaves"],
        "flat_sequential": root["flat_sequential"],
        **{"flat_" + field: root["flat_" + field] for field in storage.COUNT_FIELDS},
        "models": page,
        "total_models": len(models),
        **envelope,
    }


# -- intent layer -----------------------------------------------------------

@serialized
def get_intent(ref: List[str], want: str = "auto", bit: int | str | None = None) -> dict:
    """Query the living-intent layer for source-level facts erased by lowering.

    Warm-only (the slang Compilation never serializes): if the intent layer is not
    loaded, this degrades gracefully — the structural source range is still
    available via get_source.
    """
    from .resolve import validate_path
    validate_path(ref)
    if not ref:
        ref = SESSION.require_top().path
    resolved = None
    try:
        # Intent describes the declaration; validate any select first.
        resolved = resolve_path(SESSION, ref, bit=bit)[0]
    except ScopeError:
        if bit is not None:
            raise
    if not SESSION.intent_available:
        return {"intent_loaded": False,
                "note": ("intent layer not loaded; source range is available "
                         "via get_source. Load a warm RTL session with the "
                         "AST link (load_systemverilog/load_vhdl intent=True, "
                         "NAJA_SCOPE_INTENT=1, or load_intent).")}
    ip = SESSION.intent

    def result(record):
        if resolved is None:
            return record  # package, module name or parameter declaration
        return {**record, "path": resolved.path, **resolved.selection(), "kind": resolved.kind}

    if resolved is not None and ref[-1] != resolved.path[-1]:
        ref = ref[:-1] + [resolved.path[-1]]
    try:
        if want == "auto":
            return result(ip.describe(ref))
        if want == "type":
            return result({"intent": "type", **ip.get_type(ref)})
        if want in ("fsm_states", "enum"):
            return result({"intent": "fsm_states", **ip.get_fsm_states(ref)})
        if want == "parameters":
            rec = ip.get_parameters(ref)
            return result({"intent": "parameter" if "name" in rec else "parameters", **rec})
        raise ScopeError(
            f"unknown want={want!r}; use auto|type|fsm_states|parameters")
    except ScopeError as e:
        return e.to_dict()


# -- escape hatch ---------------------------------------------------------------------

def python_enabled() -> bool:
    """Whether the query_python escape hatch is turned on (opt-in).

    Off by default: it is unsandboxed eval/exec in the server process, which is
    a code-execution surface on every install — including `--transport
    streamable-http`, where it is reachable over a socket. Operators who want it
    set NAJA_SCOPE_ENABLE_PYTHON."""
    return bool(os.environ.get("NAJA_SCOPE_ENABLE_PYTHON"))


@design_mutation
def query_python(code: str) -> dict:
    """Run najaeda/naja query code against the live session (prep hook 3).
    Read-only by convention; output capped."""
    if not python_enabled():
        raise ScopeError("query_python is disabled by default; set "
                         "NAJA_SCOPE_ENABLE_PYTHON to enable it.")
    SESSION.require_top()
    buf = io.StringIO()
    # Raw-only escape hatch: `naja` (PySNL bindings), `snl` (naja-scope's raw
    # helper layer: InstNode, top_node, iter_designs, equipotentials), and the
    # live session. No high-level najaeda.netlist here.
    env = {"naja": naja, "snl": snl, "session": SESSION,
           "top": snl.top_node()}
    result_repr = None
    with contextlib.redirect_stdout(buf):
        try:
            try:
                result_repr = repr(eval(code, env))
            except SyntaxError:
                exec(code, env)
        except Exception as e:  # report, don't crash the server
            return {"error": f"{type(e).__name__}: {e}",
                    "stdout": _cap(buf.getvalue())}
    out = {"stdout": _cap(buf.getvalue())}
    if result_repr is not None:
        out["result"] = _cap(result_repr)
    return out


def _cap(text: str) -> str:
    if len(text) <= QUERY_OUTPUT_CAP:
        return text
    return (text[:QUERY_OUTPUT_CAP]
            + f"\n... (truncated, {len(text) - QUERY_OUTPUT_CAP} chars omitted)")


# Imported lazily so a normal installation needs no viewer dependencies.
@serialized
def open_schematic(path: Optional[List[str]] = None, view_options: Optional[dict] = None) -> dict:
    from .schematic import open_schematic as open_view
    return open_view(path, view_options)


@serialized
def show_schematic_net(path: List[str], trace: bool = False, add: bool = True,
                       color: Optional[str] = None, bit: int | str | None = None) -> dict:
    from .schematic import show_schematic_net as show_net
    return show_net(path, trace, add, color, bit=bit)


@serialized
def export_schematic(file: str, instances: Optional[List[List[str]]] = None,
                     nets: Optional[List[dict]] = None, traces: Optional[List[dict]] = None,
                     view_options: Optional[dict] = None, scale: float = 1.0,
                     trace_per_bit: bool = False) -> dict:
    from .schematic import export_schematic as export
    return export(file, instances, nets, traces, view_options, scale, trace_per_bit)


@serialized
def annotate_schematic(items: List[dict]) -> dict:
    from .schematic import annotate_schematic as annotate
    return annotate(items)


@serialized
def get_schematic_selection() -> dict:
    from .schematic import get_schematic_selection as selection
    return selection()
