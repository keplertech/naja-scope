# SPDX-License-Identifier: Apache-2.0
"""Top-level fan-out affordance regression on CVA6 (eval finding #4).

The lowered `cva6` top has thousands of direct children that are almost all
`assign` glue, drowning the 10 real submodules.
get_hierarchy must enumerate only the NON-ASSIGN children (real submodules +
leaf primitives) and report the assign glue as a count — so an agent can reach
all 10 submodules in one bounded call instead of paging through glue.

Built on snl.non_assign_child_nodes, which prefers naja's native
getNonAssignInstances() accessor with a getInstances()/isAssign() fallback.

Same gating/ordering rationale as test_zzz_cone_cva6 (resets the universe to
load CVA6, ~30s snapshot reload, runs last).
"""
from collections import Counter

from naja_scope import api

# The 10 real submodules of the cva6 top, by model name. The cache subsystem
# model differs by config (cv32 = cva6_hpdcache_subsystem, cv64 =
# wt_cache_subsystem), so it is matched separately.
_STABLE_SUBMODULES = {
    "frontend", "id_stage", "issue_stage", "ex_stage", "commit_stage",
    "csr_regfile", "perf_counters", "controller", "cva6_rvfi_probes",
}


def test_top_hierarchy_surfaces_all_submodules(cva6_session):
    total, submodule_count, histogram = cva6_session["expected"]
    out = api.get_hierarchy(path=cva6_session["path"], depth=1, limit=100)
    root = out["root"]

    # Honest breakdown: glue counted, not dumped.
    assert root["assign_count"] > 1000           # the swamping glue
    assert root["non_assign_total"] == total
    assert root["children_total"] == root["assign_count"] + total
    assert root["has_more"] is False
    assert len(root["children"]) == total

    submodules = [c for c in root["children"] if not c.get("leaf")]
    leaves = [c for c in root["children"] if c.get("leaf")]
    assert len(submodules) == submodule_count
    assert len(leaves) == total - submodule_count
    assert Counter(c["model"] for c in leaves) == histogram

    models = {c["model"] for c in submodules}
    if cva6_session["layout"] == "release":
        assert _STABLE_SUBMODULES <= models
        assert any("cache_subsystem" in m for m in models)
    else:
        expected_models = _STABLE_SUBMODULES - {"perf_counters"}
        if cva6_session["layout"] == "main-rv64":
            expected_models |= {"perf_counters"}
        assert models == expected_models


def test_top_hierarchy_paginates_non_assign_set(cva6_session):
    total = cva6_session["expected"][0]
    limit = total - 1
    first = api.get_hierarchy(path=cva6_session["path"], depth=1, limit=limit)
    root = first["root"]
    assert len(root["children"]) == limit
    assert root["has_more"] is True
    assert root["next_cursor"] == str(limit)

    second = api.get_hierarchy(path=cva6_session["path"], depth=1,
                               limit=limit, cursor=root["next_cursor"])
    sroot = second["root"]
    assert len(sroot["children"]) == 1
    assert sroot["has_more"] is False

    # The two pages cover the complete non-assign set without duplication.
    names = {c["name"] for c in root["children"]}
    names |= {c["name"] for c in sroot["children"]}
    assert len(names) == total
    for inst in ("i_frontend", "id_stage_i", "issue_stage_i", "ex_stage_i",
                 "commit_stage_i", "csr_regfile_i", "controller_i"):
        assert inst in names
