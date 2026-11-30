# najaeda 0.8.4 and current CVA6 — 2026-11-30

Environment: macOS arm64, CPython 3.11, published PyPI najaeda 0.8.4 wheel,
raw engine `getGitHash()` = `34cb68e`. The project dependency and both package
READMEs now require 0.8.4. The package version remains 0.2.0; no release or
publication was requested.

The optional schematic extra now requires published naja-schematic
`>=0.4.0,<0.5` (latest PyPI release checked 2026-11-30). Its najaeda minimum
is 0.8.3, satisfied by 0.8.4. After installing 0.4.0, all **205 non-CVA6
tests pass with no skips**, including browser viewer/websocket integration,
selection, tracing, annotations, snapshot lifecycle and SVG/PNG exports.
No integration changes were needed. The 208-test full-suite run below used
schematic 0.3.0; the three unchanged CVA6 tests were not repeated for this
optional schematic dependency update.

## Upstream revisions and preparation

The [latest CVA6 GitHub release](https://github.com/openhwfoundation/cva6/releases/latest)
is still v5.3.0 (`2ef1c1b1fca419354920c5487293bc605294904e`). The default
branch is now `main`, at
[`68f31ecb4d9402f8fee7152f919ee3bd9cabfec5`](https://github.com/openhwfoundation/cva6/commit/68f31ecb4d9402f8fee7152f919ee3bd9cabfec5).
Checking legacy `master` would miss the current development line.
[CVA6 #3594](https://github.com/openhwfoundation/cva6/issues/3594) remains open,
now with three comments. Its reversed RV32 part-select was fixed on main in
`cf047e89fa0fc69bc5d44df82f417bd3ef86b806`.

Isolated main checkout: `/tmp/naja-scope-cva6-20261130`. Pinned submodules:

- HPDcache: `40d2897eda70644df2eb857efd9fa573eaacafab`.
- CVFPU: `3eb6afeab2cb33f7d8689222955d0171aeb3a801`.
- Nested FPU divider: `86e1f558b3c95e91577c41b2fc452c86b04e85ac`.

Current CVA6 requires its own
[`hpdcache-bufferable-attribute.patch`](https://github.com/openhwfoundation/cva6/blob/68f31ecb4d9402f8fee7152f919ee3bd9cabfec5/verif/patches/hpdcache-bufferable-attribute.patch),
declared under `submodule_patches` in `flows/config/dependencies.yml`. Omitting
this normal upstream preparation causes 15 syntax errors: missing `bufferable`
and `mem_req_bufferable` fields. Applying the bundled patch resolves those
errors. No locally authored RTL workaround or engine patch was used.

The fetch helper now supports exact commit SHAs, applies that upstream patch
only to checkouts it creates, accepts already prepared existing checkouts,
and rejects unprepared existing checkouts without modifying them. A fresh
shallow clone and repeated setup were verified; a local regression checks
both rejection without mutation and repeated reuse after preparation.

## Configuration and hierarchy changes

The old `cv64a6_imafdc_sv39` and `cv32a6_imac_sv32` targets are absent on main.
The new demo default is `profile_rva20s64`; RV32/Sv32 coverage uses upstream
`summit_saentis`. Both elaborate at `cva6_example_axi`, whose configuration
and bus types are passed through `cva6_top` into `cva6`. Loading the bare
`cva6` top now leaves an empty configuration and is invalid.

The core contains `cva6_pipeline` and `cva6_hpdcache_subsystem`. Wrapper and
generate instance names are resolved by model rather than hardcoded.

| Configuration | Pipeline submodules | Primitive leaf histogram | Assigns |
| --- | ---: | --- | ---: |
| `profile_rva20s64` | 9 | `and_2`: 1, `not_1`: 1 | 2,427 |
| `summit_saentis` | 8 | `and_2`: 3, `not_1`: 2 | 1,818 |

The RV32 target disables performance counters. Exact hierarchy models,
counts, leaf histograms and pagination are retained as explicit separate
goldens; the historical v5.3.0 RV32 golden remains unchanged.

The divider cone still reaches CSR `priv_lvl_q` and the issue scoreboard
outside EX. With the extra upstream wrappers, the API's first-level
`cross_hierarchy` grouping covers the entire core. The tour and regression
therefore compare complete EX-stage path prefixes; the legacy assertions on
`cross_hierarchy` are also retained for the release layout.

RV64 divider `state_d`: 15,279 nodes, 80 frontier flops, no blackboxes.
RV64 `noc_req_o`: 472 seed bits, 27,562 nodes, 54 frontier flops inside the
HPDcache subsystem and 12 input port bits, no blackboxes. Unlike v5.3.0's
RV64 write-through cache, main uses HPDcache: expecting only `i_adapter`
registers is no longer correct. Legacy tour assertions are preserved.

## Fresh snapshots and compatibility

Both main targets elaborate, save and reload snapshots through naja-scope's
raw loader. Content hashes (format 1, SHA-256) match before/after reload:

- RV64: `b8380e5e56d6f5fe34cd8cb8623b6d5e95cb900c3207d5d1c576c24d74cb22a9`.
- RV32: `ee8441f05bc98e4cc15cb25c2912c131b28f0e01733e5139f09da394148b98ba`.

Snapshots are under `/tmp/naja-scope-cva6-084-profile_rva20s64-snapshot`
and `/tmp/naja-scope-cva6-084-summit_saentis-snapshot`.

The v5.3.0 RV32 baseline also saves/reloads a fresh snapshot, hash
`6287216fe6f93404b2d0e632c09abfc8fad0f7da3eadbcc43f250fcfaa7540ab`,
at `/tmp/naja-scope-cva6-084-release-rv32-snapshot`. Before adapting the tests
for main, **all 207 existing tests passed with no skips**, including the three
unchanged legacy CVA6 regressions and schematic integration. Previous caches
and the user's working checkouts were preserved.

The raw `ci/repro_dynamic_packed_write.py` passes elaboration and fresh
snapshot reload. UART module-card expectations now assert exactly two
async-reset instances and one async-set instance: `tx_o` resets to one,
which the newer engine lowers to `naja_dffs`.

## Reproduce the checks

Final results: **208 tests passed, none skipped**, using the main RV64
snapshot and `main-rv64` goldens (369.57 s with concurrent demo validation).
All three main RV32 regressions also pass (111.99 s). Both final shell-wrapper
tours exit successfully with their complete-frontier assertions; the legacy
RV64 Python tour also passes. Shell syntax checks and `git diff --check` pass.
No commit, push, tag, or publication was performed.

```sh
PATH="$PWD/.venv/bin:$PATH" ./examples/cva6_demo.sh
TARGET_CFG=summit_saentis PATH="$PWD/.venv/bin:$PATH" ./examples/cva6_demo.sh

NAJA_SCOPE_CVA6_SNAPSHOT=/tmp/naja-scope-cva6-084-profile_rva20s64-snapshot \
NAJA_SCOPE_CVA6_LAYOUT=main-rv64 .venv/bin/python -m pytest -q

NAJA_SCOPE_CVA6_SNAPSHOT=/tmp/naja-scope-cva6-084-summit_saentis-snapshot \
NAJA_SCOPE_CVA6_LAYOUT=main-rv32 .venv/bin/python -m pytest -q \
  tests/test_zzz_cone_cva6.py tests/test_zzz_hierarchy_cva6.py
```

The full suite needs localhost binding for schematic integration. CI now
builds/reloads fresh snapshots and runs all three CVA6 regressions for both
main targets. An explicitly requested missing or incompatible snapshot fails
instead of silently skipping the regressions.

The shared development environment's `pip check` also reports existing
conflicts among unrelated Sphinx/docutils, scipy/numpy and fastapi/ASGI
packages. This change only upgraded najaeda, which has no Python package
dependencies; those unrelated packages were left untouched.

## CORE-V-MCU CI follow-up

The [first PR run](https://github.com/keplertech/naja-scope/actions/runs/46451934597/job/141964498573)
failed an obsolete CORE-V-MCU leaf-count assertion. This is separate from
the schematic extra. The original local suite does not execute this external
SoC demo; it is a separate workflow.

An isolated copy of the pinned source
`4608714d3f6c2a2e67141b03a7aeb24ccdb3f73d` and its prepared FuseSoC tree
was compared with published 0.7.35 and 0.8.4 wheels on CPython 3.11 through
the raw `naja` API. No RTL was edited. Both versions reproduce their CI
counts exactly:

| Check | 0.7.35 | 0.8.4 |
| --- | ---: | ---: |
| Flattened leaves | 303,257 | 303,040 |
| Sequential instances | 6,501 | 6,588 |
| Reachable module variants | 320 | 320 |
| Undelivered blackbox models | 12 | 12 |
| Selected CDC clock equipotential endpoints | 1,705 | 1,724 |

Specialization names changed (`__elabN` versus parameter/hash suffixes), but
hierarchical module multiplicities grouped by base name and the complete
blackbox set are unchanged. Primitive histograms show reset splitting,
sampled asynchronous-load cells, wider combined registers, and reduced
OR/replay logic. These correspond to upstream
[mixed-reset lowering #532](https://github.com/najaeda/naja/pull/532),
[unreset register preservation #569](https://github.com/najaeda/naja/pull/569),
and [sampled asynchronous-load flops #574](https://github.com/najaeda/naja/pull/574).

The only increase in sequential primitive widths grouped by owner module
is **65 bits in `apb_gpiov2`**. Raw output-net inspection identifies the
newly retained `r_gpio_out` (33 bits) and `PRDATA` (32 bits), which the RTL
updates without assigning them in the multi-target reset branch. Thus the
change includes corrected register preservation, not just renamed cells.
The demo now also pins native storage totals: 28,246 modeled register bits,
zero unknown-register instances, 25 memory instances and 6,176 memory bits.

The same CDC instance path still reaches the system clock. Full raw
equipotential endpoint comparison accounts for all **19** added endpoints:

| Owner | Endpoint delta | Lowering change |
| --- | ---: | --- |
| AXI AR/AW `id_queue` instances | +2 | Mixed-reset split |
| APB GPIO | +2 | Retained 33-bit and 32-bit registers |
| eFPGA `fcbclp` | +1 | Reset/load grouping |
| eFPGA `fcbpmu` | +1 | Reset/load grouping |
| eFPGA `qf_rw_INST_04` | +7 | 8-bit mixed-reset register split |
| eFPGA `qf_rw_INST_06` | +1 | 8-bit mixed-reset register split |
| eFPGA `qf_rw_INST_3b` | +5 | 6-bit mixed-reset register split |

Other owner endpoint totals are unchanged. The demo retains exact counts,
model/hierarchy and blackbox assertions, and uses the reviewed 1,724 clock
endpoint golden. This structural comparison does not claim HDL equivalence.

The Windows unit job also exposed a shell-selection bug in the new fetch
test: native Python resolved `bash` to the Windows WSL launcher, which has
no installed distribution on the runner. The test now finds Git Bash from
the Git executable's installation, uses POSIX-form path arguments, and
writes patch/source fixtures with explicit LF bytes. Git attributes retain
LF line endings for checked-out shell scripts. The test is still exercised
on Windows rather than skipped.

The final CORE-V-MCU shell-wrapper tour passes with every updated exact
assertion, including storage totals and the CDC frontier. All 205 non-CVA6
tests pass with naja-schematic 0.4.0 after the fetch-test fix. Windows runtime
verification is delegated to the updated PR CI job.

## Remaining engine limits

`fpga_linux_cv32a6` was also tried, with the same pinned dependencies and
upstream preparation. It fails with six unsupported elements: FPGA RAM
module-body initializers, BHT dynamic sequential storage-base replay, and
initialization of the FPGA register file memory. No modules were blackboxed
and no assertions were weakened to pass this target. The supported RV32
tour uses the distinct upstream ASIC-memory/Sv32 `summit_saentis` target.

Slang and naja emit warnings, including two-state lowering of `===` and
discarded concurrent assertions. Successful elaboration and structural
regressions do not establish simulation or architectural correctness.
