# SPDX-License-Identifier: Apache-2.0
"""CVA6 OBI regressions for seed diagnostics and per-bit reachability."""

import os
from pathlib import Path

import pytest

from naja_scope import api


@pytest.fixture(scope="module")
def perf32_lsu(tmp_path_factory):
    repo = os.environ.get("NAJA_SCOPE_CVA6_PERF32_REPO")
    if not repo:
        pytest.skip("Set NAJA_SCOPE_CVA6_PERF32_REPO to a prepared CVA6 checkout")
    checkout = Path(repo).resolve()
    flist = checkout / "config/target/profile_perf32_obi/Flist.cva6"
    assert flist.is_file(), flist
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CVA6_REPO_DIR", str(checkout))
        monkeypatch.setenv("TARGET_CFG", "profile_perf32_obi")
        monkeypatch.setenv("HPDCACHE_DIR", str(checkout / "core/cache_subsystem/hpdcache"))
        monkeypatch.chdir(tmp_path_factory.mktemp("perf32-obi"))
        api.reset_universe()
        try:
            api.load_systemverilog(flist=str(flist), top="cva6_example_obi", intent=True)
            lsu, = api.find(model_pattern="load_store_unit")["matches"]
            yield lsu["path"]
        finally:
            api.reset_universe()


def test_perf32_unloaded_data_misaligned(perf32_lsu):
    path = perf32_lsu + ["data_misaligned"]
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


def test_perf32_load_byte_enables(perf32_lsu):
    out = api.trace_cone(perf32_lsu + ["be_i"], "fanout", attribute_bits=True)
    ports = out["frontier"]["ports"]
    request, = api.resolve(["cva6_example_obi", "noc_req_o.obi_load_req"],
                           kind="term")["matches"]
    _, load_request_lsb = request["bit_range"]
    # The upstream fetch-flush member shifted the packed bus by two bits.
    # Byte enables still occupy bits 86–89 within the load request.
    assert {p["bit"]: p["seed_bits"] for p in ports} == {
        load_request_lsb + 86 + i: [i] for i in range(4)
    }
    for port in ports:
        # The current raw API supplies only the outer member here.
        assert port["field"] == "obi_load_req"
        assert port["field_bit"] == port["bit"] - load_request_lsb
    attribution = out["bit_attribution"]
    assert not attribution["truncated"]
    assert attribution["pair_total"] == attribution["pair_count"]
    assert {row["bit"] for row in attribution["by_seed_bit"]} == set(range(4))
    for row in attribution["by_seed_bit"]:
        bit = row["bit"]
        single = api.trace_cone(perf32_lsu + ["be_i"], "fanout", bit=bit)["frontier"]
        expected = {("ports", tuple(port["path"]), port["bit"]) for port in single["ports"]}
        for kind in ("flops", "blackboxes"):
            expected.update((kind, tuple(cell["path"]), pin)
                            for cell in single[kind] for pin in cell["pins"])
        actual = set()
        for kind, index, *pin_index in row["frontier"]:
            entry = out["frontier"][kind][index]
            assert bit in entry["seed_bits"]
            bit_or_pin = entry["pins"][pin_index[0]] if pin_index else entry["bit"]
            actual.add((kind, tuple(entry["path"]), bit_or_pin))
        assert actual == expected
