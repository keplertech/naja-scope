# TGraph on latest naja main after #520 inout support (2026-11-04)

Upstream naja main `27343fa7`, one commit past
[the morning evaluation](tgraph-latest-naja-2026-11-04.md) (`51bc5e3`): #520,
"inout support". The same isolated clone was rebuilt; the engine reports git
hash `27343fa7`, version still 0.7.34. Harness: `internal/eval/tgraph-cdc/v2/`
(`shim3.cpp` built with `-DTG_HAS_SPLIT`, which also prints the construction
statistics and the cycle node). The 51bc5e3 outputs are kept in
`v2/results_51bc5e3/`.

## Verdict

#520 closes step 1. CORE-V-MCU now propagates **without `TLoopBreaker`**. Its
CDC result is identical to the earlier lossy run: all 82 crossing groups match.
So the 53,011 edges cut before were only fake net cycles. All micro cases and
svgap witnesses are unchanged or correct, and CVA6 is unchanged.

## What #520 changes

- Inout pins of opaque cells, and inout pins on nets with several drivers, are
  split into a load node (the original ID) and an appended drive node. Other
  terminals keep one node.
- Net edges go from every drive role to every other pin's load role. There is
  no edge from a pin's drive role to its own load role. A modeled cell's arcs
  target the drive role.
- Hierarchical inout bindings merge both net partitions into one
  equipotential, so one node pair serves the port at both levels.
- API:
  - `TNodeProxy::Role {Single, Drive, Load}`, `getRole()`, `getDescription()`;
  - `TSNLGraphConstructor::getDriverNode()` (`getNode()` returns the load
    role);
  - `TSNLGraphConstructor::createClock(name, occurrence)`;
  - `getConstructionStats()` returns split pins, connectivity edges, the
    largest net, and the number of nets over 1M edges.

  `TGraph::createClock` on a load node seeds its paired driver.
- Coverage: an opaque cell with inout pins is one `Blackbox` entry, with its
  inout pin count in the detail. `MultipleDrivers` counts only modeled
  drivers. `InOut` details name the roles.
- `TClockPropagator::CycleError` (derived from `std::logic_error`) gives the
  node ID, description and role of a node on the rejected cycle, not of a node
  downstream of it.
- Tests: 112 of 112 pass (was 102). Ten tests were added. Existing assertions
  changed only where they encoded the old model: the hierarchical `io` edges,
  and the `Blackbox`/`InOut` counts.

## Results

### Micro-benchmarks

The 34 earlier cases and the 7 step-1 reproducers give identical crossings.
The differences are in reporting only:
- inout coverage details now read `io (load), io (drive)`;
- the c11 cycle rejections now name a node.

New inout reproducers (`rtl/s2_*.sv`, raw output
`v2/results/micro_step1.out`):

| Case | Ground truth | 27343fa |
|---|---|---|
| s2_bb_shared: `sram` ×2 and `pll` blackboxed, sharing `clk`/`rst_n`; `q2` on `u_pll.clk_o` samples `q1` | no cycle; c → p at `q2.D` | **correct**; 3 `Blackbox`, no `MultipleDrivers` |
| s2_bb_pair: two blackboxes sharing every pin; a flop samples them | no cycle | **correct**; the endpoint has no launch clock |
| s2_bb_hier: blackbox pad behind a hierarchical inout; PLL in a wrapper, seeded by model name | no cycle; q on the seed | **correct**; one pair per hierarchical port |
| s2_tristate: `io = oe ? o : 'z`, sampled on b | a → b at `q.D` | **correct** |
| s1_bb_pll (was InOut + MultipleDrivers) | q on the seed | **correct**; now 1 `Blackbox` |

### svgap witnesses

All 44 are identical to 51bc5e3.

### Real designs

| | CVA6 RV32 | CORE-V-MCU, latch ICGs | + camera seed |
|---|---|---|---|
| `construct()` | 28.8 s | 12.3 s | 11.9 s |
| Coverage | 19 `Blackbox` | 14 `Blackbox`, 13 `InOut`, 1 `UnsupportedLatch` (was 2,025 entries) | same |
| Split pins | 0 | 5,727 | 5,727 |
| Connectivity edges, largest net | 3.29M, 1,055 | 1.44M, 105,950 | same |
| Nodes / edges | 5.01M / 9.34M | 2.25M / 6.00M | |
| Propagation | ok, 5.9 s | **ok, 1.9 s, no cuts** | ok, 1.8 s |
| Crossing endpoints | 0 | 7,428 | 7,699 |
| 2FF-shaped / direct | | 263 / 235 | 273 / 244 |
| `unclockedFlopClockPins` | 0 of 831 | 43 | 20 |

The 14 `Blackbox` entries name the real macros:
- the eFPGA;
- the boot ROM;
- interleaved RAM ×4 and private RAM ×2;
- `sram512x64` ×6.

The 13 `InOut` entries are eFPGA supply pins at two hierarchy levels, and the
`apb_pll` stub's supply pins. Splitting adds 5,727 nodes and almost no edges
(6,003,508 vs 6,003,504).

## Remaining gaps

1. **Cycle names for unnamed instances.** The c11 rejection reads
   `<inst:0>.<term:0> (single)`. Anonymous assign or gate instances need the
   model name, or a source location, to be findable.
2. **Blackbox-driven data is not labeled.** At s2_bb_pair, the endpoint has an
   empty launch mask, the same as a constant input. It is visible but not
   distinguishable. This belongs with the input-domain endpoint work.
3. Unchanged from earlier reports:
   - no Python binding;
   - no clock relations;
   - no async-reset or input-domain endpoints;
   - no source/destination register query.

   Release notes must cover #515–#520 (the constructor API, roles,
   `CycleError`, and getting the driver role through the proxy). The version
   string is still 0.7.34.

No naja, svgap or naja-scope source was changed, and nothing was committed,
pushed or published.
