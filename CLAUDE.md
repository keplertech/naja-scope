# naja-scope

## Always use the low-level naja Python API, never najaeda's high-level API

When writing code that talks to najaeda — inside `src/naja_scope/` or in
throwaway exploration scripts — always go through `from najaeda import naja`
(the raw `naja.so` binding: `NLUniverse`, `NLDB`, `SNL*` objects) and never
through `najaeda.netlist` (the high-level `load_verilog`/`load_system_verilog`/
`Instance`/`Term` wrapper).

**Why:** `src/naja_scope/loader.py` is deliberately built this way already —
see its module docstring: "driven directly through the raw `naja` DB/universe
API ... rather than the high-level najaeda.netlist loaders. This keeps
naja-scope on the raw layer end to end." The high-level API is a convenience
wrapper that can lag, rename, or diverge from the raw layer (e.g. the
`allow_unknown_designs` -> `blackbox_unknown_modules` rename in najaeda 0.7.11
broke the raw `NLDB.loadVerilog` binding's kwarg, independent of whatever the
`najaeda.netlist` wrapper did to stay compatible). Exploring or prototyping
against the high-level API produces findings that don't reflect what
naja-scope itself does at runtime.

**How to apply:** For any one-off inspection (checking pin roles, instance
types, hierarchy, etc.), use `naja.NLUniverse` / `naja.NLDB` /
`naja.SNL*` objects directly, the same way `loader.py`, `session.py`, and
`api.py` do. Do not import or call `najaeda.netlist.*` even for quick
throwaway scripts.

## Regularly recheck the latest CVA6 revision

When upgrading najaeda, preparing a naja-scope release, or maintaining the
CVA6 regressions, check the latest upstream CVA6 release and default-branch
revision to see whether the pinned baseline can be updated. Do not leave
CVA6 pinned indefinitely without retrying newer revisions.

As of 2026-10-18, the verified local regression baseline is CVA6 v5.3.0
(`2ef1c1b1fca419354920c5487293bc605294904e`), configuration
`cv32a6_imac_sv32`, with najaeda 0.7.30. All three tests in
`tests/test_zzz_cone_cva6.py` and `tests/test_zzz_hierarchy_cva6.py` pass
against its rebuilt snapshot (built from an isolated v5.3.0 checkout with
pinned submodules). The demo also pins v5.3.0 in `examples/_cva6_fetch.sh`;
its default `cv64a6_imafdc_sv39` configuration also elaborates with najaeda
0.7.30.

The latest upstream release remains v5.3.0. Upstream master
`81245a47fad8fe1a5d562d953ef2662e099def76` (unchanged since 2026-10-06) was
retried on 2026-10-18 in an isolated checkout with its pinned submodules and
najaeda 0.7.30. The `cv32a6_imac_sv32` raw-API elaboration still fails with
3 unsupported elements: the MMU's `always_comb`
condition contains an `InvalidExpression` at `core/cva6_mmu/cva6_mmu.sv:404`,
and two continuous assignments in hpdcache report unsupported RHS calls
(lines 1212 and 1270; lines 1196, 1204, 1268 and 1269 now pass). The related
upstream issue
[CVA6 #3594](https://github.com/openhwfoundation/cva6/issues/3594), covering
the reversed Sv32 part-select, remains open (two comments; the contributor
reports a local fix and passing Slang elaboration for Sv32 and two RV64
configurations, with formatting and final review pending before PR
submission). Retain the working baseline, and check the issue status and
retry newer revisions on the next upgrade rather than assuming these
limitations remain.

Test candidate revisions in an isolated checkout with their pinned
submodules, preserving the user's working checkout. Elaborate through the
raw naja API, rebuild and reload the snapshot, and run all three regressions
without weakening their assertions. Before changing the shared demo pin,
also validate its default `cv64a6_imafdc_sv39` configuration. Promote a newer
revision only after these checks pass; record its exact commit and najaeda
version. Otherwise retain the working baseline and record the remaining
failure and date of the check.

### 2026-10-27 recheck with najaeda 0.7.32

Latest CVA6 release is still v5.3.0
(`2ef1c1b1fca419354920c5487293bc605294904e`). Its default demo configuration
`cv64a6_imafdc_sv39` elaborates with 0.7.32, but `cv32a6_imac_sv32` now fails
at hpdcache `rtl/src/common/hpdcache_data_upsize.sv:154`: unsupported dynamic
sequential assignment LHS (`buf_q[wrptr_q][words_q[wrptr_q]] <= wdata_i`).
An isolated raw-API reproducer in `ci/repro_dynamic_packed_write.py`
passes with 0.7.30 and fails with 0.7.32. The 0.7.30 baseline snapshot was
preserved; 0.7.32 rejects its schema 0.2.0 (expects 0.3.0), so all three
unchanged CVA6 regression tests error at reload and cannot yet be reverified.

Current upstream master `742dc82a0c706e0a3bfb98b709fd3ee06d50d12a` was retried
with its pinned submodules and 0.7.32 in a separate checkout. It has four
unsupported elements: the existing MMU `InvalidExpression` at line 404, the
two hpdcache RHS calls at lines 1212 and 1270, and the same dynamic sequential
write at `hpdcache_data_upsize.sv:162`. CVA6 #3594 remains open with two
comments. Retain v5.3.0 and the last verified 0.7.30 baseline; naja-scope
0.1.21 is a candidate blocked from publication pending the engine fix and a
successful snapshot rebuild/reload plus all three regressions. See
`docs/releases/0.1.21.md`. Do not work around this by blackboxing the module
or weakening regression assertions.

### 2026-10-28 recheck with published najaeda 0.7.33

Najaeda 0.7.33 (`64164ffe27c27168f58c4fa8363cc77b4d99af2b`, upstream #501)
fixes the nested dynamic packed write. CVA6 v5.3.0
(`2ef1c1b1fca419354920c5487293bc605294904e`) `cv32a6_imac_sv32` now elaborates,
saves and reloads a fresh schema 0.3.0 snapshot using the published wheel,
without local engine patches or RTL changes. The raw synthetic reproducer
and a dependent-index/canonical-DB0 snapshot check also pass. The demo's
`cv64a6_imafdc_sv39` configuration elaborates successfully.

The new hierarchy has 21 non-assign children: all ten submodules and eleven
leaves. Comparison against the preserved 0.7.30 snapshot verifies that four
inverters of the same input bit at `cva6.sv:1317` are now shared as one.
The hierarchy tests retain exact counts and pagination assertions, updated
for this lowering change, and additionally check the exact leaf-model
histogram. The cross-hierarchy cone assertions are unchanged. All three
CVA6 regressions pass against this rebuilt cache; the other 127 tests pass
as well, including schematic integration.

The latest upstream release is still v5.3.0. Default-branch commit
`742dc82a0c706e0a3bfb98b709fd3ee06d50d12a` was retried with its pinned
submodules and 0.7.33: three issues remain (MMU InvalidExpression at line
404, hpdcache RHS calls at lines 1212 and 1270). CVA6 #3594 remains open
with two comments. Retain v5.3.0; retry newer revisions on the next upgrade.
Snapshot schema evolution is expected: regenerate snapshots rather than
requiring backward compatibility. Keep 0.1.21 unpublished until a release
is explicitly requested. See `docs/releases/0.1.21.md` for validation details.

### 2026-10-31 reevaluation against latest naja main

Clean upstream commit `52620d2012be118c28cafd6089400984b5c3e674`, built in an
isolated CMake Release checkout with pinned submodules, passes all three
unchanged CVA6 v5.3.0 RV32 regressions after fresh snapshot save/reload. Its
complete `cv64a6_imafdc_sv39` demo passes as well. Published-wheel caches and
user working checkouts were preserved.

Latest naja removed the raw default_timescale keyword. Naja-scope's proposed
compatibility change passes --timescale through the temporary file list;
131 non-CVA6 tests pass with both latest main and published 0.7.33.

Latest CVA6 release and master remain v5.3.0 and
`742dc82a0c706e0a3bfb98b709fd3ee06d50d12a`. Master's two hpdcache RHS-call
failures are fixed on this naja revision. Only the MMU InvalidExpression at
cva6_mmu.sv:404 remains; CVA6 #3594 is open with two comments. Retain v5.3.0.
CORE-V-MCU loads, but its leaf count changes to 303,257 from 285,546; its
published-version demo assertion is unchanged pending review. See
`docs/validation/latest-naja-2026-10-31.md` for exact results and release limits.

### Published najaeda 0.7.34 validation

The published wheel at `16d8d8b9343340245cd309d02d32626fd8a3b843` fixes both
hpdcache RHS-call limitations. CVA6 master remains
`742dc82a0c706e0a3bfb98b709fd3ee06d50d12a` and fails only the MMU expression
at line 404. Retain latest release v5.3.0. Its RV32 fresh snapshot reload and
all three regression tests pass; the complete default RV64 demo passes.
The CORE-V-MCU demo passes with reviewed count 303,257; sequential/model/
blackbox/CDC fingerprints remain unchanged. Naja-scope's 0.1.22 candidate
requires 0.7.34 and adapts the removed default_timescale raw keyword via the
frontend file list. VHDL intent exists in the engine and passes a raw smoke
check, but is not yet integrated into naja-scope. See
`docs/validation/najaeda-0.7.34.md`. No publication was performed.

### 2026-11-01 recheck for the 0.1.23 candidate

Latest release, master (`742dc82a0c706e0a3bfb98b709fd3ee06d50d12a`) and najaeda
0.7.34 are unchanged, and CVA6 #3594 is open with two comments, so master was
not retried. Retain v5.3.0. All three regressions pass on a fresh RV32 snapshot.
Naja-scope now exposes VHDL intent, superseding the 0.7.34 note above, validated
on NEORV32. See `docs/releases/0.1.23.md`. No publication was performed.

### 2026-11-08 recheck with published najaeda 0.7.35

Latest CVA6 release and master are unchanged: v5.3.0
(`2ef1c1b1fca419354920c5487293bc605294904e`) and
`742dc82a0c706e0a3bfb98b709fd3ee06d50d12a`. CVA6 #3594 remains open with two
comments. Master was retried in a fresh isolated checkout with pinned
submodules and published najaeda 0.7.35 (`c7ebdfc4f9f580684bf93998fcdc88e3009f2498`);
only the MMU InvalidExpression at `cva6_mmu.sv:404` remains. Retain v5.3.0.
Its RV32 fresh snapshot save/reload and all three unchanged regressions pass;
the complete default RV64 and CORE-V-MCU demos pass unchanged. All 155 tests
pass, none skipped. Prior snapshot caches and user checkouts were preserved.
Naja-scope 0.1.24 requires 0.7.35 and exposes native model content hashing;
timing/reset APIs were assessed but are not exposed as naja-scope tools.
See `docs/releases/0.1.24.md` and `docs/validation/najaeda-0.7.35.md`.
No publication was performed.

### 2026-11-30 recheck with published najaeda 0.8.4 and CVA6 main

The project now requires published najaeda 0.8.4 (raw engine hash `34cb68e`).
Latest CVA6 release remains v5.3.0, but its default development branch is now
`main`, at `68f31ecb4d9402f8fee7152f919ee3bd9cabfec5`. The reversed MMU
part-select is fixed there; #3594 remains open with three comments. Do not
mistake the legacy `master` branch for the current upstream baseline.

The demo now pins this exact main commit, with default RV64/Sv39
`profile_rva20s64` and RV32/Sv32 regression target `summit_saentis`. Both
complete tours pass and fresh snapshots save/reload with matching hashes.
The configured top is `cva6_example_axi`; resolve wrapper/generate instances
by model to reach `cva6` and `i_cva6_pipeline`. The old target names no longer
exist on main. Exact hierarchy/pagination goldens are separate for release,
main RV32 and main RV64; cross-stage assertions still require CSR privilege
state and issue-scoreboard registers outside EX. Compare full stage path
prefixes because the API's first-level cross_hierarchy grouping encloses the
new wrappers.

CVA6's own `flows/config/dependencies.yml` requires its bundled
`verif/patches/hpdcache-bufferable-attribute.patch` on the pinned HPDcache.
This is upstream dependency preparation, not a locally authored RTL fix.
The demo applies it only in checkouts it creates; an existing checkout must
already be prepared and is never patched or switched. Missing preparation
causes 15 syntax errors about absent bufferable fields.

`fpga_linux_cv32a6` still fails with six unsupported FPGA-memory/BHT elements
on 0.8.4; do not blackbox them or substitute this target for the validated
`summit_saentis` target. The historical v5.3.0 RV32 baseline was freshly
rebuilt and all 207 original tests passed, including its three unchanged
regressions, before adding main-specific goldens. Existing caches and user
working checkouts were preserved. See
`docs/validation/najaeda-0.8.4-cva6-2026-11-30.md` for hashes, pins, commands
and remaining limits. The final suite passes 208 tests with no skips on
the main RV64 snapshot; all three main RV32 regressions pass separately.
Both final shell-wrapper tours exit successfully. No publication was performed.

The optional schematic extra also requires naja-schematic `>=0.4.0,<0.5`.
Published 0.4.0 with najaeda 0.8.4 passes all 205 non-CVA6 tests, including
viewer/websocket and SVG/PNG export integration, without integration changes.
The earlier 208-test run used schematic 0.3.0; CVA6 was not repeated for
this optional dependency update.

CORE-V-MCU's separate CI demo required new reviewed 0.8.4 goldens: 303,040
leaves, 6,588 sequential instances, 320 model variants and 1,724 clock
equipotential endpoints. Same-source raw comparison against 0.7.35 confirms
unchanged base-module multiplicities and the 12 blackboxes. Mixed-reset/load
grouping changes instance counts; 65 formerly omitted unreset GPIO bits
(`r_gpio_out` and `PRDATA`) are now preserved. Every one of the 19 extra clock
endpoints is accounted for. The demo additionally checks 28,246 register bits,
zero unknown-register instances, 25 memories and 6,176 memory bits, and its
complete wrapper passes. See the same validation record for the comparison.

### 2026-12-04 recheck with published najaeda 0.8.5 and CVA6 main `c6ef9a6`

The 0.3.0 candidate requires najaeda 0.8.5 (raw engine hash `336405c`).
LogicCone became pin-level (#593): cone nodes carry `SNLInstTerm`
occurrences and the cone is directional at hierarchy pins. `trace_cone`
traces ports and cell pins directionally, nets as their whole equipotential
from every driver (`kind="net"` disambiguates); this choice was made
explicitly, do not revert it to whole-net for ports.

Latest CVA6 release is still v5.3.0; `main` moved to
`c6ef9a6b53272c1e708ef2ba85229a57eb4a4f4f`, now the demo pin. Both
configurations pass tours, fresh snapshot reloads and all three regressions
with unchanged goldens; the v5.3.0 RV32 cache snapshot was rebuilt (the
previous one was from 0.7.34 and silently skipped). `fpga_linux_cv32a6`
still fails with the same six unsupported elements. #3594 is open with three
comments. CORE-V-MCU goldens were reviewed: five reset FIFO arrays became
memories (172 bits moved, storage total unchanged). See
`docs/validation/najaeda-0.8.5-2026-12-04.md`. No publication was performed.

### 2026-12-16 recheck with published najaeda 0.8.12

The 0.4.0 candidate uses najaeda 0.8.12 (engine `62a2c65`) and optional
naja-schematic 0.6.3. CVA6's latest release remains v5.3.0. The demo pins
main `2c4f9f45a50b283fd0f7346afd67f18b42f6135d`; both RV32 and RV64
tours and fresh snapshot reloads pass. The hardware hierarchy and
cross-stage assertions are preserved. Exact leaf histograms reflect
native word-level lowering, including on the rebuilt v5.3.0 RV32 snapshot.
Upstream CVA6 #3594 remains open with three comments. The separate
`fpga_linux_cv32a6` target still fails on four instances of unsupported
initialization at three source sites. See `docs/releases/0.4.0.md` for
snapshot hashes, the OBI layout change and the CORE-V-MCU comparison.

### 2026-12-28 recheck with published najaeda 0.8.14

The 0.5.0 candidate requires najaeda 0.8.14 (engine `1f20874`) and optional
naja-schematic 0.8.x. CVA6's latest release remains v5.3.0. The demo pins main
`bc70d82da186048a64b95060fb22f388895a2909`; RV32 and RV64 tours, fresh
snapshot reloads and all three regressions pass with unchanged goldens, also
on a rebuilt v5.3.0 RV32 snapshot. #3594 is open with three comments.
`fpga_linux_cv32a6` still fails on the same four instances.

Skip najaeda 0.8.13: it rejected latched signals into automatic blackboxes, so
CORE-V-MCU did not load (naja #745, fixed in 0.8.14). The CORE-V-MCU goldens
were reviewed: four false `dmi_jtag_tap` latches are gone and mux glue shrinks;
hierarchy, memories, blackboxes and clock endpoints are unchanged. See
`docs/releases/0.5.0.md`. No publication was performed.

### 2026-12-30 recheck with published najaeda 0.8.15

The 0.6.0 candidate requires najaeda 0.8.15 (engine `08b65e2`) and optional
naja-schematic 0.9.x. CVA6's latest release remains v5.3.0. The demo pins main
`541477d510c1ac0ae8b122874075662961a4c50e`; RV32 and RV64 tours, fresh
snapshot reloads and all three regressions pass with unchanged goldens, also
on a rebuilt v5.3.0 RV32 snapshot, whose content hash matches 0.8.14's.
#3594 is open with three comments. `fpga_linux_cv32a6` still fails on the same
four instances. CORE-V-MCU counts are unchanged. See `docs/releases/0.6.0.md`.
No publication was performed.

### 2026-12-31 recheck with published najaeda 0.8.16

The 0.7.0 candidate requires najaeda 0.8.16 (engine `f97f82c`) and optional
naja-schematic 0.10.x. CVA6's latest release remains v5.3.0. The demo pins main
`2e664004967bc330dc93182ad428fe796c4d38f9`; RV32 and RV64 tours, fresh
snapshot reloads and all three regressions pass with unchanged goldens, also
on a rebuilt v5.3.0 RV32 snapshot, whose content hash matches 0.8.15's.
#3594 is open with three comments. `fpga_linux_cv32a6` now elaborates with no
unsupported elements and its snapshot reloads; it has no goldens and is not in
CI. CORE-V-MCU counts are unchanged. The first LogicCone on CVA6 still takes
minutes (naja #763, open). See `docs/releases/0.7.0.md`.
No publication was performed.
