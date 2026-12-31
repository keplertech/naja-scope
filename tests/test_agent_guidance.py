# SPDX-License-Identifier: Apache-2.0
"""Instructions, failed lookups and cone results point to calls that work."""
import ast
import asyncio
import json
import re
import sys
from importlib import metadata

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from naja_scope import api, schematic, server, snl
from naja_scope.errors import ResolveError
from naja_scope.session import SESSION


def test_client_receives_instructions():
    async def check():
        async with create_connected_server_and_client_session(server.mcp) as client:
            # The helper has initialized already; repeat it to read the result.
            text = (await client.initialize()).instructions
            tools = {t.name for t in (await client.list_tools()).tools}
        assert text == server.INSTRUCTIONS
        assert 0 < len(text) <= 900
        named = set(re.findall(r"\b(?:status|find|[a-z]+_[a-z_]+)\b", text)) - {"u_core"}
        assert {"status", "find", "load_systemverilog", "load_vhdl", "load_verilog",
                "load_liberty", "export_schematic"} <= named
        assert named <= tools
    asyncio.run(check())


# -- failed lookups ------------------------------------------------------------

def failed(path, **kwargs):
    with pytest.raises(ResolveError) as exc:
        api.resolve(path, **kwargs)
    return exc.value


def call_tool(name, arguments):
    _, structured = asyncio.run(server.mcp.call_tool(name, arguments))
    return structured.get("result", structured)


def run_suggested(message):
    """Run the call at the end of an error message, through the MCP server."""
    call = ast.parse(message.split("; try ", 1)[1], mode="eval").body
    arguments = {k.arg: ast.literal_eval(k.value) for k in call.keywords}
    result = call_tool(call.func.id, arguments)
    assert "error" not in result
    return call.func.id, arguments, result


def test_close_match_message_is_unchanged(uart_session):
    error = failed(["u_tx", "state_nn"])
    assert error.suggestions
    assert str(error) == ("element 1 'state_nn' not found under ['uart_top', 'u_tx']; did you mean "
                          + ", ".join(map(repr, error.suggestions)) + "?")


def test_no_match_finds_the_name_elsewhere(uart_session):
    error = failed(["baud_tick"])
    assert not error.suggestions
    assert str(error).startswith("element 0 'baud_tick' not found under ['uart_top']; try ")
    tool, arguments, result = run_suggested(str(error))
    assert (tool, arguments) == ("find", {"pattern": ["**", "*baud_tick*"]})
    assert ["uart_top", "u_tx", "baud_tick"] in [m["path"] for m in result["matches"]]
    assert "suggestions" not in error.to_dict()


@pytest.mark.parametrize("name", ["zz*9?[]", "[!k]", "**", 'q"\\w', "é*"])
def test_no_match_escapes_the_segment(uart_session, name):
    from najaeda import naja
    owner = api.resolve_path(SESSION, ["u_tx", "u_bit_cnt"])[0].obj
    naja.SNLScalarNet.create(owner.design, name)
    tool, _, result = run_suggested(str(failed([name])))
    assert tool == "find"
    # Only the literal name matches, not everything the glob would cover.
    assert {m["path"][-1] for m in result["matches"]} == {name}


def test_unknown_id_browses_the_parent(uart_session):
    # The top has no anonymous objects, so no id is close to this one.
    tool, arguments, result = run_suggested(str(failed(["#99999"])))
    assert (tool, arguments) == ("get_hierarchy", {"path": ["uart_top"]})
    assert ["uart_top", "u_tx"] in [c["path"] for c in result["root"]["children"]]


@pytest.mark.parametrize("kind", [None, "instance", "term", "net"])
@pytest.mark.parametrize("value", [2**31 - 1, 2**31, 2**32 - 1, 2**32])
def test_very_large_id_is_not_found(uart_session, value, kind):
    error = failed([f"#{value}"], kind=kind)
    assert str(error) == (f"element 0 '#{value}' not found under ['uart_top']; "
                          'try get_hierarchy(path=["uart_top"])')


@pytest.mark.parametrize("segment", ["zzzz", "#99999"])
def test_missing_pin_lists_the_pins_of_a_leaf(uart_session, segment):
    leaf = api.trace_cone(["u_tx", "state_n"], "fanin")["frontier"]["flops"][0]["path"]
    error = failed(leaf + [segment], kind="term")
    assert not error.suggestions
    tool, _, result = run_suggested(str(error))
    assert tool == "find"
    assert leaf + ["Q"] in [m["path"] for m in result["matches"]]


# -- next step after a cone ----------------------------------------------------

CONES = """
module top(input clk, input [3:0] a, b, input [255:0] w, output [3:0] y,
           output [255:0] wo, output undriven_o);
  logic [3:0] n, q;
  logic undriven, tied;
  assign tied = 1'b1;
  assign n[1:0] = a[1:0] & b[1:0];
  assign n[3:2] = a[3:2] | q[3:2];
  always_ff @(posedge clk) q <= n;
  assign y = q ^ {4{tied}};
  assign wo = ~w;
  assign undriven_o = undriven;
endmodule
"""


@pytest.fixture
def cones(tmp_path):
    source = tmp_path / "cones.sv"
    source.write_text(CONES)
    SESSION.reset()
    api.load_systemverilog([str(source)], top="top")
    yield
    SESSION.reset()


@pytest.fixture
def installed(monkeypatch):
    monkeypatch.setattr(metadata, "version", lambda name: "0.10.0")


def test_next_step_repeats_the_selection(cones, installed):
    for bit in (None, 2, "2:1"):
        step = api.trace_cone(["y"], "fanin", bit=bit)["next_step"]
        target = {"path": ["top", "y"], **({} if bit is None else {"bit": bit})}
        assert step == {"tool": "export_schematic", "arguments": {"traces": [target]}}
        assert len(json.dumps(step)) < 300


def test_next_step_absent(cones, installed):
    assert "next_step" in api.trace_cone(["n"], "fanin")
    assert "next_step" not in api.trace_cone(["n"], "fanout")
    for name in ("undriven", "undriven_o", "tied"):
        assert "next_step" not in api.trace_cone([name], "fanin"), name
    # export_schematic draws at most 200 bits.
    assert "next_step" not in api.trace_cone(["wo"], "fanin")
    assert "next_step" in api.trace_cone(["wo"], "fanin", bit="199:0")


def test_next_step_omitted_when_long(cones, installed):
    from najaeda import naja
    top = snl.top_design()
    for length, present in ((100, True), (300, False)):
        name = "p" * length
        port = naja.SNLScalarTerm.create(top, naja.SNLTerm.Direction.Input, name)
        port.setNet(naja.SNLScalarNet.create(top, name))
        assert ("next_step" in api.trace_cone([name], "fanin")) is present


@pytest.mark.parametrize("version", [None, "0.7.9"])
def test_next_step_needs_a_supported_schematic(cones, monkeypatch, version):
    def installed_version(name):
        if version is None:
            raise metadata.PackageNotFoundError(name)
        return version
    monkeypatch.setattr(metadata, "version", installed_version)
    assert "next_step" not in api.trace_cone(["n"], "fanin")


def test_next_step_check_does_not_import_the_package(cones, installed, monkeypatch):
    monkeypatch.setitem(sys.modules, "naja_schematic", None)  # importing would raise
    assert "next_step" in api.trace_cone(["n"], "fanin")
    assert schematic._viewer is None


@pytest.mark.parametrize("path,bit,kind", [
    (["y"], None, None), (["y"], 0, None), (["y"], "3:2", None),
    (["n"], None, None), (["n"], "2:1", None), (["q"], None, "net"), (["a"], None, "net")])
def test_next_step_exports_the_cone(cones, tmp_path, path, bit, kind):
    import xml.etree.ElementTree as ET
    pytest.importorskip("naja_schematic")
    cone = api.trace_cone(path, "fanin", bit=bit, kind=kind)
    file = tmp_path / "cone.svg"
    result = call_tool(cone["next_step"]["tool"],
                       {**cone["next_step"]["arguments"], "file": str(file)})
    assert result["bytes"] == file.stat().st_size
    drawn = {e.get("data-id-path") for e in ET.parse(file).getroot().iter()
             if e.get("class") == "instance"}
    flops = {",".join(str(i) for i in api.resolve_path(SESSION, f["path"])[0].obj.snlpath.getInstanceIDs())
             for f in cone["frontier"]["flops"]}
    assert flops <= drawn
    assert schematic._viewer is None
