# Examples: guided tours

This folder contains tiny, self-contained designs and scripted tours that ask
naja-scope the kind of questions an AI agent asks — and show the small, exact
answers it gets back:

- **RTL** — [`uart.sv`](uart.sv) + [`walkthrough.py`](walkthrough.py): a small
  SystemVerilog UART transmitter.
- **Gate-level** — [`stdcells.lib`](stdcells.lib) + [`counter2.v`](counter2.v) +
  [`gate_level.py`](gate_level.py): a post-synthesis structural netlist driven
  by a Liberty cell library (see [below](#gate-level-a-synthesized-netlist)).
- **CVA6** — [`cva6_demo.sh`](cva6_demo.sh) + [`cva6_demo.py`](cva6_demo.py): the
  same tour against [CVA6](https://github.com/openhwgroup/cva6), a production
  RISC-V core, cloned on demand (see [below](#cva6-a-real-production-core)).
- **CORE-V-MCU** — [`core_v_mcu_demo.sh`](core_v_mcu_demo.sh) +
  [`core_v_mcu_demo.py`](core_v_mcu_demo.py): the same tour against
  [CORE-V-MCU](https://github.com/openhwgroup/core-v-mcu), OpenHW Group's
  RISC-V microcontroller — a multi-vendor SoC with FuseSoC-managed sources and
  undelivered hard macros, cloned and resolved on demand (see
  [below](#core-v-mcu-a-multi-vendor-soc)).

## RTL tour

The UART tour ([`walkthrough.py`](walkthrough.py)) loads
[`uart.sv`](uart.sv) and asks a handful of real design questions.

## Run it

From a checkout (after `pip install -e .` or `pip install naja-scope`):

```sh
python examples/walkthrough.py
```

The same answers are pinned by
[`tests/test_examples_walkthrough.py`](../tests/test_examples_walkthrough.py),
which loads this exact `uart.sv` — so this tour can't drift from how the tools
actually behave.

## The design

`uart.sv` is a small UART transmitter: a top module `uart_top` instantiating
`uart_tx`, which contains a 4-state FSM, a shift register, two `counter`
instances (different parameterizations), and a registered serial output `tx_o`.

## What the tour shows

**1. Load once, then ask many questions.**

```
loaded: top=uart_top  direct children=1  ports=6
```

**2. "What's the top-level hierarchy?"** → `get_hierarchy`

```
- uart_top  [uart_top]  (examples/uart.sv:98-109)
  - u_tx  [uart_tx]  (examples/uart.sv:106-108)
```

**3. "What drives the registered output `tx_o`?"** → `get_drivers`

```
driver model : naja_dff  (sequential=True)
output pin   : Q
source       : examples/uart.sv:93-94
```

No guessing across hierarchy — the actual flop that drives the port, with its
exact source line.

**4. "Show me the RTL behind that flop."** → `get_source`

```systemverilog
always_ff @(posedge clk or negedge rst_n) begin
  if (!rst_n) tx_o <= 1'b1;
  else        tx_o <= tx_next;
end
```

**5. "What feeds the FSM next-state logic?"** → `trace_cone` (fan-in)

```
pins in cone      : 172
cells in cone     : 21
by kind           : {'internal': 150, 'flop': 18, 'root': 2, 'ports': 2}
register frontier : 3 flop(s)
black boxes       : 0   (cone fully traversed the combinational logic)
```

Each question is three to four small calls — no source dump, no scrolling
through files, and the agent's context stays tiny.

## Using it from your AI assistant

Instead of running the script, point your MCP client at the server and ask in
natural language:

> *"Load `examples/uart.sv` with top `uart_top`, then tell me what drives
> `tx_o` and show me the RTL behind it."*

See the [top-level README](../README.md) for client setup
(`claude mcp add naja-scope -- naja-scope-mcp`).

## Gate-level: a synthesized netlist

naja-scope is not only for RTL. Point it at a **structural Verilog netlist**
plus the **Liberty library** that defines its standard cells, and you navigate
the gates the same way.

[`counter2.v`](counter2.v) is a 2-bit counter built entirely from cells
(`INV`, `XOR2`, `DFF`) defined in [`stdcells.lib`](stdcells.lib) — what a design
looks like *after* synthesis: no `always` blocks, no operators, just wired-up
instances.

```sh
python examples/gate_level.py
```

The tour loads the library first, then the netlist, and shows:

```
loaded: top=counter2  cells=4  ports=3
cells : {'DFF': 2, 'INV': 1, 'XOR2': 1}        # get_module_card
q1 driven by: counter2.u_ff1  model=DFF pin=Q  # get_drivers
fan-in of u_ff1.D stops at cells: u_ff0, u_ff1 # trace_cone
```

Two calls to load (`load_liberty`, then `load_verilog`), then the same
`get_hierarchy` / `get_module_card` / `get_drivers` / `trace_cone` tools as on
RTL. The flops are opaque library cells, so a fan-in cone stops at them as its
cell (black-box) frontier. A gate netlist carries no SystemVerilog source info,
so `get_source` has nothing to point at here — gate-level is about structure and
connectivity. [`tests/test_examples_gate_level.py`](../tests/test_examples_gate_level.py)
pins these answers.

From your AI assistant, in natural language:

> *"Load the Liberty library `examples/stdcells.lib`, then the gate netlist
> `examples/counter2.v`, and tell me what cells it's built from and what drives
> `q1`."*

## CVA6: a real production core

`uart.sv` and `counter2.v` are tiny on purpose — easy to read end to end. To
see naja-scope on something that actually needs it, [`cva6_demo.py`](cva6_demo.py)
runs the same kind of tour against [CVA6](https://github.com/openhwgroup/cva6),
a production RISC-V core. The demo pins upstream `main` revision
`c6ef9a6b53272c1e708ef2ba85229a57eb4a4f4f` (checked 2026-12-04), with
its pinned submodules and the HPDcache patch required by CVA6's own
`flows/repo_config/dependencies.yml`. It uses najaeda 0.8.5 or newer.

```sh
./examples/cva6_demo.sh
```

The default is RV64/Sv39 `profile_rva20s64`, elaborated at the upstream
`cva6_example_axi` top, which supplies the core's configuration and bus types.
For an RV32/Sv32 tour:

```sh
TARGET_CFG=summit_saentis ./examples/cva6_demo.sh
```

To select another revision, use `CVA6_REF` (a commit, tag, or branch). The
latest release remains v5.3.0; the historical tour still works with
`CVA6_REF=v5.3.0`, using `cv64a6_imafdc_sv39` and top `cva6`.

Existing checkouts are reused without changing their revision, initializing
submodules, or applying patches:

```sh
CVA6_REPO_DIR=~/WORK/cva6 ./examples/cva6_demo.sh
```

Prepare such a checkout with CVA6's dependency setup first. The wrapper
checks whether the required upstream HPDcache patch is already applied and
fails with instructions if preparation is missing. Fresh demo clones apply
only that bundled upstream patch; there are no local engine or RTL fixes.

It shows:

- **The pipeline and cache split** — the configured core now contains
  `cva6_pipeline` and `cva6_hpdcache_subsystem`. The tour resolves wrapper and
  generate instances by model, retaining the returned paths.
- **Hierarchy with glue counted separately** — the RV64 pipeline has nine
  submodules and two primitive leaves, with 2,427 assigns hidden. RV32
  `summit_saentis` disables performance counters: eight submodules, five
  primitive leaves and 1,818 assigns. Exact models and pagination are checked.
- **A divider register and its RTL** — `get_drivers` resolves `state_q` to
  its async-reset flop in `serdiv.sv`; `get_source` retrieves that register.
- **A cross-stage cone** — `state_d` reaches CSR privilege state and the
  issue scoreboard outside EX. The full EX-stage path is compared against
  frontier paths, because `cross_hierarchy` groups at the first level below
  the top and the new upstream wrappers contain the whole pipeline.
- **A whole-port cone** — `noc_req_o` reaches HPDcache registers and external
  inputs. Both RV32 and RV64 now use HPDcache; the old write-through-cache
  AXI-adapter-only frontier is retained as an assertion for the legacy tour.

Set `CVA6_SAVE_SNAPSHOT=/path/to/new-snapshot` to save and reload a fresh
snapshot and verify its content hash. CI runs both modern configurations,
then checks all three cone/hierarchy regressions on those snapshots with
`NAJA_SCOPE_CVA6_LAYOUT=main-rv32` or `main-rv64` and
`NAJA_SCOPE_CVA6_SNAPSHOT=/path/to/new-snapshot`. The default test layout
remains `release` for the historical RV32 v5.3.0 cache.

The FPGA target `fpga_linux_cv32a6` currently fails on unsupported memory
initialization and sequential lowering in najaeda 0.8.5. It is not substituted
for `summit_saentis` or blackboxed. See the
[validation record](../docs/validation/najaeda-0.8.5-2026-12-04.md).

This is the same tour that runs in CI as a regression
(`.github/workflows/cva6-demo.yml`) — MCP-only, no agent, so it's
deterministic and free to run. To see an actual *agent* driving the same MCP
server, run [`cva6_demo_agent.sh`](cva6_demo_agent.sh) instead (defaults to
Claude Code; pluggable via `AGENT_CMD`) — that one is never run in CI.

## CORE-V-MCU: a multi-vendor SoC

CVA6 is one production core; [`core_v_mcu_demo.py`](core_v_mcu_demo.py) goes a
step further with [CORE-V-MCU](https://github.com/openhwgroup/core-v-mcu),
OpenHW Group's RISC-V microcontroller — a full SoC assembled from a dozen
vendored IP trees (`cv32e40p`, PULP-platform AXI/TCDM, an eFPGA fabric) under
FuseSoC, plus 12 technology hard macros (SRAMs, a PLL, clock-gate cells, the
eFPGA fabric itself) that the open-source build intentionally leaves
undelivered.

CORE-V-MCU's sources aren't a flat file list — FuseSoC resolves the vendored
IP tree, include paths, and defines. [`core_v_mcu_demo.sh`](core_v_mcu_demo.sh)
clones the repo at a pinned commit, runs `fusesoc --setup` (file-list
resolution only, no simulator build — `fusesoc` itself gets installed into a
throwaway venv, nothing to set up by hand), normalizes that file list into
something naja-scope's SystemVerilog frontend reads directly, and loads it
with `allow_unknown_designs=True` so the 12 hard macros become blackboxes
instead of failing the load:

```sh
./examples/core_v_mcu_demo.sh
```

Or point it at a checkout you already have:

```sh
CORE_V_MCU_REPO_DIR=~/WORK/core-v-mcu ./examples/core_v_mcu_demo.sh
```

It loads directly from the raw multi-file SystemVerilog — no verilator
pre-flattening step — in about 10 seconds, and shows:

- **The blackbox set, exactly** — the 12 undelivered hard macros
  (`QL_eFPGA_ArcticPro2_32X32_GF_22_Arnold2`, `apb_pll`, `sram512x64`, the
  clock-gate/mux/inverter cells, ...) resolve as `AutoBlackBox` models instead
  of failing the load — matching naja core's own `core_v_mcu` regression case
  reference list exactly.
- **Design scale** — 303,020 flattened leaf instances, 6,588 sequential
  instances and 320 distinct elaborated module variants with najaeda 0.8.5,
  in one `get_stats` call. Word-wide native primitives count as one instance.
- **A clock net traced through renamed ports** — a `pulp_sync_wedge` CDC
  synchronizer buried six levels deep in the eFPGA subsystem has a `clk_i`
  pin; `get_loads` resolves the electrical net it sits on (not a text match)
  across every hierarchy boundary it crosses — the pin is called `clk_i` here,
  `clk` there, `sys_clk_i` three levels up — and finds it's the SoC's
  distributed system clock: 1,724 connections spanning timers, µDMA, L2
  memory, the eFPGA subsystem, and the PLL macro itself. No grep across ~370
  files could assemble that, because there's no single string to search for.

This is the same tour that runs in CI as a regression
(`.github/workflows/core-v-mcu-demo.yml`) — MCP-only, no agent. To see an
actual *agent* driving the same MCP server, run
[`core_v_mcu_demo_agent.sh`](core_v_mcu_demo_agent.sh) instead (defaults to
Claude Code; pluggable via `AGENT_CMD`) — that one is never run in CI.
