# TGraph on latest naja main after #518 constructor rework (2026-11-04)

Upstream naja main `51bc5e3a`, three commits past
[the previous evaluation](tgraph-latest-naja-2026-11-03b.md) (`c56d46d`):
- #514, an SNL content-hashing API (not TGraph);
- #518, "tgraph updates";
- #519, a TBB build fix.

The same isolated clone was rebuilt and reconfigured; the engine reports git
hash `51bc5e3a`, version still 0.7.34.

This is the first evaluation that uses the **shipped** `TSNLGraphConstructor`
on every design. My relaxed copy is no longer needed. The harness is
`internal/eval/tgraph-cdc/v2/shim3.cpp` (`build3.sh`, `TG_SHIM=libshim3.dylib`),
which also prints the coverage report. The c56d46d outputs are kept in
`v2/results_c56d46d/`.

## What #518 changes

- `TSNLGraphConstructor` now builds from a processed DNL. It has a default
  constructor, `construct()` (the active DNL of the universe top) and
  `construct(const DNLFull&)`. The old `TSNLGraphConstructor(SNLDesign*)` form
  is gone. This is a source-breaking change for SDK users.
- Unsupported elements no longer throw. They are recorded in
  `getCoverageReport()` / `getCoverageCounts()`. Each entry has an occurrence,
  a model, a reason (`Memory`, `InOut`, `Blackbox`, `UnsupportedLatch`,
  `MultipleDrivers`, `IncompleteModeling`, `AmbiguousClockGate`), a treatment
  (`Opaque`, `Approximated`, `Bidirectional`, `AllDrivers`) and a detail
  string. There is no strict mode.
- DB0 memories are modeled as clocked state, and fully modeled memories are not
  reported.
- Plain latches are level-sensitive state without time borrowing, reported as
  `Approximated`. The propagator accepts them.
- NLClock declarations are imported per hierarchy occurrence, through a new
  `TGraph::createClock(const NLClock&, nodes)` overload, and `TClock` exposes
  `getNLClock()` and `getSeeds()`. No clock relations are inferred.
- Tests: 102 of 102 pass (was 83).

## Results

### Micro-benchmarks (34 earlier cases + 7 step-1 reproducers)

All 32 cases that built on c56d46d give identical results. The two that were
fatal now build:

| Case | Ground truth | 51bc5e3 |
|---|---|---|
| c09 async FIFO with memory | wr ↔ rd crossings | **builds**: w → r and r → w, 10 endpoints |
| c12 inout | no throw | **builds**; InOut and MultipleDrivers reported |
| s1 FIFO, async-read memory | `rdata_q.D` w → r | **correct**, 8 endpoints, no coverage entries |
| s1 FIFO, registered write data and read address | w (memory) and r (address) → r | **correct**, `w,r → r` |
| s1 sync-read memory on one clock | no crossing | **correct** |
| s1 top inout | no throw; `io` drives `q` | **correct**, reported |
| s1 plain latch on a, data from b | b → a at the latch D | **correct**, 1 `UnsupportedLatch`/`Approximated` |
| s1 2-bit latch next to a recognized ICG | b → a; gate recognized | **correct** |
| s1 blackboxed PLL, seeded on its output | q clocked by the seed | **correct** (after a harness seeding fix) |

Reporting detail: a module blackboxed by the frontend
(`blackbox_unknown_modules`) has only InOut ports. It is therefore reported as
`InOut` + `MultipleDrivers` (its inout input shares a net with the driving
port), not as `Blackbox`.

### svgap witnesses

44 designs. 42 are identical to all earlier builds, with an empty coverage
report. `uninitialized_memory/unsafe` used to be fatal on memory; it now builds,
with no crossing, which is correct for one clock. `uninitialized_memory/safe`
still fails in the SystemVerilog frontend ("unsupported initial memory
initialization ... expected a constant for-loop fill"), as on every earlier
build.

### Real designs (shipped constructor)

| | CVA6 RV32 | CORE-V-MCU, latch ICGs | + camera seed |
|---|---|---|---|
| `construct()` | **ok**, 33.9 s | **ok**, 11.2 s | ok, 11.9 s |
| Coverage | 19 `Blackbox` (`tc_sram_wrapper` ×16, `unread` ×3) | 27 `InOut`, 1,997 `MultipleDrivers`, 1 `UnsupportedLatch` | same |
| Nodes / edges | 5.01M / 9.34M | 2.24M / 6.00M | |
| Propagation | ok, 9.5 s | **REJECTED: enabled combinational cycle** | rejected |
| After explicit `TLoopBreaker` | n/a | 53,011 edges cut | 53,011 cut |
| Crossing endpoints | 0 | 7,428 (relaxed copy: 7,362) | 7,699 (7,633) |
| 2FF-shaped / direct | | 263 / 235 | 273 / 244 |
| `unclockedFlopClockPins` | 0 of 831 | 43 | 20 |
| Generated / control arcs | 0 / 0 | 3 / 5 | 3 / 5 |

**CVA6 is the first real design that goes end to end through the shipped
constructor**, with results identical to the relaxed copy (0 crossings,
831 of 831 clock pins). Its 19 `naja_mem` instances are now modeled and not
reported.

**CORE-V-MCU regressed from "fatal" to "builds, but propagation rejects it".**
The cycles are all net edges between same-named pins of sibling blackboxed
macros. Examples:
- `clk_i` and `rst_ni` between the six `l2_ram_multi_bank` SRAM banks;
- `A` among `TPRAM_WRAP` instances;
- supply pins `PB`, `NB`, `VSSC`, `VDDC_FPGA` on the eFPGA.

These macros are unknown modules, so every pin is InOut. The constructor treats
every inout pin on a net as both a driver and a load (`Bidirectional` /
`AllDrivers`). Two inouts on one net then form a two-edge cycle, and 1,997 such
nets exist. That is why the coverage report lists 1,997 `MultipleDrivers`
entries, mostly on `TPRAM_WRAP` (912), `A2_design` (752) and
`l2_ram_multi_bank` (316). The 11-02 relaxed copy did not hit this, because it
kept inout pins as plain loads.

Treated lossily with an explicit `TLoopBreaker`, the result is consistent with
the earlier relaxed census. The only difference is +66 endpoints in
`io_generic_fifo` (30 → 96): its memory read paths, previously opaque and now
modeled. But a caller must not need a lossy cut to analyze a real SoC.

## What naja still needs (step 1 is not complete)

1. **Inout pins of opaque cells must not form net cycles.** For example:
   - an opaque cell's inout pin is a load, plus a source only when nothing
     else drives the net or when the caller seeds it;
   - or nets are modeled through a hub, so that inout ↔ inout does not create
     a combinational cycle.

   CORE-V-MCU must propagate without `TLoopBreaker`, and a clock seeded on a
   blackbox output (PLL) must keep working.
2. **Classify frontend-blackboxed modules as `Blackbox`**, not
   `InOut` + `MultipleDrivers`, so the coverage report says what happened.
3. **The cycle error should name the cycle** (still "no edges were disabled",
   with no location).

Unchanged from earlier reports: no Python binding, no clock relations, no
async-reset and input-domain endpoints, and no source/destination register
query. Release notes must now also cover the constructor API change (DNL,
default constructor, coverage report).

No naja, svgap or naja-scope source was changed, and nothing was committed,
pushed or published.
