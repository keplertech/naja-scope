# TGraph on latest naja main after #516 generated clocks (2026-11-03)

Upstream naja main `b16d240190675a078ef14fdf2b4e5497f0c8711a`, one commit past
[the 11-02 evaluation](tgraph-latest-naja-2026-11-02.md) (`eded55c`): #516,
"generated clocks". It changes only `TClockPropagator` and the tgraph tests. The
same isolated clone was rebuilt incrementally (CMake Release, Python 3.11,
macOS arm64) and reconfigured so the engine reports git hash `b16d2401`. The
version string is still 0.7.34.

Same harness as 11-02 (`internal/eval/tgraph-cdc/v2/`). The shim now also
prints the two new `Result` fields (`build2.sh` with
`TG_DEFS=-DTG_HAS_GENERATED_CLOCKS`). `relaxed2.inc` was regenerated; the
constructor source is unchanged by #516. The 11-02 outputs are preserved in
`v2/results_eded55c/`.

## Verdict

#516 closes the derived-clock regression for the common case without
reopening anything #515 fixed. A flop Q that is the only waveform source on a
clock path becomes a generated clock of its C pin. Two Qs meeting with no seed
are left unclocked and reported, and the plain-AND enable shapes keep their
waveforms clean. The new `Result` lists make the unclassified cases visible.

One shape remains silently wrong: a divided clock muxed with a primary clock
(c06e). One correction to the 11-02 report: the 23 newly unclocked CORE-V-MCU
pins were not dividers. See below.

TGraph is still unreachable from Python, and the shipped constructor still
aborts on both real designs. The blockers listed in 11-02 still stand.

## What #516 changes

- Waveform propagation crosses a C→Q arc only when that Q is the sole inferred
  waveform source on a path to a flop clock pin or a capture source. The Q's
  origin is the union of its C origins, computed as a monotone worklist fixed
  point, so feedback through Q converges without cutting edges or throwing.
- At a merge, a seeded clock wins over a Q, which treats the Q as control.
  Distinct Qs that meet with no seed are ambiguous and left unclocked.
- `Result::unclockedFlopClockPins` lists live flop clock pins with no origin.
  `Result::generatedClockStateArcs` lists the admitted C→Q arcs.
- The header now documents that a bare combinational gate does not capture an
  enable crossing (the c07 known limit from 11-02).
- `testClockFeedbackDoesNotTransmitWaveformAcrossQ` was replaced by
  `testClockFeedbackWithQAlsoUsedAsGeneratedClock`, which asserts the generated
  origin where the old test asserted none. Ten tests were added.

## Results

naja `tgraphTests`: 73 of 73 pass (was 63).

### Micro-benchmarks

All 20 cases from 11-02 give identical results except c06, whose divided
clock pin is now clocked by `clk` (1 generated arc, still no crossing). c09 and
c12 are still fatal on memory and inout. c11/c11b are still rejected as cycles.

New derived-clock cases (`rtl/c06*.sv`, raw output
`v2/results/micro_generated.out`):

| Case | Ground truth | b16d240 |
|---|---|---|
| c06b divider, foreign data | b → a at `q.D` | **correct**, 1 generated arc |
| c06c two-stage divider chain | b → a | **correct**, 2 arcs |
| c06d divider in a submodule, two instances on a and b | b → a and a → b | **correct**, per-occurrence |
| c06g divider Q also used as data | a → b at `t.D`, q on a | **correct** |
| c06h divider SCC through Q feedback | all on a, no crossing | **correct**, 2 arcs |
| c06j latch ICG on a divided clock, foreign enable | gate-control b → a | **correct** |
| c07b ICG with foreign enable | gate-control a → b | unchanged, correct |
| c06f two dividers XORed | ambiguous | unclocked, **reported** |
| c06i divided clock AND-gated by an a-domain enable flop | q on a | unclocked, **reported** |
| c06e `sel ? div : b_clk` | q on {a, b}; b → a crossing | **q on b only, crossing missed, not reported** |

c06e is the remaining silent case. The merge rule cannot tell a mux data input
(a clock) from an AND enable (control). The divider's C→Q is absent from
`generatedClockStateArcs`, and q is not unclocked, so neither list reveals the
missing mode.

### svgap witnesses

44 designs (svgap `856c583`), identical to eded55c and 0.7.34. No witness
contains a generated clock.

### Real designs

| | CVA6 RV32 | CORE-V-MCU (5 seeds) | CORE-V-MCU, latch ICGs | CORE-V-MCU + camera seed |
|---|---|---|---|---|
| Shipped constructor | fatal (memory) | fatal (inout) | fatal (inout) | |
| `hasClockCrossing()` true | 0 | 240,909 | 240,909 | |
| Generated clock arcs | 0 | 0 | 0 | 0 |
| `unclockedFlopClockPins` | 0 of 831 | 43 of 6,476 | 43 | **20** |
| Crossing endpoints | 0 | 7,362 | 7,362 | **7,633** |
| 2FF-shaped / direct | | 263 / 235 | 263 / 235 | 273 / 244 |
| Launch frontier bits | | 4,599 | 4,599 | 4,877 |
| Gates with foreign enable | | | 5 of 73 | |
| Propagation | 8.4 s (was 7.6) | 3.1 s | 1.9 s | |

CORE-V-MCU numbers are unchanged from eded55c. The CVA6 graph has 5.0M nodes
and 9.3M edges; propagation is about 10% slower, within noise for a single run.

### Correction to the 11-02 attribution

The 11-02 report said the 23 extra unclocked pins were "clocked from a flop Q
that carries `soc`" and treated them as dividers. That is wrong.

All 23 are the uDMA camera clock (`camera_if` 18, plus `udma_dc_fifo`'s
`dc_*` cells 5). It enters as `perio_in_o[36]` from `pad_control.sv`:
`(pad_mux_i[..] == 2'dN) ? io_in_i[..] : 1'b1`. The pad input has no source,
and the 2-bit pad-mux select comes from configuration flops. 0.7.34 crossed
C→Q into those selects and labeled the camera domain `soc`, which was
pollution. #515 and #516 correctly leave it unclocked, and #516 reports it.

Seeding the camera clock (`cam=@camera_if:cam_clk_i`) clocks all 23 pins. The
crossings 0.7.34 could not show then appear: `cam → soc` (8), `soc → cam` (1),
`soc,cam → cam` (254) and others. The remaining 20 unclocked pins have no
source, as on 0.7.34.

So the CORE-V-MCU drop of 8 endpoints was not lost true crossings. It was
artifacts of a mislabeled domain, and the real design has no divider shape
that #516 had to fix. The upstream prompt that cited "20 → 43" as the real-SoC
symptom was based on this misreading. Its micro-design cases were correct, and
they are what #516 tests.

## Before publishing (status of the 11-02 list)

1. **Derived clocks:** fixed for sole-Q dividers. Ambiguous and unseeded cases
   are now reported. Remaining: Q merging with a seed at a mux (c06e) is
   silent. Either use the DB0 mux function (Q on a data input is a clock, Q on
   select is control), or report Q sources demoted to control at seeded merges.
   At minimum, document it in the header next to the existing merge rule.
2. **Release notes:** still needed. Cycles throw, `run()` returns `Result`
   (which now has two more fields), `createCaptureEdge` takes a kind, and C→Q
   is crossed again only for generated clocks. SDK users must rebuild.
3. **Plain AND foreign enable:** now documented in the header as a known
   limit. Resolved for release purposes.
4. **Version string:** still 0.7.34 at `b16d240`.

Also worth a release note: an AND-gated divided clock (c06i) is reported as
unclocked rather than resolved.

Still open, unchanged: no Python binding, a fatal constructor on memories,
inouts and blackboxes with no coverage report, `NLClock` not connected to
`TClock`, no clock relations, async paths, input domains or register-pair
query.

No naja, svgap or naja-scope source was changed, and nothing was committed,
pushed or published.
