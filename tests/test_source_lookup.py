# SPDX-License-Identifier: Apache-2.0
"""From source lines to design objects, and whole statements behind a cell."""
import os
import shutil

import pytest

from naja_scope import api
from naja_scope.errors import ScopeError

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
SV = os.path.join(FIXTURES, "source_lookup.sv")


def line_of(text, path=SV):
    with open(path, encoding="utf-8") as f:
        hits = [n for n, line in enumerate(f, 1) if text in line]
    assert len(hits) == 1, (text, hits)
    return hits[0]


@pytest.fixture
def design(monkeypatch):
    monkeypatch.chdir(FIXTURES)  # $readmemh paths are relative to the cwd
    api.reset_universe()
    api.load_systemverilog([SV], top="src_top")
    yield
    api.reset_universe()


def models(out):
    return sorted(m["model"] for m in out["matches"])


def test_line_finds_its_operator_not_the_whole_statement(design):
    out = api.find_source(SV, line_of("| (c ^ a)"))
    assert out["relation"] == "cell"
    match, = out["matches"]
    assert match["model"] == "naja_bitwise_xor__n2_w4"
    first, last = line_of("assign y ="), line_of("| {4{addr[0]}}")
    assert match["statement"].endswith(f"source_lookup.sv:{first}-{last}")
    # The path is usable as is.
    assert api.resolve(match["path"])["matches"][0]["model"] == match["model"]


def test_range_finds_every_cell_of_the_statement(design):
    out = api.find_source(SV, line_of("assign y ="), line_of("| {4{addr[0]}}"))
    assert models(out) == ["naja_bitwise_and__n2_w4", "naja_bitwise_or__n3_w4",
                           "naja_bitwise_xor__n2_w4"]
    assert out["total"] == 3 and not out["has_more"]


def test_operator_wins_over_enclosing_always_block(design):
    assert models(api.find_source(SV, line_of("q <= a + b"))) == ["naja_add__w4"]
    # Nothing is narrower on the reset line: the register is the answer.
    assert models(api.find_source(SV,
                                  line_of("      q <= '0;"))) == ["naja_dffrn__w4"]


def test_async_set_reset_register(design):
    match, = api.find_source(SV, line_of("else if (!set_n)"))["matches"]
    assert match["model"].startswith("naja_dff_async_sr__w4")
    fanout = api.trace_cone(["src_top", "set_n"], "fanout")["frontier"]["flops"]
    assert [(f["path"], f["pins"]) for f in fanout] == [(match["path"], ["S"])]
    assert api.get_stats()["flat_register_bits"] == 8


def test_read_only_memory(design):
    out = api.find_source(SV, line_of("$readmemh"), line_of("$readmemh"))
    if out["relation"] != "cell":  # the memory comes from its declaration
        out = api.find_source(SV, line_of("logic [7:0] rom"))
    match, = out["matches"]
    assert match["path"] == ["src_top", "rom_mem"]
    memory, = api.get_module_card("src_top")["memories"]
    assert (memory["kind"], memory["bits"], memory["initialized"]) == ("rom", 64, True)
    assert memory["init_preview"].startswith("64'b00001000")
    # Reads are combinational: the cone continues to the address port.
    cone = api.trace_cone(["src_top", "rom_o"], "fanin")["frontier"]
    assert {tuple(p["path"]) for p in cone["ports"]} == {("src_top", "addr")}


def test_module_definition_and_instantiation(design):
    definition = api.find_source(SV, line_of("module src_leaf"))
    assert definition["relation"] == "module"
    assert [m["path"][-1] for m in definition["matches"]] == ["src_top_g_0_u_leaf", "src_top_g_1_u_leaf"]
    written = api.find_source(SV, line_of("src_leaf u_leaf"))
    assert written["relation"] == "cell"
    assert [m["path"] for m in written["matches"]] == [
        m["path"] for m in definition["matches"]]


def test_occurrences_scope_and_pagination(design):
    line = line_of("assign o = ~i")
    out = api.find_source(SV, line)
    assert out["total"] == 2
    assert {tuple(m["path"][:2]) for m in out["matches"]} == {
        ("src_top", "src_top_g_0_u_leaf"), ("src_top", "src_top_g_1_u_leaf")}
    first = api.find_source(SV, line, limit=1)
    second = api.find_source(SV, line, limit=1, cursor=first["next_cursor"])
    assert first["matches"] + second["matches"] == out["matches"]
    assert first["has_more"] and not second["has_more"]
    scoped = api.find_source(SV, line, scope=["src_top", "src_top_g_1_u_leaf"])
    assert scoped["matches"] == out["matches"][1:]


def test_plain_assignments_name_the_signal_they_drive(design):
    out = api.find_source(SV, line_of("assign n[2:1]"))
    assert out["relation"] == "assign"
    match, = out["matches"]
    assert (match["kind"], match["path"], match["bits"]) == ("net", ["src_top", "n"], [1, 2])
    whole, = api.find_source(SV, line_of("assign z = n"))["matches"]
    assert whole["path"] == ["src_top", "z"] and "bits" not in whole
    assert api.get_loads(match["path"], kind="net", bit=1)["leaf_loads"] is not None


def test_declarations(design):
    net, = api.find_source(SV, line_of("logic [3:0] n;"))["matches"]
    assert (net["kind"], net["path"], net["width"]) == ("net", ["src_top", "n"], 4)
    out = api.find_source(SV, line_of("a, b, c,"))
    assert out["relation"] == "declaration"
    assert [(m["kind"], m["path"][-1]) for m in out["matches"]] == [
        ("term", "a"), ("term", "b"), ("term", "c")]


def test_file_names(design, tmp_path):
    line = line_of("assign o = ~i")
    expected = api.find_source(SV, line)["matches"]
    for name in ("source_lookup.sv", "fixtures/source_lookup.sv", "./source_lookup.sv",
                 r"fixtures\source_lookup.sv"):
        assert api.find_source(name, line)["matches"] == expected
    with pytest.raises(ScopeError, match="Nothing in the design") as err:
        api.find_source("source_lookpu.sv", line)
    assert err.value.suggestions == ["source_lookup.sv"]
    # A partial file name is not a path component.
    with pytest.raises(ScopeError):
        api.find_source("lookup.sv", line)


def test_ambiguous_file_name(tmp_path):
    paths = []
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        path = tmp_path / name / "cell.sv"
        path.write_text(f"module {name}(input logic i, output logic o);\n"
                        "  assign o = ~i;\nendmodule\n")
        paths.append(str(path))
    top = tmp_path / "top.sv"
    top.write_text("module top(input logic i, output logic a, b);\n"
                   "  one u1(.i, .o(a));\n  two u2(.i, .o(b));\nendmodule\n")
    try:
        api.load_systemverilog(paths + [str(top)], top="top")
        with pytest.raises(ScopeError, match="ambiguous") as err:
            api.find_source("cell.sv", 2)
        assert len(err.value.suggestions) == 2
        match, = api.find_source("two/cell.sv", 2)["matches"]
        assert match["path"][:2] == ["top", "u2"]
    finally:
        api.reset_universe()


def test_no_result_and_invalid_lines(design):
    out = api.find_source(SV, line_of("assign z = n;") + 1)  # a blank line
    assert (out["relation"], out["total"], out["matches"]) == (None, 0, [])
    assert out["note"]
    for lines in ((0, None), (5, 4), (True, None), ("3", None)):
        with pytest.raises(ScopeError):
            api.find_source(SV, *lines)


def test_get_source_shows_the_whole_statement(design):
    match, = api.find_source(SV, line_of("| (c ^ a)"))["matches"]
    out = api.get_source(match["path"], context_lines=0)
    assert out["statement"]["kind"] == "continuous_assignment"
    assert out["text"].splitlines()[0].strip().startswith("assign y")
    assert out["text"].splitlines()[-1].strip() == "| {4{addr[0]}};"
    assert out["src"].endswith(f":{line_of('| (c ^ a)')}")
    # Procedural logic records no statement.
    flop, = api.find_source(SV, line_of("else if (!set_n)"))["matches"]
    assert "statement" not in api.get_source(flop["path"])


def test_snapshot_keeps_lookup(design, tmp_path):
    lines = [line_of(t) for t in ("| (c ^ a)", "assign n[2:1]", "logic [3:0] n;",
                                  "module src_leaf", "else if (!set_n)")]
    before = [api.find_source(SV, line) for line in lines]
    api.save_snapshot(str(tmp_path / "snap"))
    api.reset_universe()
    api.load_snapshot(str(tmp_path / "snap"))
    assert [api.find_source(SV, line) for line in lines] == before


def test_vhdl_statement(tmp_path):
    source = tmp_path / "gate.vhd"
    source.write_text(
        "library ieee;\nuse ieee.std_logic_1164.all;\n"
        "entity gate is port (a, b, c : in std_logic; y : out std_logic); end;\n"
        "architecture rtl of gate is begin\n"
        "  y <= (a and b)\n    or c;\nend;\n")
    try:
        api.load_vhdl(str(source), top="gate")
        out = api.find_source("gate.vhd", 5)
        assert out["relation"] == "cell"
        assert all(api.get_source(m["path"])["statement"]["src"].endswith("gate.vhd:5-6")
                   for m in out["matches"])
    finally:
        api.reset_universe()


def test_rtl_line_to_yosys_gates(tmp_path):
    netlist = tmp_path / "net.v"
    netlist.write_text(
        'module top(input a, input b, output y);\n'
        '  (* src = "design.sv:7.3-7.20" *)\n'
        '  leaf g1(.i(a), .o(y));\nendmodule\n'
        'module leaf(input i, output o);\n  assign o = i;\nendmodule\n')
    try:
        api.load_verilog([str(netlist)], yosys_source_attributes=True)
        match, = api.find_source("design.sv", 7)["matches"]
        assert match["path"] == ["top", "g1"]
        assert match["src"] == "design.sv:7"
    finally:
        api.reset_universe()


def test_registered_as_a_read_only_tool():
    import asyncio

    from naja_scope.server import mcp
    tool, = [t for t in asyncio.run(mcp.list_tools()) if t.name == "find_source"]
    assert tool.annotations.readOnlyHint
    assert tool.inputSchema["required"] == ["file", "line"]


def test_grouped_expression_export(design, tmp_path):
    pytest.importorskip("naja_schematic")
    sizes = {}
    for grouped in (False, True):
        file = tmp_path / f"{grouped}.svg"
        api.export_schematic(str(file), traces=[{"path": ["src_top", "y"]}],
                             view_options={"group_expressions": grouped,
                                           "instance_label": "model"})
        sizes[grouped] = file.read_text()
    assert "naja_bitwise_xor" in sizes[False]
    assert "naja_bitwise_xor" not in sizes[True]


def test_index_follows_the_loaded_design(design, tmp_path):
    line = line_of("assign o = ~i")
    assert api.find_source(SV, line)["total"] == 2
    other = tmp_path / "other.sv"
    other.write_text("module other(input logic i, output logic o);\n"
                     "  assign o = ~i;\nendmodule\n")
    api.load_systemverilog([str(other)], top="other")
    match, = api.find_source("other.sv", 2)["matches"]
    assert match["path"][0] == "other"
    with pytest.raises(ScopeError, match="Nothing in the design"):
        api.find_source("source_lookup.sv", line)


def test_top_module_definition_has_no_instance(design):
    out = api.find_source(SV, line_of("module src_top"))
    assert out["relation"] is None
    assert "top module" in out["note"]


def test_leaf_scope_has_nothing_below_it(design):
    line = line_of("| (c ^ a)")
    leaf, = api.find_source(SV, line)["matches"]
    assert api.find_source(SV, line, scope=leaf["path"])["total"] == 0
