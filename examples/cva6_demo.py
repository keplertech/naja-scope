#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A scripted tour of naja-scope on CVA6 (github.com/openhwgroup/cva6), a
production RISC-V core -- MCP-only, no agent involved.

Unlike examples/walkthrough.py (a tiny bundled UART), CVA6 is a large
third-party repo and isn't checked into this repo. Run it via the wrapper,
which clones CVA6 at a pinned revision and sets the env vars naja-scope's flist
${VAR} substitution needs:

    ./examples/cva6_demo.sh

Or point CVA6_REPO_DIR at a checkout you already have (also set TARGET_CFG /
HPDCACHE_DIR if you're not using profile_rva20s64). This is the same
MCP-only tour that runs in CI (.github/workflows/cva6-demo.yml) as a
regression -- the asserts below pin the shape of the answers so the tour
can't silently drift from how the tools actually behave. See
examples/cva6_demo_agent.sh to point an actual agent (not this script) at the
same MCP server.
"""

import os
import sys

from naja_scope import api
from naja_scope.session import SESSION

CVA6_REPO_DIR = os.environ.get("CVA6_REPO_DIR")

if not CVA6_REPO_DIR:
    sys.exit(
        "CVA6_REPO_DIR is not set. Run ./examples/cva6_demo.sh (it clones "
        "CVA6 for you), or export CVA6_REPO_DIR to point at an existing "
        "checkout.")

# najaeda expands ${TARGET_CFG} / ${HPDCACHE_DIR} in the flist itself, so
# these must be real env vars, not just Python-side defaults.
MODERN = os.path.isdir(os.path.join(CVA6_REPO_DIR, "config", "target"))
os.environ.setdefault("TARGET_CFG", "profile_rva20s64" if MODERN else "cv64a6_imafdc_sv39")
TARGET_CFG = os.environ["TARGET_CFG"]
TOP = "cva6_example_axi" if MODERN else "cva6"
os.environ.setdefault(
    "HPDCACHE_DIR", os.path.join(CVA6_REPO_DIR, "core/cache_subsystem/hpdcache"))

FLIST = os.path.join(CVA6_REPO_DIR, "core/Flist.cva6")


def core_paths():
    """Resolve wrapper/generate instances by model, never generated spelling."""
    core = [TOP]
    if MODERN:
        for model in ("cva6_top", "cva6"):
            children = api.get_hierarchy(path=core, depth=1, limit=100)["root"]["children"]
            matches = [c for c in children if c["model"] == model]
            assert len(matches) == 1, f"expected one {model} (non-DCLS configuration)"
            core = matches[0]["path"]
    return core, core + ["i_cva6_pipeline"] if MODERN else core


def banner(title):
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")


def main():
    banner(f"Load CVA6 (once) -- config {TARGET_CFG}")
    SESSION.reset()
    api.load_systemverilog(flist=FLIST, top=TOP)
    st = api.status()
    top = st["top"]
    print(f"loaded: top={top['name']}  direct children={top['children']}  "
          f"ports={top['terms']}")

    core, pipeline = core_paths()
    div = pipeline + ['ex_stage_i', 'i_mult', 'i_div']
    if MODERN:
        banner('Q: "Where did the pipeline and memory subsystem move?"')
        children = api.get_hierarchy(path=core, depth=1, limit=100)["root"]["children"]
        assert {c["model"] for c in children} == {"cva6_pipeline", "cva6_hpdcache_subsystem"}
        for child in children:
            print(f"  {child['name']} [{child['model']}]")
    banner('Q: "Ignoring assign glue, what real submodules make up the pipeline?"')
    h = api.get_hierarchy(path=pipeline, depth=1, limit=100)
    root = h["root"]
    submodules = [c for c in root["children"] if not c.get("leaf")]
    print(f"  {root['assign_count']} assign-glue instances (not shown) + "
          f"{len(submodules)} real submodules:")
    for c in submodules:
        print(f"    - {c['name']}  [{c.get('model')}]")
    expected_count = 8 if MODERN and TARGET_CFG == "summit_saentis" else (9 if MODERN else 10)
    assert len(submodules) == expected_count, "unexpected pipeline submodules"
    assert root["assign_count"] > 1000, "expected thousands of assign-glue instances"

    banner('Q: "What drives the serial-divider FSM state register?"')
    drv = api.get_drivers(div + ['state_q'])
    leaf = drv["leaf_drivers"][0]
    print(f"  driver model : {leaf['model']}  (sequential={leaf['is_sequential']})")
    print(f"  source       : {leaf['src']}")
    assert "dffrn" in leaf["model"], "expected an async-reset flip-flop"
    assert "serdiv.sv" in leaf["src"], "expected the register in serdiv.sv"

    banner('Q: "Show me the RTL behind that register."')
    src = api.get_source(leaf["path"])
    print(f"  {src.get('src')}")
    for line in (src.get("text") or "").splitlines():
        print(f"    {line}")

    banner("Q: \"Does the divider's next-state logic depend on anything "
           "outside the EX stage?\" (fan-in cone, stop at flops)")
    cone = api.trace_cone(div + ['state_d'], "fanin", max_frontier=200)
    frontier = cone["frontier"]
    assert not frontier["truncated"], "increase max_frontier to inspect the complete cone"
    print(f"  pins in cone      : {cone['node_count']}")
    print(f"  cells in cone     : {cone['cell_count']}")
    print(f"  register frontier : {frontier['flop_count']} flop(s), "
          f"{frontier['blackbox_count']} black box(es)")
    # The API's cross_hierarchy groups by the first level under the top.
    # Modern CVA6 wraps the pipeline several levels deeper: compare complete
    # EX-stage prefixes so wrappers cannot hide cross-stage dependencies.
    ex = pipeline + ['ex_stage_i']
    outside = [f for f in frontier['flops'] if f['path'][:len(ex)] != ex]
    homes = sorted({tuple(f['path'][:len(pipeline) + 1]) for f in outside})
    print(f"  outside {ex}: {len(outside)} flop(s) in {homes}")
    assert frontier["blackbox_count"] == 0, "cone should fully traverse combinational logic"
    assert len(outside) > 0, "expected the cone to cross out of the EX stage"
    assert tuple(pipeline + ["csr_regfile_i"]) in homes, (
        "expected the divider's next state to be gated by CSR state")
    assert tuple(pipeline + ["issue_stage_i"]) in homes
    assert any("priv_lvl_q" in net for f in outside for net in f["output_nets"])

    noc_req = [TOP, 'noc_req_o']
    banner(f'Q: "What feeds the top-level output {noc_req}?" '
           "(whole-port fan-in cone)")
    cone = api.trace_cone(noc_req, "fanin", max_frontier=200)
    frontier = cone["frontier"]
    assert not frontier["truncated"], "increase max_frontier to inspect the complete cone"
    print(f"  external inputs   : {frontier['port_count']} port bit(s)")
    print(f"  pins in cone      : {cone['node_count']}")
    print(f"  cells in cone     : {cone['cell_count']}")
    print(f"  register frontier : {frontier['flop_count']} flop(s), "
          f"{frontier['blackbox_count']} black box(es)")
    homes = sorted({tuple(f["path"][:len(core) + 1]) for f in frontier["flops"]})
    print(f"  frontier lives in : {homes}")
    # On v5.3.0 the request is registered inside the AXI adapter: its I/D-cache data
    # FIFOs are not fall-through, so the true fan-in stops at the adapter's
    # FIFO storage and state registers. najaeda <=0.7.27 over-approximated
    # this, running through the FIFOs into the caches (~2.5M nodes).
    # Current CVA6 uses HPDcache for RV64 too: the frontier includes the
    # cache and arbitration state, and some request bits depend on input ports.
    assert frontier["flop_count"] > 0, "expected a non-trivial register frontier"
    assert frontier["blackbox_count"] == 0, "cone should fully traverse combinational logic"
    if MODERN:
        cache = next(c['path'] for c in children if c['model'] == 'cva6_hpdcache_subsystem')
        assert all(f['path'][:len(cache)] == cache for f in frontier['flops']), (
            "expected noc_req_o's register frontier inside HPDcache")
    else:
        assert all("i_adapter" in f["path"] for f in frontier["flops"]), (
            "expected noc_req_o to be registered inside the AXI adapter")

    # CI can reuse this fresh elaboration for snapshot regressions.
    snapshot = os.environ.get("CVA6_SAVE_SNAPSHOT")
    if snapshot:
        before = api.get_content_hash()
        api.save_snapshot(snapshot)
        SESSION.reset()
        api.load_snapshot(snapshot)
        assert api.get_content_hash() == before
        print(f"  fresh snapshot saved/reloaded: {snapshot}")

    print("\nDone. A handful of small, exact calls answered structural, "
          "connectivity and cross-hierarchy questions on a real RISC-V core "
          "-- no RTL pasted into context.")


if __name__ == "__main__":
    main()
