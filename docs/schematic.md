# Optional browser schematic

The schematic extra requires **naja-schematic >=0.10.0,<0.11**.

With `uvx`, include the extra in the server command:

```bash
claude mcp add naja-scope -- uvx --from "naja-scope[schematic]" naja-scope
```

With pip:

```bash
pip install "naja-scope[schematic]"
```

Restart the MCP server after installation. Load a design as usual, then use:

- `open_schematic(path=["top", "u_cpu"])`: returns a local browser URL and focuses
  the instance. Omit `path` for the top. Anonymous `#id` instances are supported.
- `annotate_schematic(items=[{"path": ["top", "u_cpu"], "message": "Check reset",
  "severity": "warning"}])`: replaces the overlay. Use `kind="term"` with a
  pin/port path to annotate that terminal, with `bit` to select a bus bit. Pass `items=[]` to clear. At most 200 annotations,
  each with at most 2000 message characters.
- `get_schematic_selection()`: returns the last clicked instance as a regular
  naja-scope path, usable with source and hierarchy queries. For a module card,
  pass the selection's `model` to `get_module_card`.
- `show_schematic_net(path=["top", "u_cpu", "D"], bit=3, trace=True)`: draws the pin's
  combinational fan-in cone back to flops, ports and blackboxes. With
  `trace=False` (the default), draws just its net. Use `add=False` to clear the
  drawing first, and `color="#ff8800"` to choose a trace color. Targets are
  pin/port paths, with one bit selected for a bus; anonymous `#id` paths work.
- `export_schematic(file="cone.svg", traces=[{"path": ["top", "u_cpu", "D"], "bit": 3}])`: renders
  directly from the loaded design, without starting a browser. Use `.png`
  for PNG (`scale=2` for twice the resolution). Combine `instances`, `nets`
  and `traces` lists, up to 200 total targets. Instances draw boxes; nets and
  traces take `{ "path": ["top", "u_cpu", "D"], "bit": 3 }` records.
  Instances take lists such as `[["top", "u_cpu"]]`. The top has no box:
  use its ports instead.
  Returns the local file path, format and byte size; overwrites an existing
  file. The renderer is included in supported platform wheels.

Omit `bit` to draw a whole named bus. Use `bit="7:4"` for an inclusive
range, or a final segment such as `request.header` for a packed member
when the SystemVerilog AST is loaded. Set `trace_per_bit=True` on
`export_schematic` to color each bit's fan-in separately.

`open_schematic` and `export_schematic` accept `view_options`, for example
`{"instance_label": "both", "max_sinks": 16, "group_by": "role"}`.
Labels can show `name`, `model` or `both`; excess sinks can be grouped by
`model`, `hierarchy`, `role` or `pin`. Set `max_sinks=0` to draw every sink.
Set `group_expressions` to `true` to draw the operators of one RTL expression
as a single box, labelled with its source lines.
Exports also accept `title`, `caption`, `legend` and `hide_ui_glyphs` inside
`view_options`. Each export is a fresh drawing from its explicit targets and
options; browser annotations and traces are independent.

The viewer shares the existing raw naja universe; it does not elaborate again.
The server binds to loopback and returns a token-bearing URL. Open that URL on
**the machine running the MCP server**; it is not a remote or embedded MCP UI.
Treat the URL as access to the loaded design. Design loads/resets refresh open
viewers and clear selection, focus and annotations. The browser server stops
with naja-scope. Existing tools remain usable without the schematic extra.
