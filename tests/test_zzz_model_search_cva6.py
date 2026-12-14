# SPDX-License-Identifier: Apache-2.0
import os
from pathlib import Path
from time import perf_counter

import pytest

from naja_scope import api


def test_summit_dammastock_shared_tlb_srams(monkeypatch, tmp_path):
    checkout = os.environ.get("NAJA_SCOPE_CVA6_DAMMASTOCK_REPO")
    if not checkout:
        pytest.skip("Set NAJA_SCOPE_CVA6_DAMMASTOCK_REPO to a prepared CVA6 checkout")
    checkout = Path(checkout).resolve()
    flist = checkout / "config/target/summit_dammastock/Flist.cva6"
    assert flist.is_file(), flist
    monkeypatch.setenv("CVA6_REPO_DIR", str(checkout))
    monkeypatch.setenv("TARGET_CFG", "summit_dammastock")
    monkeypatch.setenv("HPDCACHE_DIR", str(checkout / "core/cache_subsystem/hpdcache"))
    monkeypatch.chdir(tmp_path)
    try:
        api.load_systemverilog(flist=str(flist), top="cva6_example_obi")
        start = perf_counter()
        page = api.find(model_pattern="tc_sram_wrapper", limit=200)
        print(f"tc_sram_wrapper query: {perf_counter() - start:.3f}s, {page['total']} matches")
        rows = page["matches"]
        while page["has_more"]:
            page = api.find(model_pattern="tc_sram_wrapper", limit=200, cursor=page["next_cursor"])
            rows.extend(page["matches"])
        shared = [row for row in rows if "i_shared_tlb" in row["path"]]
        assert len(shared) == 4
        assert all(row["is_leaf"] and row["boundary_path"] for row in shared)
        for name in ("tag_sram", "pte_sram"):
            assert sum(name in row["path"][-2] for row in shared) == 2
    finally:
        api.reset_universe()
