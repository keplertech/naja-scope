---
name: inspect-hardware-design
description: Use when a question about a SystemVerilog, VHDL (beta) or gate-level Verilog design depends on its elaborated structure - what drives or loads a signal, fan-in and fan-out, hierarchy, register counts, elaborated parameters, tracing a netlist back to RTL, or drawing a schematic.
---

# Inspect a hardware design

The naja-scope MCP tools query an elaborated design. Use text search instead
for comments, macros or text questions about one file.

## 1. Load the design

Call `status` first and reuse the loaded design if it is the right one.
Otherwise take the files and top from the user or the project's file list.
`load_systemverilog` replaces a loaded design; before loading VHDL or a netlist
over another design, call `reset_universe`.

- SystemVerilog: `load_systemverilog(flist="rtl/files.f", top="my_top")`, or `files=[...]`
- VHDL (beta): `load_vhdl(file=["pkg.vhd", "top.vhd"], top="my_top")`
- Gate-level Verilog: `load_liberty(files=["cells.lib"])`, then
  `load_verilog(files=["netlist.v"])`. For Yosys output, add
  `yosys_source_attributes=True` to keep the links to the RTL.

Add `intent=True` to an RTL load for parameter expressions, enum or FSM names.
If a module is missing, ask for its source. `allow_unknown_designs=True`
turns it into a black box: say so in the answer, since cones stop there.

## 2. Find the object

Paths are lists of names, such as `["top", "u_core", "clk"]`. Copy them from
results. Select bus bits with `bit=3` or `bit="7:4"`.

- By name: `find(pattern=["**", "*state*"])`
- By module: `find(model_pattern="fifo*")`
- By RTL line: `find_source(file="uart.sv", line=42)`

## 3. Query it

- Direct drivers or readers: `get_drivers`, `get_loads`
- Combinational logic between a signal and registers or ports: `trace_cone(path=[...], direction="fanin")` or `"fanout"`
- Instance tree: `get_hierarchy(path=[...], depth=2)`
- Register bits and cell counts below an instance: `get_stats(path=[...])`
- Ports and contents of one module: `get_module_card(module="uart_tx")`
- Elaborated parameter values: `parameters` in `find` results; their expressions: `get_intent(ref=[...], want="parameters")`
- Source lines: `get_source(path=[...])`. If it lists `origins`, `origin=0` reads the RTL behind a netlist cell.

Check `truncated`, `next_cursor`, `seed_status` and `note` before calling a
result complete or empty.

## 4. Answer

Give the result with `file:line` references from the tools. If an object has
no source reference, say so. For a picture, use
`export_schematic(file="cone.svg", traces=[{"path": [...]}])` with a new file
name, because an existing file is overwritten.

naja-scope is read-only. For edits or scripts, write Python with the najaeda
package in a new file, save any modified design to a new file, and keep the original.
