# TGraph timing API after #522, STA names and structural cones (2026-11-06)

Upstream naja main `6afb9ff3`, one commit past
[the previous evaluation](tgraph-latest-naja-2026-11-05.md) (`dcc8928`): #522,
"timing updates". The same isolated clone was rebuilt; the version string is
still 0.7.34. The harness is `internal/eval/tgraph-cdc/v2/pyrun2.py`, which uses
raw naja only. Its first output block matches `pyrun.py`, computed on
`getEndpoints(check="setup")`, so it diffs directly against the #521 results
(kept in `v2/results_dcc8928/`).

## What #522 changes

- **STA/SDC names, with no aliases:**

  | #521 name | #522 name |
  |---|---|
  | `getDrivingClocks` | `getLaunchClocks` |
  | `getReceivingClocks` | `getCaptureClocks` |
  | `getWaveformClocks` | `getClocks` |
  | `getCaptureEndpoints` | `getEndpoints(check=None)` |
  | diagnostics key `unclockedClockPins` | `noClock` |

  `check="recovery"` adds the asynchronous set and reset pins as endpoints.
- **`getFaninStartpoints(withCells=True)` and `getFanoutEndpoints(withCells=True)`**
  return records as dictionaries:
  - fanin records: `launchPin`, `startpoint`, `kind` (`register`, `clock`,
    `input`, `blackbox` or `constant`), `launchClocks`, `cells`, `direct`;
  - fanout records: `endpoint`, `kind` (`register`, `recovery`,
    `clock_gating`, `clock`, `output` or `blackbox`), `captureClocks`,
    `registerClock`, `registerOutputs`, `cells`, `direct`.

  The walks mirror the launch view, including clock-network edges. Clock
  sources are startpoints. Asynchronous memory reads are followed through
  their read arcs. Per-node summaries are memoized, and materialized results
  go in a bounded cache.
- **`raw_api.rst`** documents the records, the consistency contract and an
  end-to-end depth example.
- **`SNLPath::operator<`** is faster: the shared-path size is cached.

## Validation

| Check | Result |
|---|---|
| tgraph C++ tests | 112 of 112 |
| SNL clock and path tests | 42 of 42 |
| Python binding suite, with the CTest environment | 251 of 251, including 47 timing tests |
| 45 small designs vs #521 | **45 of 45 identical** |
| 44 svgap witnesses vs #521 | **44 of 44 identical crossing counts** (re-cloned at `856c583`) |
| CORE-V-MCU, 5 seeds and + camera seed | 7,428 and 7,699 crossings, endpoint and unclocked counts identical |
| CVA6 RV32 | 33,931 endpoints, 4,781 no-launch, 0 crossings, identical; 375 recovery endpoints, none crossing |
| Consistency rules (fanin union = `getLaunchClocks`; forward/backward agreement on `cells` and `direct`) | hold on every endpoint of 44 small designs and 43 witnesses (3 designs reject a cycle; 1 witness fails to parse) |
| Fanin union on CORE-V-MCU crossings | 0 mismatches of 7,428 |

The reference design (`rtl/s3_cdc_ref.sv`) matches the expected table:
- `f1.D`: direct, depth 2, from `s.Q`;
- `y.D`: from `x.Q` through the AND, depth 1;
- `r.RN`: a direct a→b recovery crossing;
- the input and the constant are distinct `kind`s.

`rtl/s3_xor_tree.sv`, 24 diamond levels (2^24 paths), takes about 1 ms including
the cell sets.

## What the new queries show on the svgap witnesses

- **Every first stage reads "logic".** Synchronous resets are lowered as a
  `naja_mux2` in front of each D pin, so no synchronizer is `direct`.
- **A checker-side workaround works on single-bit paths.** It counts a cell as
  transparent when every side input (an input not reached from the launch pin)
  has only `input` or `constant` startpoints, standing in for
  `set_case_analysis` on `rst_n` (`scratchpad sync_probe.py`). The structure
  then separates the variants:

  | Family | safe | unsafe |
  |---|---|---|
  | synchronizer_depth (`min_sync_stages = 3`) | clean, depth 3 | clean, depth 2 |
  | pulse_crossing | depth 3 | depth 2 |
  | level_crossing | depth 2 | depth 1 |
  | comb_crossing | clean, 1 source | logic, 2 sources |
  | handshake_crossing | two crossings (request and acknowledge) | one |

- **Not separated structurally:**
  - `toggle_crossing` (needs the source feedback test, which is buildable);
  - `cdc_reconvergence` (needs a downstream merge test, which is buildable);
  - `gray_counter` (functional encoding).

  `gray_counter` and `async_fifo` stay "logic" even with the workaround: the
  reset mux is 4 bits wide (`naja_mux2__w4`), and `cells` names the instance,
  not the bit lane.
- **Reset-domain crossings:** fanout from each manifest reset port gives the
  reset group of every register output. Fanin at the destination D then flags
  `reset_domain_crossing/unsafe` (a `rst_a_n` source into a `rst_b_n` flop) and
  not `safe`.

## Large designs

### CORE-V-MCU, 5 seeds, `withCells=False`

| Phase | Time | Output |
|---|---|---|
| `analyzeTiming()` | **43.7 s** (15.2 s on #521) | |
| fanin of 7,428 crossing endpoints | 26–37 s | 6.5M records, at most 4,639 per endpoint; 870k foreign, from 4,616 launch pins |
| fanout of 20,680 distinct launch pins | 98 s | 12.4M records; slowest single query 17.6 s (353 records, an L2 RAM `rdata_o`) |
| classification and depth | 5.9 s | 242 direct crossings of depth ≥ 2 (194 at depth 2, 48 at depth 3) |
| recovery | 4.4 s | 3,173 foreign-domain async resets, all through logic |
| whole process | 274 s | 5.4 GB peak RSS |

Seven foreign startpoints are `clock` kind, meaning a clock is used as data.

### `withCells=True`

Single queries take 4–6 s on the largest cones. One 2,791-record endpoint
carries 7.2M cell memberships (36,553 distinct cells). Over all crossing
endpoints, the process reached a **74–85 GB memory footprint** and did not
finish.

### `analyzeTiming()` regression

The CPU time is real: user time is close to wall time. About 80% of the samples
are in `SNLDesignModeling::isBuf` / `isInv` / `getTruthTable`, which are
evaluated per cell occurrence, apparently for `direct`, and not cached per
model. CVA6 analysis also grew, to 147 s, but that run overlapped heavy
swapping, so only the CORE-V-MCU figure is solid.

## Remaining gaps for svgap

1. **Release.** Main is still 0.7.34. svgap needs a published wheel with
   #515–#522, and release notes with the rename table.
2. **Constant declarations, like `set_case_analysis`.** Without them,
   synchronous resets and test-mode muxes hide every synchronizer. The
   checker-side side-input workaround fails on multi-bit cells.
3. **`analyzeTiming()` regression.** Cache `isBuf`/`isInv` per model.
4. **An endpoint's own record.** `registerOutputs`, `registerClock` and the
   capture domain of a reset pin are only reachable through a source's fanout.
   That is the documented pattern, and it is the 98 s phase above.
5. **Scaling the cell sets.** Add a launch-clock filter (only 13% of records are
   foreign), and on-demand or shared cells. Fanout queries that are slow but
   small (17.6 s for 353 records) need a look.
6. Unchanged: `uninitialized_memory/safe` does not parse; clock relations;
   input domains; `NLClock` on an instance or a net; cycle text for anonymous
   instances.

No naja, svgap or naja-scope source was changed, and nothing was committed,
pushed or published.
