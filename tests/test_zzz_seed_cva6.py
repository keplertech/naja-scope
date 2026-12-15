# SPDX-License-Identifier: Apache-2.0
"""CVA6 OBI regression for a named procedural net with separately lowered readers."""

import os
from pathlib import Path

import pytest

from naja_scope import api


def test_perf32_unloaded_data_misaligned(monkeypatch, tmp_path):
    repo = os.environ.get("NAJA_SCOPE_CVA6_PERF32_REPO")
    if not repo:
        pytest.skip("Set NAJA_SCOPE_CVA6_PERF32_REPO to a prepared CVA6 checkout")
    checkout = Path(repo).resolve()
    flist = checkout / "config/target/profile_perf32_obi/Flist.cva6"
    assert flist.is_file(), flist
    monkeypatch.setenv("CVA6_REPO_DIR", str(checkout))
    monkeypatch.setenv("TARGET_CFG", "profile_perf32_obi")
    monkeypatch.setenv("HPDCACHE_DIR", str(checkout / "core/cache_subsystem/hpdcache"))
    monkeypatch.chdir(tmp_path)
    try:
        api.load_systemverilog(flist=str(flist), top="cva6_example_obi", intent=True)
        lsu, = api.find(model_pattern="load_store_unit")["matches"]
        path = lsu["path"] + ["data_misaligned"]
        out = api.trace_cone(path, "fanout", kind="net")
        info, = out["seed_diagnostics"]
        assert out["seed_status"] == "no_loads"
        assert out["note"]
        assert (info["driver_count"], info["load_count"]) == (1, 0)
        driver, = info["drivers"]
        assert driver["model"] == "naja_mux2__w1"
        assert driver["pin"] == "Y[0]"
        site, = info["rtl_reads"]
        assert "load_store_unit.sv:" in site["src"]
        assert "if (data_misaligned)" in site["statement"]
        follow_up = site["cells"][0]["follow_up"]["arguments"]
        assert api.trace_cone(**follow_up)["node_count"] > 1
        assert api.get_loads(path, kind="net")["seed_diagnostics"] == out["seed_diagnostics"]
    finally:
        api.reset_universe()
