# Changelog

## Unreleased

- Add a Claude Code plugin that installs naja-scope with its schematic extra and
  a short skill:
  `claude plugin install naja-scope --marketplace keplertech/naja-scope`. Use it
  instead of `claude mcp add`, not with it.

## 0.7.0

- Require najaeda 0.8.16 or newer and, for the schematic extra,
  naja-schematic >=0.10.0,<0.11. Rebuild snapshots made with older releases.
- Install naja-scope with its schematic extra in the documented Claude Code
  command and the VS Code and Cursor links. `uvx naja-scope` stays available
  as a lighter install without schematics.
- When the schematic extra is missing, include the full `uvx` command in the
  error.

## 0.6.0

- Require najaeda 0.8.15 or newer and, for the schematic extra,
  naja-schematic >=0.9.0,<0.10. Rebuild snapshots made with older releases.
- Send server instructions to MCP clients at initialize: which questions
  naja-scope answers, how to load a design, and how to write paths.
- When a path lookup fails and no name is close, end the error with a `find` or
  `get_hierarchy` call to try.
- Report `#<id>` segments from 2^31 up as not found instead of failing with an
  internal error.
- Add `next_step` to `trace_cone` fan-in results: the `export_schematic`
  arguments that draw the same cone, when naja-schematic is installed.

## 0.5.0

- Require najaeda 0.8.14 or newer and, for the schematic extra,
  naja-schematic >=0.8.0,<0.9. Rebuild snapshots made with older releases.
- Add `find_source`: from lines of an RTL file to the cells, instances or
  signals they became in the design.
- `get_source` shows the whole continuous assignment a cell was lowered from,
  and returns its range in `statement`.
- Accept the `group_expressions` view option, which draws the operators of one
  RTL expression as a single box.

## 0.4.0

- Require najaeda 0.8.12 or newer for word-level RTL lowering, SystemVerilog
  constant propagation, and improved latch inference.
- Resolve packed SystemVerilog members and inclusive bit ranges in signal
  queries. Pass `attribute_bits=True` to trace which seed bits reach each
  frontier port or cell pin.
- Find instances by source or elaborated model name. Report why a cone or
  connectivity query is empty, with RTL read sites and follow-up paths
  where available.
- Require naja-schematic >=0.6.3,<0.7 for the schematic extra. Draw whole
  named buses, ranges and packed members as single traces. Pass
  `trace_per_bit=True` to color each bit's fan-in separately in an export.
- A second SystemVerilog load replaces the current design after validating
  its input paths.

## 0.3.1

- Address unnamed terms and nets with final `#<id>` path segments. Use the
  separate `bit` field for bus selections; unnamed buses require a bit.
- Pass pin ids to schematic traces, exports and annotations. Annotations
  support bus bits and retain terminal names when available.
- Require naja-schematic >=0.5.0,<0.6 for the optional schematic extra.
- Return `<pin #id>`, `<net #id>` and `<#id>` display labels, reusable
  connectivity `pin_path`/`pin_bit` references, and term/net ids. Keep actual
  output-net labels in `output_nets`, separate from instance display labels.
- Include unnamed terms/nets in searches and preserve literal-name collisions.
- Check demo privilege-state dependencies using actual output nets.

## 0.3.0

- Require najaeda >=0.8.5.
- **Changed `trace_cone` output:** najaeda's cone is now pin-level.
  `node_count` and `counts_by_kind` count crossed pins; the new `cell_count`
  gives distinct leaf cells. Each frontier flop/black box lists the `pins`
  the cone reached (for example `D[3]`, an enable, or the `Q` bits of a
  register driving a fanin root).
- Ports and cell pins are traced directionally from the pin: fanout of a
  submodule input stays inside the submodule. A net is traced as the whole
  net, seeded at every driver, so loads on both sides of hierarchy count. The
  new `kind` argument (`term`/`net`) picks the net when a port and net share
  a path, and the new `seed` field (`pin`/`net`) says which was used. A
  register or top input driving the root is reported as the frontier itself.
- Every input format may be gzip-compressed (SystemVerilog, VHDL, netlist,
  Liberty); `get_source` quotes compressed sources.
- Gate-level netlists that connect Liberty `pg_pin` supplies by name
  (LVS, OpenROAD `-include_pwr_gnd`) load without stripping them.
- Module-card memory records add `registered_read_ports` and `read_modes`.

## 0.2.1

- Require najaeda >=0.8.4 and naja-schematic >=0.4.0,<0.5 for the optional schematic extra.
- Refresh CVA6 demos to a validated upstream main revision, with separate RV32/RV64 snapshot and hierarchy regressions.
- Review CORE-V-MCU lowering changes and strengthen register, memory and clock checks.
- Cache pip downloads across CI runs, including failed demo jobs.
- Refresh repository and PyPI documentation.

## 0.2.0

- **Breaking for MCP clients:** all hierarchical paths and search patterns
  now use arrays of exact names; string paths are rejected. Bus selections
  use a separate `bit` field. Results return array paths, and cone subtree
  groups are lists of records. Schematic net/trace targets use `{path, bit}`
  records. See [migration examples](docs/paths.md).
