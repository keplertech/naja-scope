# TGraph Python timing API, naja main after #521 (2026-11-05)

Upstream naja main `dcc89285`, one commit past
[the previous evaluation](tgraph-latest-naja-2026-11-04b.md) (`27343fa`): #521,
"add python interface to manipulate timing CDC infos". The same isolated clone
was rebuilt; the version string is still 0.7.34.

The C shim is no longer needed. The new harness,
`internal/eval/tgraph-cdc/v2/pyrun.py`, uses only `from najaeda import naja`.
Clocks are declared with `NLClock.createPrimary`. The script then calls
`top.analyzeTiming()` and reads the driving and receiving clocks at each
capture endpoint. It applies the same crossing rule as `shim3`: both sets are
nonempty and their union has more than one domain.

## What #521 adds

- **Design-level analysis:** `SNLDesign.analyzeTiming()` builds and propagates
  a private context owned by the design. The design then exposes:
  - `getClockDomains()`;
  - `getCaptureEndpoints()`, a list of `SNLOccurrence`;
  - `getTimingCoverageReport()` / `getTimingCoverageCounts()`;
  - `getTimingDiagnostics()`: unclocked clock pins, generated clocks and clock
    controls.

  No graph, nodes or edges are exposed.
- **Occurrence queries:** `SNLOccurrence.getDrivingClocks()`,
  `getReceivingClocks()` and `getWaveformClocks()` return frozensets of
  `SNLClockDomain`. They work on terminals and bit nets. Split inout roles are
  merged.
- **Clocks only through `NLClock`.** `SNLClockDomain` is one occurrence of a
  declaration. A model-level declaration gives one domain per instance.
  Generated declarations are kept, but domains are never merged because they
  are related.
- **Generated clocks:** NLClock generated clocks now derive their period and
  waveform from the master on every read; `setWaveform` on a generated clock
  raises.
- **Cycle error:** `SNLTimingCycleError` (a `RuntimeError`) carries
  `occurrence`, `description` and `role`.
- **Lifetime:** any raw netlist edit, including a clock declaration, makes the
  analysis stale. Stale queries and old domain objects raise until
  `analyzeTiming()` is called again.
- **Tests:** tgraph 112 of 112, NLClock C++ 22 of 22, and Python bindings 237 of
  237 pass.

## Results: Python API vs the C++ shim on 27343fa

| Set | Compared | Result |
|---|---|---|
| Micro-benchmarks (41 + 4 inout) | analysis ok or cycle, endpoints, no-launch, crossings, unclocked, crossing pairs | **45 of 45 identical** |
| svgap witnesses | crossings, unclocked, status | **44 of 44 identical** |
| CORE-V-MCU, 5 seeds | 28,926 endpoints, 3,491 no-launch, **7,428 crossings**, 18 pairs | identical |
| CORE-V-MCU + camera seed | 7,699 crossings, 23 pairs, 20 unclocked | identical |
| CVA6 RV32 | 33,931 endpoints, 0 crossings | identical |

Timing:

| | `analyzeTiming()` | Endpoint queries | Total process, peak RSS |
|---|---|---|---|
| CORE-V-MCU | 15.2 s | 0.10–0.14 s for 28,926 endpoints | 25 s, 2.56 GB |
| CVA6 | 36.0 s | 0.17 s | 50 s, 2.75 GB |

The analysis time is about the C++ construct-plus-propagate time.

Checks of the documented behavior, on a small two-instance design:
- **PLL on a blackbox:** an `NLClock` on the blackbox model's `clk_o` seeds it
  (s2_bb_shared, s2_bb_hier).
- **Shared model:** a declaration on a model used twice gives 2 domains.
- **Stale analysis:** after a new declaration, queries and old domain objects
  raise "Stale timing analysis".
- **Cycle error:** the exception's `occurrence` gives the instance and model
  (`nand_2`), even though `description` still reads `<inst:0>.<term:0>`.
- **Generated clocks:** `div2 = createGenerated(clk, /2)` is a separate domain,
  so `clk → div2` counts as a crossing even though `isSynchronousWith` is true.
  This matches the documentation: relations are not applied yet.

## Remaining gaps

1. **Crossing query by register pair.** Only per-endpoint domain sets are
   available. There is no source-register trace from a capture endpoint to its
   launching flops, and no synchronizer-shape detection. My shim computed both
   in C++, and a Python checker would have to walk the netlist itself.
2. **Clock relations.** Synchronous or related clocks are still reported as
   crossings. This includes a declared generated clock and its master, and the
   3 inferred uDMA dividers. A crossing rule should use `isSynchronousWith` or
   explicit clock groups.
3. **Async-reset and input-domain endpoints.** Async reset pins are excluded
   from endpoints, so svgap witness c10 cannot be checked. Inputs and
   blackbox-driven data have no domain: CORE-V-MCU has 3,491 no-launch
   endpoints, and none can be told apart from constants.
4. **NLClock sources are model terminals only.** A clock cannot be declared on
   one instance occurrence or on an internal net, for example a pad-mux output.
5. **Cycle description text** for unnamed instances. The occurrence attribute
   works around it.
6. Release notes for #515–#521 and a version bump.

No naja, svgap or naja-scope source was changed, and nothing was committed,
pushed or published.
