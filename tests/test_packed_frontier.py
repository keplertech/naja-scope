# SPDX-License-Identifier: Apache-2.0
"""Packed member layout and cone attribution through the public query tools."""

import asyncio
from pathlib import Path

import pytest

from naja_scope import api, cone
from naja_scope.errors import ResolveError

FIXTURE = str(Path(__file__).parent / "fixtures" / "packed_frontier.sv")


@pytest.fixture
def packed_design(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    api.reset_universe()
    api.load_systemverilog([FIXTURE], intent=True)
    yield
    api.reset_universe()


def _targets(result):
    mapping = {}
    for row in result["bit_attribution"]["by_seed_bit"]:
        labels = []
        for kind, index, *pin in row["frontier"]:
            entry = result["frontier"][kind][index]
            labels.append(entry["pins"][pin[0]] if pin else entry["label"])
        mapping[row["bit"]] = set(labels)
    return mapping


def test_packed_annotations_and_attribution(packed_design):
    out = api.trace_cone(["seed_i"], "fanout", attribute_bits=True)
    ports = {p["bit"]: p for p in out["frontier"]["ports"]}
    expected_fields = {
        **{i: ("flags", i) for i in range(4)},
        4: ("a.last", 0),
        **{5 + i: ("a.be", i) for i in range(3)},
        8: ("valid", 0),
    }
    assert {i: (p["field"], p["field_bit"]) for i, p in ports.items()} == expected_fields
    assert {i: p["label"] for i, p in ports.items()} == {i: f"req_o[{i}]" for i in range(9)}
    assert _targets(out) == {
        0: {"req_o[0]", "req_o[5]", "req_o[6]"},
        1: {"req_o[1]", "req_o[6]"},
        2: {"req_o[2]", "req_o[4]", "req_o[7]"},
        3: {"req_o[3]", "req_o[4]", "req_o[8]"},
    }
    assert ports[6]["seed_bits"] == [1, 0]
    assert out["node_count_summed_over_bits"]
    assert out["bit_attribution"]["pair_total"] == out["bit_attribution"]["pair_count"] == 11
    assert not out["bit_attribution"]["truncated"]


def test_select_field_and_range(packed_design):
    for query, options in [
        (api.trace_cone, {"direction": "fanin", "attribute_bits": True}),
        (api.get_drivers, {}),
        (api.get_loads, {}),
        (api.get_source, {}),
        (api.get_intent, {}),
    ]:
        named = query(["req_o.a.be"], **options)
        assert named == query(["req_o"], bit="7:5", **options)
        assert named["bit_range"] == [7, 5]
    assert api.resolve(["request.a.be"], kind="net", bit=1) == api.resolve(
        ["request"], kind="net", bit=6)
    single = api.trace_cone(["req_o.a.be"], "fanin", bit=1)
    assert (single["field"], single["field_bit"], single["label"]) == ("a.be", 1, "req_o[6]")
    with pytest.raises(ResolveError):
        api.get_drivers(["req_o.a.missing"])
    with pytest.raises(ResolveError):
        api.get_drivers(["req_o.a.be"], bit="3:0")


def test_export_packed_member_by_bit(packed_design, tmp_path):
    pytest.importorskip("naja_schematic")
    file = tmp_path / "member.svg"
    api.export_schematic(str(file), traces=[{"path": ["req_o.a.be"]}],
                         trace_per_bit=True, view_options={"legend": True})
    svg = file.read_text(encoding="utf-8")
    assert all(f"req_o[{bit}]" in svg for bit in (7, 6, 5))
    assert "req_o[4]" not in svg


def test_word_level_bitwise_cone_preserves_lanes(tmp_path):
    source = tmp_path / "lanes.sv"
    source.write_text(
        "module lanes(input logic [3:0] a, b, output logic [3:0] y);\n"
        "    assign y = a & b;\n"
        "endmodule\n",
        encoding="utf-8",
    )
    api.reset_universe()
    try:
        api.load_systemverilog([str(source)])
        gate, = api.find(model_pattern="naja_bitwise_and__n2_w4", leaf=True)["matches"]
        assert gate["model"] == "naja_bitwise_and__n2_w4"
        out = api.trace_cone(["lanes", "y"], "fanin", attribute_bits=True)
        assert _targets(out) == {i: {f"a[{i}]", f"b[{i}]"} for i in range(4)}
        assert out["cell_count"] == 1
    finally:
        api.reset_universe()


def test_attribution_limits_and_mcp_parity(packed_design, monkeypatch):
    from naja_scope.server import mcp

    args = {"path": ["seed_i"], "direction": "fanout", "bit": "2:0",
            "attribute_bits": True, "max_frontier": 2}
    monkeypatch.setattr(cone, "MAX_ATTRIBUTION_PAIRS", 1)
    out = api.trace_cone(**args)
    result = asyncio.run(mcp.call_tool("trace_cone", args))
    assert result[1]["result"] == out
    attribution = out["bit_attribution"]
    assert attribution["truncated"]
    assert attribution["pair_count"] == 1
    assert attribution["pair_total"] == 8
    assert attribution["frontier_bit_total"] == 7
    assert attribution["seed_bit_total"] == 3
    assert sum(len(row["frontier"]) for row in attribution["by_seed_bit"]) == 1


def test_no_layout_leaves_legacy_records(packed_design):
    warm = api.trace_cone(["seed_i"], "fanout")
    assert "bit_attribution" not in warm
    assert all("seed_bits" not in p for p in warm["frontier"]["ports"])
    api.reset_universe()
    api.load_systemverilog([FIXTURE])
    cold = api.trace_cone(["seed_i"], "fanout")
    for p in warm["frontier"]["ports"]:
        p.pop("field")
        p.pop("field_bit")
    assert cold == warm
    with pytest.raises(ResolveError):
        api.get_drivers(["req_o.a.be"])
