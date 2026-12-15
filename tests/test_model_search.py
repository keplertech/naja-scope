# SPDX-License-Identifier: Apache-2.0
import asyncio
from collections import Counter

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from najaeda import naja

from naja_scope import api, server
from naja_scope.errors import ScopeError


@pytest.fixture
def model_session(tmp_path):
    source = tmp_path / "model_search.sv"
    source.write_text(r"""
module memory #(parameter int Width = 1)(input [Width-1:0] data);
endmodule
module deepest(input [2:0] data);
  memory \read/port (data[0]);
  memory #(.Width(3)) write_extra(data);
endmodule
module branch(input [2:0] data);
  memory read_mid(data[0]);
  deepest nested(data);
endmodule
module top(input [2:0] data);
  memory z_direct(data[0]);
  branch subsystem(data);
  memory #(.Width(2)) read_wide(data[1:0]);
endmodule
""")
    api.load_systemverilog([str(source)], top="top")
    yield
    api.reset_universe()


def test_source_and_elaborated_model_search(model_session, tmp_path):
    def check():
        out = api.find(model_pattern="memory", limit=2)
        assert out["total"] == 5
        assert out["count"] == 2 and out["has_more"]
        rows = out["matches"]
        while out["has_more"]:
            out = api.find(model_pattern="memory", limit=2, cursor=out["next_cursor"])
            assert out["total"] == 5
            rows.extend(out["matches"])
        assert [row["boundary_path"] for row in rows] == [
            "read_wide", r"subsystem/nested/read\/port", "subsystem/nested/write_extra",
            "subsystem/read_mid", "z_direct",
        ]
        assert all(row["source_model"] == "memory" and row["is_leaf"] for row in rows)
        assert [row["parameters"]["Width"] for row in rows] == ["2", "1", "3", "1", "1"]
        variants = [row["model"] for row in rows]
        assert len(set(variants)) == 3
        assert variants[1] == variants[3] == variants[4]
        assert api.find(model_pattern=variants[0], exact_model=True)["matches"] == rows[:1]
        assert api.find(model_pattern=variants[1], exact_model=True)["matches"] == [
            rows[1], rows[3], rows[4],
        ]
        return rows

    before = check()
    snapshot = str(tmp_path / "snapshot")
    api.save_snapshot(snapshot)
    api.reset_universe()
    api.load_snapshot(snapshot)
    assert check() == before


def test_combined_patterns_scope_leaf_and_empty(model_session):
    args = {"pattern": ["**", "read*"], "model_pattern": "mem?ry", "scope": ["subsystem"]}
    out = api.find(**args, leaf=True)
    assert out["total"] == 2
    assert [row["path"][-1] for row in out["matches"]] == ["read/port", "read_mid"]
    empty = api.find(**args, leaf=False)
    assert empty["total"] == empty["count"] == 0
    assert empty["matches"] == [] and empty["next_cursor"] is None
    assert api.find(model_pattern="missing")["total"] == 0
    hier = api.find(model_pattern="deep*", scope=["top", "subsystem"], leaf=False)
    assert hier["total"] == 1
    assert hier["matches"][0]["is_leaf"] is False
    assert api.find(scope=["subsystem"])["total"] == 4
    with pytest.raises(ScopeError, match="require instance search"):
        api.find(["**"], kind="net", model_pattern="memory")


def test_model_paths_resolve_in_downstream_formats(model_session):
    top = naja.NLUniverse.get().getTopDesign()
    rows = api.find(model_pattern="memory")["matches"]
    for row in rows:
        # Kepler's documented boundary format is top-relative and slash
        # delimited. Its resolver treats a backslash as escaping the next byte.
        names = []
        segment = ""
        escaped = False
        for char in row["boundary_path"]:
            if not escaped and char == "/":
                names.append(segment)
                segment = ""
            elif not escaped and char == "\\":
                escaped = True
            else:
                segment += char
                escaped = False
        names.append(segment)
        assert names == row["path"][1:]
        design = top
        for name, inst_id in zip(names, row["id_path"], strict=True):
            instance = design.getInstance(name)
            assert instance is not None
            assert instance == design.getInstanceByID(inst_id)
            design = instance.getModel()
        assert design.isLeaf()
        assert design.getName() == row["model"]


def test_schematic_paths_resolve(model_session):
    schematic_session = pytest.importorskip("naja_schematic.session")
    for row in api.find(model_pattern="memory")["matches"]:
        assert schematic_session.instance_paths(row["id_path"]) == (
            row["path"][1:], row["id_path"],
        )


def test_model_inventory_matches_raw_occurrence_walk(model_session):
    direct = Counter()

    def walk(design):
        for inst in design.getInstances():
            model = inst.getModel()
            name = model.getName()
            attributes = {attr.getName(): attr.getValue() for attr in model.getAttributes()}
            direct[attributes.get("naja.source_module", name), name] += 1
            walk(model)

    top = naja.NLUniverse.get().getTopDesign()
    for path, model in ((None, top), (["subsystem"], top.getInstance("subsystem").getModel())):
        direct.clear()
        walk(model)
        out = api.get_model_inventory(path, limit=1)
        seen = {}
        while True:
            assert out["total_instances"] == sum(direct.values())
            assert out["total_models"] == len({source for source, _ in direct})
            group, = out["models"]
            assert group["instance_count"] == sum(v["instance_count"] for v in group["variants"])
            for variant in group["variants"]:
                key = group["source_model"], variant["model"]
                assert key not in seen
                seen[key] = variant["instance_count"]
            if not out["has_more"]:
                break
            out = api.get_model_inventory(path, limit=1, cursor=out["next_cursor"])
        assert seen == direct


def test_mcp_model_queries_match_python(model_session):
    async def check():
        async with create_connected_server_and_client_session(server.mcp) as client:
            args = {"model_pattern": "mem*", "scope": ["subsystem"], "leaf": True, "limit": 1}
            result = await client.call_tool("find", args)
            assert not result.isError
            structured = result.structuredContent
            assert structured.get("result", structured) == api.find(**args)
            args = {"path": ["subsystem"], "limit": 1}
            result = await client.call_tool("get_model_inventory", args)
            assert not result.isError
            structured = result.structuredContent
            assert structured.get("result", structured) == api.get_model_inventory(**args)

    asyncio.run(check())
