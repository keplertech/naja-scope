# SPDX-License-Identifier: Apache-2.0
"""Cross-hierarchy cone regression on CVA6 release and current main layouts.

The motivating case for the SNLLogicalCone redesign: the serial divider's
next-state `state_d` fan-in cone must, in ONE call, surface stop-at-flops
frontier registers OUTSIDE the EX stage (csr_regfile, issue_stage scoreboard) —
a core-global gating dependency a textual grep of serdiv.sv cannot reveal.

Slow (~30s snapshot reload) and gated on the eval snapshot being present, so the
fast unit suite skips it. Named test_zzz_* to run last: it resets the universe
to load CVA6, which would invalidate the session-scoped UART fixture.
"""

from naja_scope import api

def test_div_state_cone_crosses_hierarchy(cva6_session):
    pipeline = cva6_session["path"]
    out = api.trace_cone(pipeline + ['ex_stage_i', 'i_mult', 'i_div', 'state_d'], "fanin",
                         max_frontier=200)
    # Native cone crosses logic gates now: no opaque-gate black boxes remain.
    assert out["frontier"]["blackbox_count"] == 0
    assert out["frontier"]["truncated"] is False
    assert out["counts_by_kind"].get("flop", 0) >= 1

    ex = pipeline + ['ex_stage_i']
    outside = [f for f in out['frontier']['flops'] if f['path'][:len(ex)] != ex]
    assert outside
    homes = {tuple(f['path'][:len(pipeline) + 1]) for f in outside}
    assert tuple(pipeline + ['csr_regfile_i']) in homes
    assert tuple(pipeline + ['issue_stage_i']) in homes
    if cva6_session['layout'] == 'release':
        ch = out['cross_hierarchy']
        assert ch['root_subtree'] == ['cva6', 'ex_stage_i']
        assert ch['outside_root_subtree']['count'] > 0
        assert ['cva6', 'csr_regfile_i'] in ch['outside_root_subtree']['subtrees']
        assert ['cva6', 'issue_stage_i'] in ch['outside_root_subtree']['subtrees']

    # The verified golden registers appear by their readable driven-net label
    # (the flop instances themselves are anonymous, addressed by `#id`). Reaching
    # priv_lvl_q (in csr_regfile_i, asserted outside-EX above) is the whole point.
    flop_labels = " ".join(f.get("label", "") for f in out["frontier"]["flops"])
    assert "priv_lvl_q" in flop_labels
    # Submodule prefixes still carry real names in the `#id` paths.
    flop_paths = " ".join(".".join(f["path"]) for f in out["frontier"]["flops"])
    assert "issue_stage_i.i_scoreboard" in flop_paths
