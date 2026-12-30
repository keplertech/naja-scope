#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""naja-scope MCP server: navigate elaborated HDL designs (VHDL in beta).

Thin registration layer over naja_scope.api — keep docstrings tight, they are
the tool schemas agents pay tokens for on every session."""

from __future__ import annotations

import functools
import json
import os
import sys
from typing import Annotated, Any, Callable, Dict, List, Literal, Optional, Union

# Allow using a local najaeda checkout without installing it.
_najaeda_src = os.getenv("NAJAEDA_SRC")
if _najaeda_src:
    sys.path.insert(0, _najaeda_src)

from mcp.server.fastmcp import FastMCP
from mcp.types import TextContent, ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from . import api
from .errors import ScopeError


class CompactFastMCP(FastMCP):
    """Keep dict tool output structured, with compact JSON for text clients."""

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        result = await super().call_tool(name, arguments)
        # FastMCP returns (content, structured_content) for our dict tools.
        # Replace only the text rendering, preserving schemas and validation.
        if isinstance(result, tuple):
            _, structured = result
            return ([TextContent(type="text", text=json.dumps(
                structured, ensure_ascii=False, separators=(",", ":")))],
                    structured)
        return result


# Sent to every client at initialize; keep it within 900 characters.
INSTRUCTIONS = (
    "Answers structural questions about an elaborated SystemVerilog, VHDL (beta) "
    "or gate-level Verilog design: hierarchy, drivers, loads, fan-in/fan-out "
    "cones, instance counts, elaborated parameters, and the source lines behind "
    "an object. Use it when the answer depends on elaboration or crosses module "
    "boundaries. Use text search for comments, macros or a string in one file.\n"
    "Start with status; if no design is loaded, call load_systemverilog, "
    "load_vhdl, load_snapshot, or load_verilog (after load_liberty or "
    "load_primitives). Use find when you do not know the exact path. Paths are "
    'lists of names, for example ["top","u_core","clk"].\n'
    "Designs are not edited here: use the najaeda Python package for edits. To "
    "show a result to a person, use export_schematic (needs "
    "naja-scope[schematic])."
)

mcp = CompactFastMCP("naja-scope", instructions=INSTRUCTIONS)


# MCP annotations complement the descriptions with machine-readable safety
# hints. "Read only" refers to the design and filesystem; query tools may still
# populate ordinary in-process caches.
READ_ONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
SESSION_MUTATION = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=False,
)
SESSION_REPLACEMENT = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=False,
)
FILESYSTEM_WRITE = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=True,
    openWorldHint=False,
)
SESSION_RESET = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=True,
    openWorldHint=False,
)
ARBITRARY_PYTHON = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=True,
)


def _tool(*, annotations: ToolAnnotations) -> Callable:
    """Register fn as an MCP tool; ScopeErrors become structured responses."""
    # Keep registered return annotations parameterized (Dict[str, Any]):
    # FastMCP treats a bare dict annotation as unstructured text only.

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs) -> Dict[str, Any]:
            try:
                return fn(*args, **kwargs)
            except ScopeError as e:
                return e.to_dict()

        return mcp.tool(annotations=annotations)(wrapper)

    return decorator


SignalBit = Annotated[
    Optional[Union[int, str]],
    Field(description="Bit index or inclusive range such as '7:4'. With a packed member "
                      "suffix on the final path element, indices are LSB-relative to that member."),
]


class SignalTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: List[str]
    bit: SignalBit = None


class AnnotationTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: List[str]
    bit: Optional[int] = None
    kind: Literal["instance", "term"] = "instance"
    severity: Literal["info", "warning", "error"] = "info"
    message: str = ""


@_tool(annotations=SESSION_MUTATION)
def open_schematic(
    path: Annotated[Optional[List[str]], Field(description="Instance path to focus; omit for the top.")] = None,
    view_options: Annotated[Optional[dict], Field(description="Drawing options: instance_label (name/model/both), sink_rows, max_sinks (0 = all), group_by (model/hierarchy/role/pin), convergence_outline, group_expressions (true draws the operators of one RTL expression as a single box).")] = None,
) -> Dict[str, Any]:
    """Serve an interactive browser schematic of the current design. Returns a
    local URL to open on the MCP server's machine; requires the schematic extra.
    Uses the loaded design and supports anonymous #id instances."""
    return api.open_schematic(path, view_options)


@_tool(annotations=SESSION_MUTATION)
def show_schematic_net(
    path: Annotated[List[str], Field(description="Pin/port path, with an optional packed member suffix or final #<term_id>. For a named bus, omit bit to draw the whole bus.")],
    trace: Annotated[bool, Field(description="Draw the combinational fan-in cone back to flops, ports and blackboxes.")] = False,
    add: Annotated[bool, Field(description="Add to existing traces; false clears the drawing first.")] = True,
    color: Annotated[Optional[str], Field(description="Optional trace color, #rrggbb.")] = None,
    bit: SignalBit = None,
) -> Dict[str, Any]:
    """Draw a pin's net or fan-in cone in the browser schematic. Returns a
    local viewer URL. Uses the current design; supports anonymous #id paths."""
    return api.show_schematic_net(path, trace, add, color, bit=bit)


@_tool(annotations=FILESYSTEM_WRITE)
def export_schematic(
    file: Annotated[str, Field(description="Local destination .svg or .png file; existing file may be overwritten.")],
    instances: Annotated[Optional[List[List[str]]], Field(description="Scope instance paths to draw as boxes; excludes the top.")] = None,
    nets: Annotated[Optional[List[SignalTarget]], Field(description="Pin/port paths for net traces, with optional bit index, range or packed member suffix.")] = None,
    traces: Annotated[Optional[List[SignalTarget]], Field(description="Pin/port paths for fan-in cones, with optional bit index, range or packed member suffix.")] = None,
    view_options: Annotated[Optional[dict], Field(description="Drawing options as open_schematic; also title, caption, legend, hide_ui_glyphs for exports.")] = None,
    scale: Annotated[float, Field(description="PNG pixels per SVG pixel (0 < scale <= 64); ignored for SVG.")] = 1.0,
    trace_per_bit: Annotated[bool, Field(description="Give each bit of a multi-bit fan-in trace its own color.")] = False,
) -> Dict[str, Any]:
    """Export a fresh schematic from the loaded design without a browser.
    Supply 1–200 instances and selected signal bits in total. Returns file, format and byte size, without
    embedding image data. Browser annotations and traces are independent."""
    return api.export_schematic(file, instances,
                                [n.model_dump() for n in nets] if nets is not None else None,
                                [t.model_dump() for t in traces] if traces is not None else None,
                                view_options, scale, trace_per_bit)


@_tool(annotations=SESSION_MUTATION)
def annotate_schematic(
    items: Annotated[List[AnnotationTarget], Field(description="Up to 200 annotations: path (scope path), kind (instance or term), severity (info, warning, error), message (up to 2000 characters). Optional bit selects one bus bit; [] clears overlays.")],
) -> Dict[str, Any]:
    """Replace schematic annotations on instances or pins/ports. Returns the
    local viewer URL and count. Annotations clear when the design changes."""
    return api.annotate_schematic([item.model_dump() for item in items])


@_tool(annotations=READ_ONLY)
def get_schematic_selection() -> Dict[str, Any]:
    """Return the last browser-selected instance as a naja-scope path, or null.
    Use the returned path with module-card, source, or hierarchy tools."""
    return api.get_schematic_selection()


@_tool(annotations=READ_ONLY)
def status() -> Dict[str, Any]:
    """Inspect the current in-memory session without changing it. Use this
    before design queries to confirm a design is loaded and whether get_intent
    is live (`intent_loaded`) or can be reloaded (`intent_loadable`). Returns
    `loaded` and, when available, the top summary and loaded source files."""
    return api.status()


@_tool(annotations=SESSION_MUTATION)
def load_systemverilog(
    files: Annotated[
        Optional[List[str]],
        Field(description="Local SystemVerilog source file paths; optional "
                          "when flist is provided."),
    ] = None,
    flist: Annotated[
        Optional[str],
        Field(description="Path to a simulator-style file list; optional "
                          "when files are provided."),
    ] = None,
    top: Annotated[
        Optional[str],
        Field(description="Top module name; omit to use najaeda's inferred top."),
    ] = None,
    keep_assigns: Annotated[
        bool,
        Field(description="Preserve continuous assignments as explicit lowered objects."),
    ] = True,
    intent: Annotated[
        bool,
        Field(description="Retain the live SNL-to-slang link required by "
                          "get_intent; uses more memory."),
    ] = False,
    defines: Annotated[
        Optional[List[str]],
        Field(description='Preprocessor definitions as "NAME" or "NAME=VALUE" entries.'),
    ] = None,
    allow_unknown_designs: Annotated[
        bool,
        Field(description="Black-box unresolved module definitions instead "
                          "of failing elaboration."),
    ] = False,
    blackbox_multi_writer_memories: Annotated[
        bool,
        Field(description="Black-box whole modules whose memories have "
                          "unsupported multiple writers instead of failing."),
    ] = False,
    default_timescale: Annotated[
        Optional[str],
        Field(description="Fallback time scale for modules without an explicit "
                          "time unit, e.g. 1ns/1ps; omit to use the frontend default."),
    ] = None,
) -> Dict[str, Any]:
    """Elaborate local SystemVerilog sources into the active design session.
    Use this for SystemVerilog RTL; use load_vhdl for VHDL (beta), or
    load_verilog with load_liberty/load_primitives for a
    structural gate netlist. Requires at least `files` or `flist` and changes
    the in-memory design session: a design already loaded is replaced (no
    reset_universe needed), and kept if a source file is missing.
    Anonymous lowered objects are addressable by #<id>. defines are
    preprocessor -D entries ("NAME" or "NAME=VALUE"). allow_unknown_designs=True
    blackboxes any module still undefined instead of failing (e.g. undelivered
    hard macros in a partly-open-source design). blackbox_multi_writer_memories
    does the same for modules whose multi-writer memories naja cannot infer.
    intent=True retains naja's in-engine SNL↔slang link for get_intent."""
    return api.load_systemverilog(files, flist, top, keep_assigns, intent,
                                  defines, allow_unknown_designs,
                                  blackbox_multi_writer_memories,
                                  default_timescale)


@_tool(annotations=SESSION_MUTATION)
def load_verilog(
    files: Annotated[
        List[str],
        Field(description="One or more local structural Verilog netlist paths."),
    ],
    keep_assigns: Annotated[
        bool,
        Field(description="Preserve continuous assignments as explicit objects."),
    ] = True,
    allow_unknown_designs: Annotated[
        bool,
        Field(description="Black-box unresolved cell/module definitions instead of failing."),
    ] = False,
    yosys_source_attributes: Annotated[
        bool,
        Field(description="Decode Yosys `(* src = ... *)` attributes into "
                          "source origins pointing back to the RTL."),
    ] = False,
) -> Dict[str, Any]:
    """Load local gate-level or structural Verilog into the active session.
    First call load_liberty for Liberty cells or load_primitives for built-ins;
    use load_systemverilog instead for RTL elaboration. Unknown modules fail
    unless `allow_unknown_designs` is true. get_source shows the netlist
    declaration of an object; for Yosys output, yosys_source_attributes=True
    also records its RTL `origins` (get_source origin=N). get_intent cannot
    answer for netlists."""
    return api.load_verilog(files, keep_assigns, allow_unknown_designs,
                            yosys_source_attributes)


@_tool(annotations=SESSION_MUTATION)
def load_vhdl(
    file: Annotated[
        Union[str, List[str]],
        Field(description="A local VHDL source path (.vhd/.vhdl), or a list "
                          "of paths loaded as one batch in any order."),
    ],
    top: Annotated[
        Optional[str],
        Field(description="Top entity name; omit to infer the top."),
    ] = None,
    intent: Annotated[
        bool,
        Field(description="Retain VHDL source intent for get_intent; the last "
                          "load_vhdl call decides whether it stays live."),
    ] = False,
    library: Annotated[
        Optional[str],
        Field(description="VHDL library the files compile into, for designs "
                          "that name it, as in `library neorv32;`. Omit for "
                          "designs that use `work`."),
    ] = None,
) -> Dict[str, Any]:
    """Load VHDL into the active session (beta, restricted two-state RTL subset).
    Prefer passing every file of the design as one list (any order; units are
    resolved across files). Single-file calls still work: load package files
    first, then the top. Package-only files or entities awaiting generics may
    return top=null.
    Use hierarchy, cards and connectivity queries on the elaborated design.
    Use get_source for entity, port, signal, instance and process source
    references. intent=True enables get_intent for enum literals, record
    fields, generics and symbolic ranges.
    Unsupported constructs may fail during beta development.
    Returns the top summary when elaborated, language and beta status."""
    return api.load_vhdl(file, top, intent, library)


@_tool(annotations=SESSION_MUTATION)
def load_liberty(
    files: Annotated[
        List[str],
        Field(description="One or more local Liberty .lib file paths."),
    ],
) -> Dict[str, Any]:
    """Register standard-cell models from local Liberty `.lib` files in the
    active session. Use this before load_verilog when a gate netlist instantiates
    those cells; use load_primitives instead for the built-in Xilinx or Yosys
    model sets. This changes session state and returns `{"ok": true}`."""
    return api.load_liberty(files)


@_tool(annotations=ARBITRARY_PYTHON)
def load_primitives(
    name: Annotated[
        Optional[Literal["xilinx", "yosys"]],
        Field(description="Built-in primitive set to register; when set, file is ignored."),
    ] = None,
    file: Annotated[
        Optional[str],
        Field(description="Local Python file defining load(db); used only when name is omitted."),
    ] = None,
) -> Dict[str, Any]:
    """Register primitive models in the active session from either a built-in
    `name` (`xilinx` or `yosys`) or one local Python `file` defining `load(db)`.
    Provide one source; `name` takes precedence when both are set. A custom file
    executes unsandboxed Python in the server process, so only use trusted code.
    Use load_liberty instead for standard-cell `.lib` files. Returns
    `{"ok": true}`."""
    return api.load_primitives(name, file)


@_tool(annotations=FILESYSTEM_WRITE)
def save_snapshot(
    directory: Annotated[
        str,
        Field(description="Local destination directory for naja-if and metadata files."),
    ],
) -> Dict[str, Any]:
    """Write the active design and source metadata to a local directory for
    fast reload. Use after loading a design; load_snapshot reads the result.
    Existing snapshot files in the directory may be overwritten. Snapshots are
    tied to their producing najaeda version, and returns include the saved path."""
    return api.save_snapshot(directory)


@_tool(annotations=SESSION_MUTATION)
def load_snapshot(
    directory: Annotated[
        str,
        Field(description="Local directory previously created by save_snapshot."),
    ],
    intent: Annotated[
        bool,
        Field(description="Also rebuild the warm intent layer from saved elaboration inputs."),
    ] = False,
) -> Dict[str, Any]:
    """Load a compatible save_snapshot directory into the active session in
    seconds instead of re-elaborating. Use load_systemverilog/load_verilog/load_vhdl when
    no compatible snapshot exists. The directory must match this najaeda version.
    intent=True also re-elaborates the warm intent layer from the flist saved in
    the snapshot (for get_intent)."""
    return api.load_snapshot(directory, intent)


@_tool(annotations=SESSION_RESET)
def reset_universe() -> Dict[str, Any]:
    """Discard the active design and all in-memory session state, including
    loaded Liberty or primitive libraries. load_systemverilog already replaces
    a loaded design; do not use merely to inspect status. This is
    destructive to the current session but does not delete source or snapshots.
    Repeating it is safe and returns `{"ok": true}`."""
    return api.reset_universe()


@_tool(annotations=READ_ONLY)
def resolve(
    path: Annotated[
        List[str],
        Field(description="List of exact names or #<id> segments; optional top first. Final term/net #<id> selects by id. A final element such as payload.header.flags selects a packed member when AST layout is available."),
    ],
    kind: Annotated[
        Optional[Literal["instance", "term", "net"]],
        Field(description="Optional object-kind filter for otherwise ambiguous paths."),
    ] = None,
    limit: Annotated[
        Optional[int],
        Field(description="Maximum matches to return; defaults to 20 and is capped at 200."),
    ] = None,
    bit: SignalBit = None,
) -> Dict[str, Any]:
    """Resolve a known hierarchical object path to instance, term, or net
    descriptors with source references. Exact names take precedence over a
    packed member suffix. Selected bits include field and LSB-relative
    field_bit when the retained SystemVerilog AST supplies layout.
    Example: path=["top", "u_uart", "tx_o"], bit=0. Use find when the path is
    unknown; use get_hierarchy to browse children. This read-only query requires
    a loaded design and returns did-you-mean suggestions on failure."""
    return api.resolve(path, kind, limit, bit=bit)


@_tool(annotations=READ_ONLY)
def find(
    pattern: Annotated[
        Optional[List[str]],
        Field(description="Per-element case-sensitive path globs, starting at or below the top. Use ** for recursive descent. Omit for all names in an instance search."),
    ] = None,
    kind: Annotated[
        Literal["instance", "net", "port", "module", "any"],
        Field(description="Restrict results to one design-object kind, or any."),
    ] = "any",
    limit: Annotated[
        Optional[int],
        Field(description="Page size; defaults to 20 and is capped at 200."),
    ] = None,
    cursor: Annotated[
        Optional[str],
        Field(description="Opaque next_cursor from the previous response; "
                          "omit for the first page."),
    ] = None,
    *,
    model_pattern: Annotated[
        Optional[str],
        Field(description="Case-sensitive model-name glob. Matches the original HDL name by default and combines with the path pattern."),
    ] = None,
    exact_model: Annotated[
        bool,
        Field(description="Match model_pattern against the exact elaborated model name, including any specialization suffix."),
    ] = False,
    scope: Annotated[
        Optional[List[str]],
        Field(description="Literal instance path. Search only its descendants; path patterns still start at or below the design top."),
    ] = None,
    leaf: Annotated[
        Optional[bool],
        Field(description="True for leaves, false for hierarchical instances, null for both."),
    ] = None,
) -> Dict[str, Any]:
    """Search by object path or instance model. Examples: pattern=["**","*state*"]
    or model_pattern="tc_sram_wrapper". A model, scope, or leaf filter selects
    instances. Instance searches sort by path and return `total` across pages.
    Instance records include `source_model`, elaborated `model`, parameters,
    `is_leaf`, schematic `id_path`, and Kepler `boundary_path` when named.
    Use `next_cursor` to continue or get_model_inventory to discover models."""
    return api.find(pattern, kind, limit, cursor, model_pattern=model_pattern,
                    exact_model=exact_model, scope=scope, leaf=leaf)


@_tool(annotations=READ_ONLY)
def get_model_inventory(
    path: Annotated[
        Optional[List[str]],
        Field(description="Literal instance path; omit to count all descendants of the design top."),
    ] = None,
    limit: Annotated[
        Optional[int],
        Field(description="Source model groups per page; defaults to 20 and is capped at 200."),
    ] = None,
    cursor: Annotated[
        Optional[str],
        Field(description="Opaque next_cursor from the previous response."),
    ] = None,
) -> Dict[str, Any]:
    """List source model names and instance counts, with elaborated variants
    and their counts under each. Example: get_model_inventory(path=["i_cva6"]).
    Counts include leaf and hierarchical descendants. Use find(model_pattern=...)
    for their paths."""
    return api.get_model_inventory(path, limit, cursor)


@_tool(annotations=READ_ONLY)
def get_hierarchy(
    path: Annotated[
        Optional[List[str]],
        Field(description="Hierarchical instance path; omit to start at the top instance."),
    ] = None,
    depth: Annotated[
        int,
        Field(description="Tree depth from 1 through 5; out-of-range values are clamped."),
    ] = 1,
    limit: Annotated[
        Optional[int],
        Field(description="Maximum non-assign children per level; root default 20, maximum 100."),
    ] = None,
    cursor: Annotated[
        Optional[str],
        Field(description="Opaque root-level next_cursor from a previous response."),
    ] = None,
) -> Dict[str, Any]:
    """Browse the instance tree below `path` (or the top instance). Use this
    for structural children; use find for design-wide name search or get_stats
    for aggregate model counts. Lists only non-assign
    children (real submodules + leaf primitives); `assign` glue is reported as
    `assign_count`, not enumerated. Each child carries a `leaf` flag (submodule
    vs leaf primitive). depth<=5; the non-assign set is paginated at the root
    via limit/cursor (next_cursor/has_more), deeper levels via children_truncated."""
    return api.get_hierarchy(path, depth, limit, cursor)


@_tool(annotations=READ_ONLY)
def get_drivers(
    path: Annotated[
        List[str],
        Field(description="Exact hierarchical path to a term or net. A final element such as payload.header.flags selects a packed member when layout is available."),
    ],
    limit: Annotated[
        Optional[int],
        Field(description="Maximum endpoint entries; defaults to 20 and is capped at 200."),
    ] = None,
    bit: SignalBit = None,
    kind: Annotated[Optional[Literal["term", "net"]],
                    Field(description="Disambiguate a port from a same-named net. Default prefers the port.")] = None,
) -> Dict[str, Any]:
    """List the immediate upstream endpoints that drive a term or net across
    hierarchy. Use this for direct sources; use get_loads for downstream readers
    or trace_cone for the transitive combinational fanin. Returns leaf drivers
    (FF/gate instances with pin, model, source ref) and top-level ports.
    Lowered assign glue is traversed rather than reported as an endpoint.
    Literal assign drivers include `constant` (0, 1, X, or Z); bus entries
    include `queried_bit`. Endpoint pin indices use `pin_bit`. Known packed
    member offsets add field and field_bit.
    Check `seed_status` and `note` for an empty result. Each entry in
    `seed_diagnostics` gives the original bit's driver/load counts and
    status. `no_drivers` identifies an undriven bit and `aliased` includes
    the nets and pass-through cells used to recover upstream connectivity.
    Capped at limit (default 20, max 200) with a `truncated` flag; no cursor —
    raise limit to see more."""
    return api.get_drivers(path, limit, bit=bit, kind=kind)


@_tool(annotations=READ_ONLY)
def get_loads(
    path: Annotated[
        List[str],
        Field(description="Exact hierarchical path to a term or net. A final element such as payload.header.flags selects a packed member when layout is available."),
    ],
    limit: Annotated[
        Optional[int],
        Field(description="Maximum endpoint entries; defaults to 20 and is capped at 200."),
    ] = None,
    bit: SignalBit = None,
    kind: Annotated[Optional[Literal["term", "net"]],
                    Field(description="Disambiguate a port from a same-named net. Default prefers the port.")] = None,
) -> Dict[str, Any]:
    """List the immediate downstream endpoints that consume a term or net
    across hierarchy. Use this for direct readers; use get_drivers for upstream
    sources or trace_cone for the transitive combinational fanout. Returns leaf
    readers
    (instances with pin, model, source ref) and top-level ports. Lowered assign
    glue is traversed rather than reported as an endpoint.
    Known packed member offsets add field and LSB-relative field_bit.
    Check `seed_status` and `note` before concluding a signal has no readers.
    Each `seed_diagnostics` entry gives original driver/load counts, plus
    alias recovery details or the drivers and source-linked RTL reads when
    available. `no_loads` describes the elaborated netlist.
    Capped at limit (default 20, max 200) with a `truncated` flag; no cursor —
    raise limit to see more."""
    return api.get_loads(path, limit, bit=bit, kind=kind)


@_tool(annotations=READ_ONLY)
def trace_cone(
    path: Annotated[
        List[str],
        Field(description="Exact path to a term or net. A final element such as payload.header.flags selects a packed member when the retained AST supplies layout."),
    ],
    direction: Annotated[
        Literal["fanin", "fanout"],
        Field(description="Traverse upstream fanin or downstream fanout logic."),
    ],
    max_frontier: Annotated[
        int,
        Field(description="Maximum listed endpoints per frontier kind; clamped to 1..200."),
    ] = 50,
    bit: SignalBit = None,
    kind: Annotated[
        Optional[Literal["term", "net"]],
        Field(description="Disambiguate a path naming both a port and a net "
                          "(common: a submodule port and its internal net). "
                          "Default prefers the port."),
    ] = None,
    attribute_bits: Annotated[
        bool,
        Field(description="Include seed indices on frontier entries and a capped reverse map of the seed-bit to frontier-bit pairs."),
    ] = False,
) -> Dict[str, Any]:
    """Trace the combinational fanin/fanout cone of a term/net via naja's
    LogicCone. Use this for transitive logic reachability; use get_drivers or
    get_loads for only immediate endpoints. direction: fanin|fanout. The cone
    crosses hierarchy and
    combinatorial arcs and always stops at flops, top ports, and opaque
    black-box cells. A port or cell pin is traced directionally from that pin
    (`seed: "pin"`): fanout of a submodule input stays inside the submodule,
    fanin of a submodule output looks inside it. A net is traced as the whole
    net (`seed: "net"`), from every driver, on both sides of hierarchy; pass
    kind="net" when a port and net share the path. Returns node_count (crossed pins),
    cell_count (distinct leaf cells crossed), counts_by_kind, counts_by_model,
    and a `frontier` of {flops, ports, blackboxes} with exact counts and lists
    capped at max_frontier (<=200) with a truncation marker; each frontier
    cell lists the `pins` reached (e.g. D vs. enable/reset inputs, or the Q
    bits of a register driving a fanin root). Field annotations carry
    field and LSB-relative field_bit wherever naja exposes packed offsets.
    Multi-bit node_count and counts_by_kind sum the individual cones.
    attribute_bits includes seed_bits on each listed entry and bit_attribution
    with pair_count, pair_total, frontier_bit_total, seed_bit_total and
    truncated. by_seed_bit rows reference [frontier key, row index] for
    ports or [frontier key, row index, pins index] for cells. Indices start
    at zero. Scalar seeds use null. The map shares the frontier list limits
    and returns up to 2,000 pairs.
    Check `seed_status` and `note` before interpreting a trivial cone.
    `seed_diagnostics` lists each original bit's driver and load counts,
    with status ok, no_drivers, no_loads, constant, port_only, aliased or
    no_path. A bus with differing statuses reports mixed. Aliased seeds
    include the nets and pass-through cells crossed. Unloaded nets include
    their drivers and any verified source-linked RTL reads with follow-up
    queries when available.
    `cross_hierarchy` groups the flop frontier by top-level submodule and, under
    outside_root_subtree, names the frontier registers that live OUTSIDE the
    cone root's own subtree (the cross-hierarchy answer) — read it directly.
    Fan-in results may give `next_step`, a call that draws the cone; add `file`."""
    return api.trace_cone(path, direction, max_frontier, bit=bit, kind=kind,
                          attribute_bits=attribute_bits)


@_tool(annotations=READ_ONLY)
def get_source(
    path: Annotated[
        List[str],
        Field(description="Exact hierarchical path to a loaded design object."),
    ],
    context_lines: Annotated[
        int,
        Field(description="Extra lines before and after the source range; clamped to 0..20."),
    ] = 3,
    origin: Annotated[
        Optional[int],
        Field(description="Index into the object's `origins` list to read an "
                          "upstream source (e.g. the RTL behind a Yosys "
                          "netlist cell) instead of its declaration."),
    ] = None,
    bit: SignalBit = None,
) -> Dict[str, Any]:
    """Read the bounded source excerpt that produced an object (for example,
    an SV FF instance maps to its `always_ff` block; a netlist cell maps to its
    instantiation line). Use when exact source text is needed; use get_intent
    for typedef/enum/parameter semantics. When the response lists `origins`
    (e.g. Yosys src attributes), call again with origin=N to read that RTL.
    A cell lowered from a continuous assignment has `statement`, and the text
    covers that whole assignment. Use find_source to go from lines to objects.
    Returns object, file, start/end range, text, and truncation status without
    modifying files; missing paths and source ranges return structured errors."""
    return api.get_source(path, context_lines, origin, bit=bit)


@_tool(annotations=READ_ONLY)
def find_source(
    file: Annotated[
        str,
        Field(description="Source file as shown in a `src` reference, its path on disk, or an unambiguous trailing part such as \"uart.sv\"."),
    ],
    line: Annotated[int, Field(description="First source line, 1-based.")],
    end_line: Annotated[
        Optional[int],
        Field(description="Last line, inclusive; omit for a single line."),
    ] = None,
    scope: Annotated[
        Optional[List[str]],
        Field(description="Instance path; search only its descendants. Omit for the whole design."),
    ] = None,
    limit: Annotated[
        Optional[int],
        Field(description="Page size; defaults to 20 and is capped at 200."),
    ] = None,
    cursor: Annotated[
        Optional[str],
        Field(description="Opaque next_cursor from the previous response."),
    ] = None,
) -> Dict[str, Any]:
    """Find what source lines became in the elaborated design: the reverse of
    get_source. Example: file="uart.sv", line=42. Use it to go from an RTL line
    (a diff, a lint message, a grep hit) to paths for trace_cone, get_drivers
    or export_schematic. Returns the first `relation` with a result: `cell`
    (instances made from the lines, closest range first: operators rather than
    the registers of an enclosing always block), `statement` (cells of an
    assignment covering them), `module` (instances of a module defined there),
    `assign` (signals driven by plain assignments, with `bits` when partial) or
    `declaration` (ports and nets). `total` counts every occurrence."""
    return api.find_source(file, line, end_line, scope, limit, cursor)


@_tool(annotations=READ_ONLY)
def get_module_card(
    module: Annotated[
        str,
        Field(description="Elaborated module/model name, not an instance path."),
    ],
) -> Dict[str, Any]:
    """Deterministic module summary: ports, instance counts by model,
    sequential cell and register-bit counts, bounded RAM/ROM details (width,
    depth, ports, initialization preview), and source ref. Clock/reset candidates
    are name-based guesses; verify before relying on them. Use this
    for one model's interface; use get_stats for counts below an instance."""
    return api.get_module_card(module)


@_tool(annotations=READ_ONLY)
def get_content_hash(
    module: Annotated[
        Optional[str],
        Field(description="Elaborated module/model name; omit for the top design."),
    ] = None,
) -> Dict[str, Any]:
    """Versioned SHA-256 of a model and its descendants, computed on demand.
    Compare elaborated content across snapshots using the same format_version.
    Names and IDs participate; source metadata and primitive definitions are
    excluded. Track naja_git_hash separately for engine changes. This is not
    functional equivalence. Large hierarchies can take time to hash."""
    return api.get_content_hash(module)


@_tool(annotations=READ_ONLY)
def get_stats(
    path: Annotated[
        Optional[List[str]],
        Field(description="Hierarchical instance path; omit to summarize the top design."),
    ] = None,
    limit: Annotated[
        Optional[int],
        Field(description="Opt into model details with this page size (maximum 200). Omit limit and cursor for summary only; cursor-only pages default to 25."),
    ] = None,
    cursor: Annotated[
        Optional[str],
        Field(description="Opaque next_cursor from the previous response; "
                          "omit for the first page."),
    ] = None,
) -> Dict[str, Any]:
    """Summarize instance population by model below `path` or the top design.
    Use this for aggregate leaf/sequential/model counts, register bits, and
    RAM/ROM counts and capacity; use get_hierarchy for actual child instances
    or get_module_card for one model's ports. This
    read-only query requires a loaded design. Returns `root_model`, flat totals,
    `total_models`, and an empty `models` list by default. Pass limit or the
    returned next_cursor to retrieve model details with pagination.
    Register bits count modeled flip-flop/latch states, excluding memories;
    unknown sequential bit counts are reported separately."""
    return api.get_stats(path, limit, cursor)


@_tool(annotations=READ_ONLY)
def get_intent(
    ref: Annotated[
        List[str],
        Field(description="List of exact object/instance/parameter names. Package name or pkg::NAME is a single-element list."),
    ],
    want: Annotated[
        Literal["auto", "type", "fsm_states", "parameters"],
        Field(description="Intent fact to retrieve; auto selects from the reference."),
    ] = "auto",
    bit: SignalBit = None,
) -> Dict[str, Any]:
    """Retrieve source-level intent that netlist lowering erases (warm-only).
    Use when the answer is in the SystemVerilog or VHDL *type/declaration*, not
    the flattened gates: enum/typedef state names + encodings (incl. PACKAGE
    typedefs whose members live in another file), and symbolic PARAMETER or
    generic expressions (the formula behind a baked-in width).
    ref: an exact-name list (["cva6", "csr_regfile_i", "priv_lvl_q"]),
    a package member (["riscv::PLEN"]), a parameter (["top", "inst", "PARAM"]),
    an instance list for its parameters, or ["pkg"] to list package parameters.
    want: auto | type | fsm_states | parameters. If the intent layer is not
    loaded, returns a note and you should fall back to get_source."""
    return api.get_intent(ref, want, bit=bit)


@_tool(annotations=SESSION_REPLACEMENT)
def load_intent(
    flist: Annotated[
        Optional[str],
        Field(description="SystemVerilog file-list path (not VHDL); omit to reuse captured load inputs."),
    ] = None,
    files: Annotated[
        Optional[List[str]],
        Field(description="RTL source paths; omit to reuse captured load inputs."),
    ] = None,
    top: Annotated[
        Optional[str],
        Field(description="Top module/entity name; omit to reuse the captured or inferred top."),
    ] = None,
) -> Dict[str, Any]:
    """Make the warm source-intent layer available for get_intent. Use after a
    SystemVerilog or VHDL load that did not retain intent; do not call for
    gate-level Verilog, and prefer `intent=True` on the initial load.
    This is a no-op when the link is already live; otherwise it replaces the
    active universe by re-elaborating from explicit or captured `flist`/`files`.
    Returns `intent_loaded`; missing inputs produce a structured error."""
    return api.load_intent(flist, files, top)


# Opt-in: unsandboxed eval/exec in the server process, so it is not registered
# unless an operator sets NAJA_SCOPE_ENABLE_PYTHON. Costs no schema tokens when off.
if api.python_enabled():

    @_tool(annotations=ARBITRARY_PYTHON)
    def query_python(
        code: Annotated[
            str,
            Field(description="Python expression or statements to execute "
                              "in the live server process."),
        ],
    ) -> Dict[str, Any]:
        """Escape hatch: run Python against the live design ('naja' raw bindings,
        'snl' raw helpers, 'session', 'top' in scope). Prefer the typed tools
        above; use this only for queries they cannot express. Unsandboxed
        eval/exec in the server process — read-only by convention, not enforced.
        Output capped."""
        return api.query_python(code)


def main():
    # naja-scope defaults to a stdio MCP server: with no args it speaks JSON-RPC
    # on stdin/stdout and is meant to be launched by an MCP client. It can also
    # serve over HTTP (--transport streamable-http|sse) for clients that connect
    # to a remote MCP URL, e.g. ChatGPT custom connectors. Handle the
    # interactive flags people reflexively try so they get usage instead of a
    # stream of JSON-RPC parse errors.
    import argparse
    from importlib.metadata import PackageNotFoundError, version as _pkg_version

    try:
        _version = _pkg_version("naja-scope")
    except PackageNotFoundError:  # running from a source tree without install
        _version = "unknown"

    parser = argparse.ArgumentParser(
        prog="naja-scope-mcp",
        description="naja-scope MCP server: navigate elaborated SystemVerilog "
                    "and gate-level designs. Defaults to a stdio MCP server "
                    "(JSON-RPC over stdin/stdout), launched by an MCP client; "
                    "use --transport for an HTTP endpoint a remote client (e.g. "
                    "ChatGPT) can connect to.",
        epilog="Examples:\n"
               "  # stdio (Claude Code / Claude Desktop):\n"
               '  {"mcpServers": {"naja-scope": {"command": "naja-scope-mcp"}}}\n'
               "  # HTTP endpoint (ChatGPT connector / remote client):\n"
               "  naja-scope-mcp --transport streamable-http --host 127.0.0.1 --port 8000",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version",
                        version=f"naja-scope-mcp {_version}")
    parser.add_argument("--transport", choices=("stdio", "streamable-http", "sse"),
                        default="stdio",
                        help="MCP transport (default: stdio). Use "
                             "streamable-http or sse to serve over HTTP.")
    parser.add_argument("--host", default="127.0.0.1",
                        help="bind host for HTTP transports (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000,
                        help="bind port for HTTP transports (default: 8000)")
    args = parser.parse_args()

    mcp.settings.host = args.host
    mcp.settings.port = args.port

    # naja's C++ logger writes to stdout, which would corrupt the stdio JSON-RPC
    # stream. Route fd 1 to stderr for everyone (harmless for HTTP, where the
    # protocol does not use stdout), and give the transport a private duplicate
    # of the real stdout.
    import io
    real_stdout = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = io.TextIOWrapper(os.fdopen(real_stdout, "wb"),
                                  encoding="utf-8", line_buffering=True)
    try:
        mcp.run(transport=args.transport)
    finally:
        from .schematic import close
        close()


if __name__ == "__main__":
    main()
