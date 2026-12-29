# Reference

Details behind the tools listed in the [README](../README.md).
See also [hierarchical paths](paths.md), the [browser schematic](schematic.md)
and [client setup](clients.md).

## Queries and paths

All hierarchical paths use JSON lists of exact names, optionally starting
with the top name. String paths are rejected. For example:

```python
resolve(path=["u_core", "d_in"], bit=0, kind="term")
# {"matches": [{"path": ["top", "u_core", "d_in"], "bit": 0, "kind": "term", ...}], ...}
resolve(path=["u_core", "d_in[0]"], kind="term")  # literal scalar name
resolve(path=["a.b"])       # one instance named a.b
resolve(path=["a", "b"])  # b inside a
find(pattern=["**", "*state*"], kind="net")
find(model_pattern="tc_sram_wrapper", leaf=True)
get_model_inventory(limit=20)
```

Anonymous instances use a `#<id>` segment. Terms and nets also accept a final
`#<id>` segment: `resolve(["top", "#0", "#1"], kind="term", bit=1)`
selects bit 1 of term id 1 on instance id 0. Use the separate `bit` argument;
`"#1[1]"` remains a literal name. Unnamed buses require a bit selection.
Display labels `<pin #id>`, `<net #id>` and `<#id>` are never addresses.
Connectivity endpoints include `pin_path` and `pin_bit` for continuing a walk.

Each element is literal: no splitting, unescaping, or bracket parsing.
Copy returned `path`, `bit`, and `kind` into `resolve` to select the same
object. See [the path contract](paths.md) for migration details.

`find` uses lists of case-sensitive globs: use `["**", "*state*"]` to
search at any depth. Each element matches one name; `"**"` matches zero or
more hierarchy levels. Dots, slashes and dollar signs have no separator or
regex meaning. When a search misses a known parameter, a warm intent session
points to `get_intent`.
Use `get_intent(["top", "inst", "PARAM"])` for one parameter, `get_intent(["pkg::NAME"])`
for a package member, or `get_intent(["pkg"], want="parameters")` to list package
parameters. SystemVerilog package listing discovers names from available
source files and validates them through the live engine; macro-generated
names may require an explicit `pkg::NAME` query.

Once a design is loaded, your assistant can:

- **Resolve** any signal or instance by an exact-name list (with
  indexed did-you-mean suggestions).
- **Find** objects design-wide by pattern.
- **Show the hierarchy** of any module.
- **Get drivers / loads** of a net — the real endpoints, across hierarchy;
  literal drivers preserve four-state `0` / `1` / `X` / `Z` values.
- **Trace logic cones** (fan-in / fan-out) and see the register frontier.
- **Get source** — the exact source lines behind any object, with the whole
  assignment a cell was lowered from.
- **Find source** — the reverse: what an RTL line became in the design.
  `find_source(file="uart.sv", line=42)` returns cells, instances or signals.
  See [the path guide](paths.md#from-source-lines-to-paths).
- **Get a module card** — ports, counts, clock/reset at a glance.
- **Recover design intent** — state-machine names, struct fields, parameter
  expressions lost during elaboration.

A runnable end-to-end walkthrough lives in [`examples/`](../examples/), including
versions that run against [CVA6](https://github.com/openhwgroup/cva6) (a
production RISC-V core, cloned on demand — see
[`examples/cva6_demo.sh`](../examples/cva6_demo.sh)) and
[CORE-V-MCU](https://github.com/openhwgroup/core-v-mcu) (a full multi-vendor
RISC-V SoC — see [`examples/core_v_mcu_demo.sh`](../examples/core_v_mcu_demo.sh)).

## Gate-level designs

Already synthesized? Load the structural Verilog netlist together with the
Liberty library that defines its standard cells, and navigate the gates the same
way as RTL:

> *"Load the Liberty library `pdk/stdcells.lib`, then the gate netlist
> `build/top.v`, and tell me what cells `top` is built from and what drives
> `data_out`."*

Hierarchy, per-cell counts (`get_module_card`), drivers/loads, and logic cones
all work on the netlist; cones stop at the sequential cells. `get_source`
shows a cell's or net's line in the netlist. For Yosys output, load with
`yosys_source_attributes=True`: the `(* src = ... *)` attributes become
`origins` that `get_source(path, origin=0)` reads back in the RTL. A runnable
example lives in [`examples/`](../examples/) (`stdcells.lib` + `counter2.v` +
`gate_level.py`).

Combinational gates usually lose their `src` attribute during technology
mapping (Yosys's ABC step), so RTL origins are mainly available on flops.

Any input (SystemVerilog, VHDL, netlist or Liberty) may be gzip-compressed,
and power-aware netlists that connect Liberty `pg_pin` supplies by name load
as-is.

## VHDL (beta)

VHDL loading is available in beta. Call
`load_vhdl(file=["pkg.vhd", "child.vhd", "top.vhd"], top="my_entity")` to
explore its elaborated hierarchy and connectivity; the files may be listed in
any order. A single path per call also works (load packages first);
package-only files may return `top: null` until the top file is loaded. The
frontend supports a restricted two-state RTL subset, and supported constructs
may change. `get_source` reads VHDL entity, port,
signal, instance and process origins, including after snapshot reloads.

Designs that name their library, as in `library neorv32;`, need
`library="neorv32"` on the load.

Pass `intent=True` to `load_vhdl`, or call `load_intent` afterwards, to query
`get_intent` for enum literals and their encodings, including FSM states held
in record fields, generics, and symbolic ranges such as
`WIDTH-1 downto 0`. Package members use `pkg::NAME`, and an instance's parameter
list leaves them out. Query the signal rather than its inferred flop, and note
that record fields report widths, not bit positions. Validated on the
[NEORV32](https://github.com/stnolting/neorv32) SoC.

## SystemVerilog time units

For mixed RTL where only some modules declare a time unit, pass
`default_timescale="1ns/1ps"` to `load_systemverilog`. It supplies a fallback
for modules without a time unit and preserves explicit declarations. The
setting survives snapshots and `load_intent` re-elaboration.

## Interpreting connectivity and cones

`trace_cone`, `get_drivers`, and `get_loads` return `seed_status`, `note`,
and `seed_diagnostics` in Python and MCP. Each diagnostic gives the original
bit index and its `driver_count` and `load_count` in the elaborated netlist.
Counts include assign pins and top-level ports across hierarchy. They describe
the seed's electrical connection before alias recovery. Use `kind="net"`
when a net and a directional pin share a name.

| Status | Meaning |
| --- | --- |
| `ok` | The query reached connectivity in the requested direction. |
| `no_loads` | The elaborated bit has zero loads and no downstream endpoint was recovered. |
| `no_drivers` | The elaborated bit has zero drivers and no upstream endpoint was recovered. |
| `constant` | The bit has a known constant value. |
| `port_only` | The bit's electrical endpoints are exclusively top-level ports. |
| `aliased` | The query found endpoints through an assign or an identity buffer. |
| `no_path` | The electrical counts are nonzero in the requested direction, but the query reached no endpoint or combinational arc. |
| `mixed` | Bus bits have different statuses. This value appears only in the summary. |

`note` explains each non-`ok` result. An `aliased` bit includes the
`alias_chain` with net and cell paths, and `alias_endpoints` reached through
that chain. Alias recovery visits at most 64 net bits per seed and sets
`alias_truncated` if it reaches the cap. A pass-through that leads only to
other dead ends leaves the original zero-load or zero-driver status.

For `no_loads`, check the listed `drivers` and any `rtl_reads` before
reasoning about the RTL signal. Source-linked read evidence currently covers
simple SystemVerilog `if` conditions with an unambiguous identifier and
matching elaborated cell source ranges. A listed cell can include a
`follow_up` query for its output pin. The raw retained AST API does not expose
a complete reference search, so absence of `rtl_reads` conveys no conclusion
about the RTL.

## Storage summaries

`get_module_card` reports direct-child register bits and inferred RAM/ROM
summaries: width, depth, capacity in bits, read/write port counts, and
initialization status. Native memory interfaces also report `address_bits`
and `reset_mode` (`none`, `async_low`, `async_high`, `sync_low`, or
`sync_high`). It lists up to 12 memories, with `memories_truncated`
when more exist; initialized memories include a 64-character `init_preview`
and `init_truncated`. Address zero occupies the least-significant word.

`get_stats` aggregates these counts below the selected instance using
`flat_register_bits`, `flat_memory_instances`, `flat_rom_instances`,
`flat_ram_instances`, and `flat_memory_bits`. Register bits count modeled
flip-flop/latch states, including multibit Liberty banks; RAM capacity is
separate. Sequential cells without a state model are counted in
`register_bits_unknown_instances` (`flat_` in statistics), so known bit
counts remain explicit lower bounds when that count is nonzero. Memories
are recognized from native naja primitives; opaque memory macros are not
assigned an inferred capacity.

## Bounded tool output

MCP tools send compact JSON text alongside the same structured result.
`get_stats()` returns aggregate counts and `total_models` with an empty
`models` list. Request details with `get_stats(limit=5)`, or pass the
summary's `next_cursor` to start paging models (25 per page when only a cursor
is supplied; maximum 200). Totals stay the same on every page.

`find`, `get_drivers`, and `get_loads` default to 20 entries (maximum 200).
Use `find`'s `next_cursor` to continue; for endpoints, check `truncated` and
raise `limit` or query an individual bus bit. Explicit large limits or deep
hierarchy queries can still exceed a client's inline output cap.

These defaults change benchmark token counts; record the naja-scope version
when comparing runs across this change.

## Content comparison

`get_content_hash()` returns a versioned SHA-256 of the top model and its
descendants; pass `module="uart_tx"` to hash one elaborated model. Use it to
compare loaded content before and after snapshot reload or netlist edits.
The response includes `format_version` and `naja_git_hash`; compare hashes only
within the same format version and track the engine separately when primitive
semantics matter. Names and IDs participate, while source metadata and
primitive definitions are excluded. This is not functional equivalence.
Hashing is explicit because large hierarchies can take time.

## The Python escape hatch (off by default)

naja-scope also has a `query_python` tool that runs Python directly against the
loaded design, for queries the typed tools above cannot express. **It is not
registered unless you opt in:**

```bash
NAJA_SCOPE_ENABLE_PYTHON=1 naja-scope-mcp
```

It is unsandboxed `eval`/`exec` inside the server process — read-only by
convention, not enforced — so anything that can reach the server can run
arbitrary Python as the server's user. That matters most under `--transport
streamable-http`, where the server listens on a socket. Leave it off unless you
need it and trust every client that can reach the endpoint.
