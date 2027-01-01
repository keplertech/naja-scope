# naja-scope plugin for Claude Code

This plugin installs the [naja-scope](https://github.com/keplertech/naja-scope)
MCP server with its schematic extra, and a short skill that tells Claude when
and how to use it.

naja-scope elaborates a SystemVerilog, VHDL (beta) or gate-level Verilog design
and answers questions about it: what drives or loads a signal, fan-in and
fan-out cones, hierarchy, register counts, elaborated parameters, and the source
lines behind an object. It can also export schematics as SVG or PNG. It does
not edit designs.

## Install

The plugin needs [uv](https://docs.astral.sh/uv/), which downloads naja-scope
and its dependencies from PyPI on first launch.

```sh
claude plugin install naja-scope --marketplace keplertech/naja-scope
```

If you already added the server with `claude mcp add`, remove it first with
`claude mcp remove naja-scope`. Use one or the other, not both.

Then ask, for example:

> *"Load `rtl/files.f` with top `my_top`. What drives `irq_o`?"*

## Privacy

Designs are processed locally, on the machine that runs Claude Code. The AI
client sees the answers, including any source lines it requests.

## More

See the [documentation](https://github.com/keplertech/naja-scope#readme) or
[report an issue](https://github.com/keplertech/naja-scope/issues).
Licensed under Apache-2.0.
