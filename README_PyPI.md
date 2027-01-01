# naja-scope

<!-- mcp-name: io.github.keplertech/naja-scope -->

[![PyPI version](https://img.shields.io/pypi/v/naja-scope.svg)](https://pypi.org/project/naja-scope/)
[![Python versions](https://img.shields.io/pypi/pyversions/naja-scope.svg)](https://pypi.org/project/naja-scope/)
[![CI](https://github.com/keplertech/naja-scope/actions/workflows/ci.yml/badge.svg)](https://github.com/keplertech/naja-scope/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://github.com/keplertech/naja-scope/blob/main/LICENSE)
[![Glama quality](https://glama.ai/mcp/servers/keplertech/naja-scope/badges/score.svg)](https://glama.ai/mcp/servers/keplertech/naja-scope)
[![Install in VS Code](https://raw.githubusercontent.com/keplertech/naja-scope/main/docs/images/badges/install-vscode.svg)](https://insiders.vscode.dev/redirect/mcp/install?name=naja-scope&config=%7B%22command%22%3A%22uvx%22%2C%22args%22%3A%5B%22--from%22%2C%22naja-scope%5Bschematic%5D%22%2C%22naja-scope%22%5D%7D)
[![Install in Cursor](https://raw.githubusercontent.com/keplertech/naja-scope/main/docs/images/badges/install-cursor.svg)](https://cursor.com/en/install-mcp?name=naja-scope&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyItLWZyb20iLCJuYWphLXNjb3BlW3NjaGVtYXRpY10iLCJuYWphLXNjb3BlIl19)

**Ask your AI assistant about your chip design, from RTL to gate-level netlist, and get exact answers with `file:line` references.**

```sh
claude mcp add naja-scope -- uvx --from "naja-scope[schematic]" naja-scope
```

`uvx` ([uv](https://docs.astral.sh/uv/)) downloads everything on first launch.
For a lighter install without schematics, use `uvx naja-scope` instead.

Alternatively, install the Claude Code plugin, which sets up the same server and
adds a short skill. Choose one of the two, not both:

```sh
claude plugin install naja-scope --marketplace keplertech/naja-scope
```

The buttons above set up VS Code and Cursor. For ChatGPT, pip and other
clients, see [client setup](https://github.com/keplertech/naja-scope/blob/main/docs/clients.md).

![naja-scope demo: a real Claude Code session tracing drivers and a fan-in cone on a UART design, using only naja-scope tools](https://raw.githubusercontent.com/keplertech/naja-scope/main/docs/demo/naja-scope-demo.gif)

## What it's for

`grep` sees text. naja-scope elaborates your design with the
[najaeda](https://github.com/najaeda/naja) netlist engine and lets the agent
query the result over [MCP](https://modelcontextprotocol.io).

**"Which RTL does this flop in my netlist come from?"**
Load a synthesized netlist with its Liberty library and trace it like RTL. In
our UART example synthesized with Yosys, output `tx_o` is driven by a flop
named `_182_`, and naja-scope traces it back to the `always_ff` block at
`uart.sv:92-95`. RTL lines need Yosys `src` attributes.
[Gate-level guide](https://github.com/keplertech/naja-scope/blob/main/docs/reference.md#gate-level-designs)

**"What really drives this signal?"**
Follow drivers, loads and logic cones across module boundaries and renamed
ports, back to the registers that matter.

**"What did my parameters and generates turn into?"**
See the elaborated hierarchy, module variants, register and memory counts,
FSM state names and resolved parameters.

It reads SystemVerilog, Verilog, gate-level netlists and VHDL
([beta](https://github.com/keplertech/naja-scope/blob/main/docs/reference.md#vhdl-beta)). It runs locally and sends the agent
small answers instead of whole files. Your AI client still sees those answers,
including any source lines it requests.

## Try it

```sh
git clone https://github.com/keplertech/naja-scope && cd naja-scope
claude mcp add naja-scope -- uvx --from "naja-scope[schematic]" naja-scope
claude "Load examples/uart.sv with top uart_top. What drives tx_o? Show me the RTL."
```

If you installed the plugin, skip the `claude mcp add` line.

Then try your own design:

> *"Load the files in `rtl/files.f` with top `my_top`, then show me everything
> that drives `irq_o`."*

The [examples](https://github.com/keplertech/naja-scope/blob/main/examples/) also cover a gate-level netlist, the
[CVA6](https://github.com/openhwgroup/cva6) RISC-V core and the
[CORE-V-MCU](https://github.com/openhwgroup/core-v-mcu) SoC.

## Does it actually help?

On 17 questions about CVA6, the same Claude Code agent answered all 17 with
naja-scope and 10 with source search, using about 5× less input.

| Agent setup | Provider and models | Initial automated score | Turns | Input processed | Output tokens |
|---|---|---:|---:|---:|---:|
| **Agent + naja-scope** | Anthropic Claude Code; `claude-sonnet-4-6` with `claude-haiku-4-5-20251001` helper | **17 / 17** | **77** | **1,058,556** | **19,520** |
| Agent + grep/read source | Anthropic Claude Code; `claude-sonnet-4-6` with `claude-haiku-4-5-20251001` helper | 10 / 17 | 123 | 5,461,719 | 55,962 |

The difference is clearest on structural questions that source search cannot
answer directly:

| CVA6 question | Agent + naja-scope | Agent + grep/read source |
|---|---|---|
| Flattened register groups under `ex_stage_i` | **92**, in 4 turns | No answer at the turn limit |
| Flattened register groups under `commit_stage_i` | **0**, in 3 turns | No answer at the turn limit |
| Elaborated `hpdcache_mux` variants | **20**, in 3 turns | No answer at the turn limit |

These figures are from June 2026. For local, textual questions, source search
is still the right tool. See the [methodology](https://github.com/keplertech/naja-scope/blob/main/benchmarks/README.md) and
[raw results](https://github.com/keplertech/naja-scope/blob/main/benchmarks/historical-cva6-20260628.json).

## Related tools

- [najaeda](https://github.com/keplertech/naja): the netlist engine under
  naja-scope. Use its Python API to script your own analyses or edit a design;
  naja-scope only reads it.
- [naja-schematic](https://github.com/keplertech/naja-schematic): the schematic
  viewer behind naja-scope's schematic tools. It also works on its own with
  najaeda, in a notebook or a browser.

## Learn more

- [Reference](https://github.com/keplertech/naja-scope/blob/main/docs/reference.md): queries, gate-level, VHDL, result limits
- [Browser schematic](https://github.com/keplertech/naja-scope/blob/main/docs/schematic.md): view and export schematics (optional)
- [Client setup](https://github.com/keplertech/naja-scope/blob/main/docs/clients.md): Claude Code, ChatGPT, pip
- [Release notes](https://github.com/keplertech/naja-scope/releases)
- [Development](https://github.com/keplertech/naja-scope/blob/main/CONTRIBUTING.md)

Requires Python 3.10+ on Linux, macOS or Windows.

## Feedback

Did it fail on your design, or give a wrong answer?
[Open an issue](https://github.com/keplertech/naja-scope/issues) or write to
[contact@keplertech.io](mailto:contact@keplertech.io).

Licensed under [Apache-2.0](https://github.com/keplertech/naja-scope/blob/main/LICENSE).
