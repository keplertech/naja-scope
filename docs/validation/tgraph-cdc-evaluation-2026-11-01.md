# Naja TGraph as a CDC foundation: evaluation (2026-11-01)

Published najaeda 0.7.34 wheel, driven through its shipped `libnaja_tgraph`
and SDK headers by an in-process C shim, on designs loaded with the raw API.
No engine change. svgap at `856c583` (2026-09-28), which is 11 commits or more
ahead of the local `~/WORK/svgap` checkout. Harness and raw output:
`internal/eval/tgraph-cdc/`.

## Verdict

TGraph is the right foundation for CDC, but it is not a CDC capability yet. It
answers "which clocks reach this pin", accurately and fast, across hierarchy.
It cannot run on real designs as shipped, is unreachable from Python, and has
one confirmed soundness bug. Everything CDC-specific (register pairing,
synchronizer recognition, protocols, RDC) is still to be built.

## What was measured

### svgap witnesses (8 designs)

All 8 construct unmodified. All 6 CDC designs give the exact crossing
endpoints. Safe and unsafe variants look the same, as expected: TGraph finds
crossings, it does not judge them.

### Adversarial micro-benchmarks (19 designs, `rtl/`)

Ground truth is hand-assigned from each design's construction.

| Case | Truth | TGraph | reference-naja | reference-yosys |
|---|---|---|---|---|
| c01 crossing inside submodules | violation | found | **pass** | **pass** |
| c02 shared model, two domains | violation | found | **pass** | **pass** |
| c03 inverted destination clock | violation | found | unknown | fail |
| c04 same clock, opposite edge | no CDC | none | pass | pass |
| c05 muxed clock | a→b mode exists | a → a,b | unknown | unknown |
| c06 flop-divided clock | synchronous | none | unknown | unknown |
| c07 foreign enable on clock gate | enable crossing | wrong endpoint, polluted mask | unknown | unknown |
| c08 latch-based clock gate | no CDC | **fatal** | unknown | unknown |
| c09 gray async FIFO | safe | **fatal** (memory) | pass with gray declared | fail without gray declared |
| c10 foreign async reset | RDC violation | no crossing reported | **pass** | **pass** |
| c11b comb cycle, launch a+c | {a,c} → b | **a → b, c lost** | both found | both found |
| c12 inout | n/a | **fatal** | pass | pass |
| c13 async input port | violation if declared | none (no input domain) | pass | pass |
| c14 data-enable scheme | safe | 9 endpoints, no judgment | fail (false positive) | fail (false positive) |
| c15 reconverging synced bits | hazard | 2 endpoints, no judgment | REF-CDC-003 | REF-CDC-003 |
| c16 2FF in a submodule | safe | 1 endpoint, 2FF shape | pass (vacuous) | pass (vacuous) |
| c17 2^64 reconvergent paths | violation | found in 0.1 ms | **timeout 30 s** | fail in about 3 s |

The other variant of c11b, with the two launch flops swapped, reports a,c → b
correctly, so the loss depends on traversal order. c11 itself has one launch
clock and hides the bug. reference-yosys ran on YoWASP Yosys 0.70, because the
local native build no longer starts (missing `libtcl9.0`); svgap's documented
version is 0.66.

### Real designs

`Census` is a copy of the shipped constructor with identical rules, except that
each rejection is recorded and the cell left opaque instead of aborting. It
does not exist in naja. Compiled -O1, so its build times are indicative only.

| | CVA6 RV32 | CORE-V-MCU as loaded | CORE-V-MCU, clock cells modeled |
|---|---|---|---|
| Shipped constructor | fatal (memory) | fatal (inout) | not run |
| Nodes / edges | 5.0M / 9.3M | 2.2M / 5.9M | 2.2M / 5.9M |
| Graph build (census) | 103 s | 35 s | 61 to 70 s |
| Clock propagation | 3.5 s | 1.6 s | 4.6 to 5.0 s |
| Flop clock pins reached | 831 of 831 | **0 of 6,476** | 6,456 of 6,476 |
| Opaque leaf instances | 38 | 148 | 40 |
| Crossing endpoints | 0 | 0 | 7,370 |
| `hasClockCrossing()` true | 2,874,824 | 3 | 1,995,437 |
| Edges with truly differing masks | 0 | 0 | 240,931 |

CORE-V-MCU's zero comes from unknown modules: their 6,239 terminals are `InOut`
and carry no arcs, so the clock stops at the blackboxed PLL and clock cells.
Modeling needed one small evaluation-only RTL file (`stub_clean.sv`) and seeds
on the PLL output pins. All five seeded clocks are assumed mutually
asynchronous, which is unverified.

Reducing the 7,370 endpoints:

- 263 have the structural 2FF shape, 235 of them with no logic before the first
  stage. With no name matching they fall mainly in `dc_synchronizer`, `fifo_ctl`,
  `pulp_sync`, `edge_propagator`, `cdc_2phase`.
- The 7,370 endpoints trace back to 4,599 launch bits in **26 modules**, nearly
  all recognizable CDC sites or register interfaces.
- `dc_data_buffer` (2,032 bits) and `fifo_ram` (1,040 bits) are 67% of those
  bits. This is FIFO payload, safe only because of pointer protocol, so a
  synchronizer check alone cannot clear it.

These are structural counts. No individual crossing was adjudicated as a real
bug or as safe.

One hypothesis failed: mask pollution by clock-gate enables (c07) had zero
effect here. Gated and ungated models gave identical crossing results, with no
multi-clock pins. It stays real on the micro-benchmark but is not a priority.

## What is missing

### Engine (naja)

P0, needed for any real use:

1. **Python binding.** Nothing outside `src/tgraph` calls TGraph; a raw-API
   client cannot reach it today.
2. **Fix clock loss in comb cycles.** `TLoopBreaker` disables an edge and
   `propagateForward` skips it, so clocks entering through it are dropped
   (c11b). Union masks per strongly connected component instead, and report
   how many loops were found. `TClockPropagator::run` discards the count today.
3. **Partial graphs with a coverage report.** One unsupported cell aborts the
   whole design, and only the first error is reported. Return opaque cells and
   unreached pins as data.
4. **Blackbox modeling.** User-supplied direction, arcs and clock-cell behavior
   for unknown modules. Without it, CORE-V-MCU reaches 0 clock pins.
5. **Clock definitions on internal pins, connected to TGraph.** `NLClock`
   accepts only top terminals and never reaches `TClock`. `TGraph::createClock`
   does accept internal nodes. `TClock` has no period, master, or relation.
6. **Clock relations.** Asynchronous, exclusive and synchronous groups.
   `NLClock::isSynchronousWith` exists but is unused here. Without this, c05's
   exclusive mux cannot be told from a true crossing.

P1, needed for real coverage:

7. **Memories.** Per-port capture and launch. 19 instances in CVA6 and 25 in
   CORE-V-MCU, plus RAM macros. Opaque treatment hides any crossing through
   a dual-clock memory, including c09's data path.
8. **Latches**, at least ICG patterns and transparency.
9. **RDC.** Async pins are neither capture endpoints nor arcs to Q. CORE-V-MCU
   has 3,451 async pins, 3,191 of them clock-launched, with no way to classify
   them. c10 is invisible through the crossing API.
10. **Input domains.** An equivalent of `set_input_delay -clock` (c13).
11. **Replace `hasClockCrossing()`.** It is true 2.87M times on single-clock
    CVA6, because empty masks compare unequal. Separate real crossing, no
    launch, and no capture.
12. **Register-pair query.** Edge masks are not path-specific. Return launch to
    capture pairs, not edges.
13. **Build performance.** Likely `std::map<SNLOccurrence>`; confirm on a
    release build once the shipped constructor can finish.

P2:

14. Separate clock-network from data masks, and treat clock-gate enables as
    endpoints (c07).
15. Case analysis for static selects.

### Rule layer (svgap backend, not naja)

- Synchronizer recognition on occurrences, across hierarchy (prototype works).
- Data-enable and FIFO qualification (c14, 67% of the SoC frontier).
- Declared quasi-static signals (register interfaces).
- Reconvergence, coherence and gray checks over register groups.
- RDC rules once the engine exposes async paths.
- Waivers and source-level evidence.

naja-scope stays out of this layer, per the standing decision to consume a real
engine API rather than hand-roll clock and reset logic. It can expose the
results later.

## Proposal for svgap

1. **Bug reports now, no engine dependency.**
   - Both backends scan only top-level cells, so c01 and c02 return `pass` on
     real violations. `docs/backend-sdk.md` forbids turning unsupported coverage
     into `pass`. Until hierarchy is handled, return `unknown` when flops sit
     below the top. `reference-yosys` runs no `flatten`; adding it is the obvious
     fix but was not tested.
   - `reference-naja`'s `_trace_sequential_sources` is exponential on
     reconvergent logic (c17). It needs the fix Yosys received in issue #53.
   - c10 passes on both backends. List it in `docs/limitations.md`.
2. **TGraph domain assignment, once the P0 engine items land.** Replace
   `clock_by_net` with TGraph clock masks and keep the existing REF-CDC rules.
   This resolves the hierarchy and derived-clock `unknown` and false-`pass`
   results.
3. **New rule families** as a separate backend on the `svgap.backends` entry
   point, with `coverage()` declaring scope. No svgap core change is needed.
   Manifest additions needed: input domains, quasi-static signals, and clock
   relations beyond `asynchronous_groups`.

Fixtures c01, c02, c10, c14 and c17 are ready as new witnesses.
