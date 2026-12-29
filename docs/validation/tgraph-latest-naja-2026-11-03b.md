# TGraph on latest naja main after #517 clock mux (2026-11-03)

Upstream naja main `c56d46d3`, one commit past
[the morning evaluation](tgraph-latest-naja-2026-11-03.md) (`b16d240`): #517,
"Clock mux". The same isolated clone was rebuilt and reconfigured; the engine
reports git hash `c56d46d3`, version still 0.7.34. Harness:
`internal/eval/tgraph-cdc/v2/`. The shim now also prints
`Result::controlStateArcs` (`TG_DEFS="-DTG_HAS_GENERATED_CLOCKS
-DTG_HAS_CONTROL_ARCS"`). `relaxed2.inc` was regenerated from the changed
constructor. The b16d240 outputs are kept in `v2/results_b16d240/`.

## Verdict

#517 closes c06e, the last silent derived-clock case found so far. TGraph
clock propagation now handles every derived-clock and clock-gate micro-case,
either correctly or with an explicit report. No regression was found on the
older cases, the svgap witnesses or the real designs.

The remaining blockers are outside the propagator: no Python binding, and a
shipped constructor that aborts on memories and inouts.

## What #517 changes

- `TSNLGraphConstructor` classifies DB0 `mux2` arcs: data arms are
  `TEdge::Kind::ClockPass`, and the select is `DataOnly`.
- At a `ClockPass` arc, any classifiable source (seed or sole Q) is admitted
  and the origins are unioned, so a Q alongside a seed now propagates.
  Elsewhere, seeds still dominate Qs, and distinct Qs are ambiguous.
- `Result::controlStateArcs` lists C→Q arcs whose Q reaches a clock cone
  through a `DataOnly` input or is suppressed at a seeded merge. The header
  says this is conservative and not proof of enable function. A
  gate-decomposed or custom mux is not recognized and lands in this report.
- No existing assertion was removed. Ten tests were added: 83 of 83 pass
  (was 73).

## Results

### Micro-benchmarks

All 20 original cases and the 10 derived-clock cases from the morning give
identical crossings and unclocked counts, except c06e, which is now fixed.
The control report adds information without changing results:
- c07, the foreign enable on a plain AND, lists 1 control arc.
- c18, the clock-gate feedback, lists 3 control arcs. These are the enable
  flops, and their waveforms stay clean.

| Case | Ground truth | b16d240 | c56d46d |
|---|---|---|---|
| c06e `sel ? div : b_clk` | q {a, b}, b → a | q {b}, **silent** | **correct**, 1 generated arc |
| c06k `sel_q ? a_clk : b_clk`, select is an a-domain flop (new) | q {a, b}, select is control | | **correct**, 1 control arc |
| c06m `sel ? da : db`, two dividers (new) | q {a, b}, b → a | | **correct**, 2 generated arcs |
| c06n 4-way `case` clock select with a divider arm (new) | q {a, b}, b → a | | **correct** |
| c06l AND/OR-decomposed mux with a divider arm (new) | q {a, b}, b → a | | q {b}, crossing missed, **reported** as 1 control arc |
| c06f two dividers XORed | ambiguous | reported unclocked | unchanged |
| c06i divided clock AND-gated by an enable flop | q on a | reported unclocked | unchanged |

c06l and c06i are the remaining known limits, and both are visible in `Result`.
Nothing is silent among the 34 cases.

### svgap witnesses

44 designs, identical to b16d240, eded55c and 0.7.34.

### Real designs

| | CVA6 RV32 | CORE-V-MCU, OR-modeled clock mux | CORE-V-MCU, latch ICG + DB0 mux | + camera seed |
|---|---|---|---|---|
| Shipped constructor | fatal (memory) | fatal (inout) | fatal (inout) | |
| Generated clock arcs | 0 | 0 | **3** | 0 |
| `controlStateArcs` | 0 | 5 | 5 | 5 |
| `unclockedFlopClockPins` | 0 of 831 | 43 | 43 | 20 |
| Crossing endpoints | 0 | 7,362 | 7,362 | 7,633 |
| Propagation | 8.6 s (two reruns; one outlier at 11.9 s) | 2.2 s | 2.8 s | 2.3 s |

In the ICG variant, the 3 generated arcs are the uDMA `udma_clk_div_cnt`
dividers of SPI master ×2 and SDIO, behind `pulp_clock_mux2`
(`~r_clockout_mux ? s_clk_out_div : clk_i`). Their mux selects (3, in
`udma_clkgen`) and 2 select bits in `apb_soc_ctrl` are reported as control.
The divided clocks inherit `soc`, so there are no new crossings, and the
endpoint counts are unchanged.

The "clean" variant's stub models `pulp_clock_mux2` as `clk0_i | clk1_i`.
There the same dividers merge with `clk_i` at an OR gate, so they are reported
as control, as documented. This is a harness modeling choice, not an engine
defect. The clean stub should switch to a real `?:` mux.

## Before publishing

1. **Derived clocks:** done for DB0 muxes. The known limits are documented
   in the header and visible in `Result`: decomposed muxes, two-Q merges, and
   divided clocks gated by a plain AND.
2. **Release notes:** still needed. Cover:
   - cycles throw;
   - `run()` returns `Result`, now with `clockOrigins`,
     `unclockedFlopClockPins`, `generatedClockStateArcs` and
     `controlStateArcs`;
   - `createCaptureEdge` takes a kind;
   - C→Q is crossed only for generated clocks;
   - DB0 mux arcs carry `ClockPass`/`DataOnly` kinds.

   SDK users must rebuild.
3. **Plain AND foreign enable:** documented known limit (since b16d240).
4. **Version string:** still 0.7.34.

Still open: no Python binding, a fatal constructor on memories, inouts and
blackboxes with no coverage report, `NLClock` not connected to `TClock`, no
clock relations, async paths, input domains or register-pair query.

No naja, svgap or naja-scope source was changed, and nothing was committed,
pushed or published.
