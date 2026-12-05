# najaeda 0.8.5 and CVA6 main `c6ef9a6` — 2026-12-04

Environment: macOS arm64, CPython 3.11, published PyPI najaeda 0.8.5 wheel,
raw engine `getGitHash()` = `336405c`. naja-scope 0.3.0 candidate requires
najaeda >=0.8.5. naja-schematic 0.4.0 is unchanged (it does not use
`LogicCone`). No publication was performed.

## Upstream changes that affect naja-scope

najaeda 0.8.4..0.8.5 (naja `v0.8.4..v0.8.5`, 16 commits). Relevant:

- **#593 LogicCone per-term paths.** Nodes are crossed pins carrying
  `SNLInstTerm` occurrences (`getInstance()` on a cone node now returns
  `None`), arcs are followed bit by bit, and the cone is directional at
  hierarchy pins. 0.2.1's `trace_cone` returned empty frontiers on 0.8.5;
  it is adapted (see below).
- **#599 gzip inputs** in every format; **#587 Liberty `pg_pin`** recorded,
  named supply connections dropped by default.
- **#600, #596, #594, #591, #583** SystemVerilog lowering fixes; registered
  memory reads now live inside `naja_mem` (`getMemoryInterface()` read ports
  gain `clocked`, `clock`, `reset`, `mode`).
- **#588 first STA level** is C++ only (no Python binding); not exposed.

## trace_cone semantics

Ports and cell pins are traced directionally from the pin (`seed: "pin"`);
nets are traced as the whole equipotential, seeded at every driver
(`seed: "net"`); `kind="net"` selects the net when a port shares its path.
A register, black box or top input that drives the root is reported as the
frontier itself. `node_count` counts pins; `cell_count` counts leaf cells;
frontier records list reached `pins`.

UART fixture, all 250 ports, pins and nets in both directions, old code on
0.8.4 vs new code on 0.8.5: 191 identical; 54 narrower (per-bit arcs and
directional ports); 4 top inputs now report themselves in their fan-in; 1
net (`u_tx.clr_cnt`) is wider and correct: its comparator is shared with
`tx_busy` and the FSM case mux, matching `get_loads`, which 0.8.4 missed.

CVA6 v5.3.0 RV32 `noc_req_o` fan-in: identical frontier sets (41 flops, 13
input bits). CVA6 main `68f31ec` RV64 divider `state_d` (80 flops) and
`noc_req_o` (54 flops, 12 input bits): identical sets.

### Submodule port cones on CVA6

All 41 ports of `ex_stage_i` (main `68f31ec`, RV64), both directions, plus the
two demo cones, 82 cones in total: old code on 0.8.4 vs 0.3.0 on 0.8.5.

- 72 identical frontier sets.
- 4 lose one or two registers (`dtlb_miss_o`, `fetch_areq_i`, `fetch_arsp_o`
  fanin; `enable_translation_i`, `fpu_frm_i` fanout): per-bit arcs.
- `debug_mode_i` (4 registers before) and `dcache_wbuffer_empty_i` (371
  before) fan out to nothing: inside `ex_stage_i` they reach
  `branch_unit_i` and `lsu_i` ports that have no loads. 0.8.4 leaked onto
  sibling loads of the same net outside the submodule (CSR file, decoder);
  `kind="net"` gives that whole-net answer (472 registers for
  `debug_mode_i`).
- `clk_i` fanout reaches exactly 397 registers, `ex_stage_i`'s total
  sequential instance count (936 before, across the whole core).
  `commit_drop_i` drops from 321 to 120 for the same reason. These and
  `branch_valid_i` exceed the 200-entry list cap; their counts are compared.

## CVA6

Latest release still v5.3.0 (`2ef1c1b1fca419354920c5487293bc605294904e`).
`main` moved to `c6ef9a6b53272c1e708ef2ba85229a57eb4a4f4f` (2026-12-03,
~30 commits after the previous pin `68f31ec`). Its dependency file moved to
`flows/repo_config/dependencies.yml`; for core RTL it still requires only
`hpdcache-bufferable-attribute.patch`, applied in isolated checkouts. Pinned
submodules are unchanged (HPDcache `40d2897`, CVFPU `3eb6afe`).
[CVA6 #3594](https://github.com/openhwfoundation/cva6/issues/3594) remains
open with three comments.

Both revisions, in isolated scratch checkouts, pass both demo tours, fresh
snapshot save/reload with matching content hashes, and all three
cone/hierarchy regressions with their unchanged `main-rv32`/`main-rv64`
goldens. The demo pin is promoted to `c6ef9a6`. Snapshot hashes (format 1):

| Snapshot | Content hash |
| --- | --- |
| `68f31ec` RV64 `profile_rva20s64` | `9b88927fb4b4508f0322471ccd47611f7b8e7f50a9e513a69e2a3a9bd6921487` |
| `68f31ec` RV32 `summit_saentis` | `3f3b2d591d55aef5166be89008aa2cad5cdd79b955cfc83d8d3221d1ad3f1c99` |
| `c6ef9a6` RV64 `profile_rva20s64` | `fc908746df5b0af4f2d9b45d85678c16d47657194853ca105f74544b8648422f` |
| `c6ef9a6` RV32 `summit_saentis` | `e58bdc11c2cb149ce1144253d6c8abf7254cdf5c8e5a6efb943642aca1591a79` |
| v5.3.0 RV32 `cv32a6_imac_sv32` | `dd0d2c98372934510b32d9e7f0df886a747a4a5698fbbfdc9b8129b754388c03` |

The historical v5.3.0 RV32 snapshot was rebuilt from
`internal/eval/.cache/cva6-small/src-v5.3.0` and its three `release` layout
regressions pass. The cached snapshot it replaces was produced by najaeda
0.7.34 (not 0.8.4), so default `pytest` runs had been skipping these
regressions as stale; it is preserved as `snapshot-najaeda-0.7.34`. The
legacy v5.3.0 RV64 tour also passes.

`fpga_linux_cv32a6` still fails on `c6ef9a6` with the same six unsupported
elements (FPGA RAM module-body initializers in `AsyncThreePortRam`/
`AsyncDpRam`, BHT dynamic sequential storage-base replay at `bht.sv:280`,
and FPGA register-file initialization). It is not blackboxed or substituted.

## CORE-V-MCU

Same sources (pinned `4608714`), raw comparison of 0.8.4 and 0.8.5: module
multiplicities, the 12 blackboxes, 6,588 sequential instances, 320 models
and the 1,724-endpoint clock net are unchanged. Five reset `io_generic_fifo`
arrays (4 x 2x8 bits, 1 x 4x27 bits) are now inferred as async-reset
`naja_mem` cells instead of a flop, mux, table-select and vector-update each,
and their index multipliers disappear (-15 and -5 leaves). Exactly 172 bits
move from registers to memories; storage totals 34,422 bits either way.
Reviewed goldens: 303,020 leaves, 28,074 register bits, 30 memories,
6,348 memory bits; the demo also asserts the storage total.

## Tests

All non-CVA6 tests pass, including schematic integration; with the CVA6
snapshots every suite and regression above passes with no skips.
