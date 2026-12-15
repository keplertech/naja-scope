# SPDX-License-Identifier: Apache-2.0
"""Empty connectivity and structural alias recovery through public queries."""

import pytest

from najaeda import naja
from naja_scope import api, seed, server, snl


@pytest.fixture
def load_sv(tmp_path):
    def load(source):
        path = tmp_path / "seeds.sv"
        path.write_text(source)
        api.reset_universe()
        api.load_systemverilog([str(path)], intent=True)
    yield load
    api.reset_universe()


def test_procedural_value_alias(load_sv):
    load_sv("""module pv(input logic a, b, sel, output logic y);
      logic t;
      always_comb begin
        t = a & b;
        y = t ? a : sel;
      end
    endmodule
    """)
    path = ["pv", "t"]
    out = api.trace_cone(path, "fanout")
    info, = out["seed_diagnostics"]
    assert out["seed_status"] == info["seed_status"] == "aliased"
    assert (info["driver_count"], info["load_count"]) == (1, 0)
    assert info["note"]
    step, = info["alias_chain"]
    assert step["from"]["path"] == path
    assert step["to"]["path"][-1].startswith("#")
    assert step["cell"]["model"] == "assign"
    assert out["cell_count"] >= 1
    assert [port["path"] for port in out["frontier"]["ports"]] == [["pv", "y"]]
    loads = api.get_loads(path)
    assert [(pin["model"], pin["pin"]) for pin in loads["leaf_loads"]] == [
        ("naja_mux2__w1", "S"),
    ]
    assert loads["seed_diagnostics"] == out["seed_diagnostics"]
    assert server.trace_cone(path, "fanout") == out
    assert server.get_loads(path) == loads


def test_unused_undriven_constant_and_normal_bits(load_sv):
    load_sv("""module seeds(input logic a, b, output logic y, z, t);
      wire unused, undriven;
      wire [2:0] mixed;
      assign unused = a;
      assign mixed[2] = b;
      assign mixed[1] = 1'b1;
      assign y = ~mixed[2];
      assign z = ~mixed[0];
      assign t = ~undriven;
    endmodule
    """)
    unused = api.trace_cone(["seeds", "unused"], "fanout")
    assert unused["seed_status"] == "no_loads"
    assert unused["note"] and unused["cell_count"] == 0
    assert not any(unused["frontier"][key] for key in ("ports", "blackboxes", "flops"))
    assert api.get_loads(["seeds", "unused"])["seed_diagnostics"] == unused["seed_diagnostics"]

    path = ["seeds", "undriven"]
    undriven = api.trace_cone(path, "fanin")
    assert undriven["seed_status"] == "no_drivers"
    assert undriven["note"]
    drivers = api.get_drivers(path)
    assert drivers["seed_diagnostics"] == undriven["seed_diagnostics"]
    assert server.get_drivers(path) == drivers

    path = ["seeds", "mixed"]
    mixed = api.trace_cone(path, "fanin")
    assert mixed["seed_status"] == "mixed"
    bits = {info["bit"]: info for info in mixed["seed_diagnostics"]}
    assert {i: info["seed_status"] for i, info in bits.items()} == {
        0: "no_drivers", 1: "constant", 2: "ok",
    }
    assert bits[1]["constant"] == "1"
    assert bits[2]["note"] is None
    assert (bits[2]["driver_count"], bits[2]["load_count"]) == (1, 1)
    assert [port["path"] for port in mixed["frontier"]["ports"]] == [["seeds", "b"]]
    assert api.get_drivers(path, bit=1)["seed_status"] == "constant"


def test_fanin_recovers_an_independent_driver_across_assign(tmp_path):
    path = tmp_path / "mirror.v"
    path.write_text("""module mirror(input a, output y);
      wire undriven, shared;
      assign shared = undriven;
      assign shared = a;
      assign y = shared;
    endmodule
    """)
    api.reset_universe()
    api.SESSION.load_verilog([str(path)])
    try:
        seed = ["mirror", "undriven"]
        out = api.trace_cone(seed, "fanin")
        info, = out["seed_diagnostics"]
        assert info["seed_status"] == "aliased"
        assert (info["driver_count"], info["load_count"]) == (0, 1)
        assert info["alias_chain"][0]["to"]["path"] == ["mirror", "shared"]
        assert [p["path"] for p in out["frontier"]["ports"]] == [["mirror", "a"]]
        assert api.get_drivers(seed)["seed_diagnostics"] == out["seed_diagnostics"]
    finally:
        api.reset_universe()


def test_buffer_alias_with_sibling_nets_and_limit(load_sv, monkeypatch):
    load_sv("""module branches(input a, output y, z);
      wire t, p, q, dangling, c0, c1;
      assign p = a;
      assign q = a;
      assign y = ~p;
      assign z = ~q;
      assign c0 = c1;
      assign c1 = c0;
      assign dangling = c0;
    endmodule
    """)
    design = snl.top_design()
    library = naja.NLLibrary.createPrimitives(snl.top_db(), "custom")
    model = naja.SNLDesign.createPrimitive(library, "unity")
    input_pin = naja.SNLScalarTerm.create(model, snl.DIR_INPUT, "A")
    output_pin = naja.SNLScalarTerm.create(model, snl.DIR_OUTPUT, "Y")
    model.setTruthTable(0b10)
    instance = naja.SNLInstance.create(design, model, "u")
    instance.getInstTerm(input_pin).setNet(design.getNet("a"))
    instance.getInstTerm(output_pin).setNet(design.getNet("t"))

    path = ["branches", "t"]
    out = api.trace_cone(path, "fanout")
    info, = out["seed_diagnostics"]
    assert info["seed_status"] == "aliased"
    assert info["alias_chain"][0]["cell"]["model"] == "unity"
    assert {step["to"]["path"][-1] for step in info["alias_chain"]} == {"a", "p", "q"}
    assert [port["path"][-1] for port in out["frontier"]["ports"]] == ["y", "z"]

    cycle, = api.trace_cone(["branches", "dangling"], "fanout")["seed_diagnostics"]
    assert cycle["seed_status"] == "no_loads"
    assert "alias_truncated" not in cycle

    monkeypatch.setattr(seed, "MAX_ALIAS_NETS", 2)
    limited, = api.trace_cone(path, "fanout")["seed_diagnostics"]
    assert limited["seed_status"] == "no_loads"
    assert limited["alias_truncated"]


def test_source_links_identify_condition_cells(load_sv):
    load_sv("""module evidence(input logic a, b, sel, output logic y);
      logic t;
      always_comb begin
        t = 0;
        if (sel)
          t = a;
        if (t)
          y = b;
        else
          y = a;
      end
    endmodule
    """)
    # This small RTL lowers through an assign. Duplicate its mux onto the
    # named net to exercise the separately lowered case seen in CVA6.
    design = snl.top_design()
    t = design.getNet("t")
    assign_pin, = t.getInstTerms()
    assign = assign_pin.getInstance()
    assert assign.getModel().isAssign()
    value = next(pin.getNet() for pin in assign.getInstTerms()
                 if pin.getDirection() == snl.DIR_INPUT)
    mux = next(pin.getInstance() for pin in value.getInstTerms()
               if pin.getDirection() == snl.DIR_OUTPUT)
    copy = naja.SNLInstance.create(design, mux.getModel(), "named_value")
    for pin in mux.getInstTerms():
        target = t if pin.getDirection() == snl.DIR_OUTPUT else pin.getNet()
        copy.getInstTerm(pin.getBitTerm()).setNet(target)
    assign.destroy()

    out = api.trace_cone(["evidence", "t"], "fanout")
    info, = out["seed_diagnostics"]
    assert info["seed_status"] == "no_loads"
    assert info["drivers"][0]["model"] == "naja_mux2__w1"
    site, = info["rtl_reads"]
    assert site["src"].endswith("seeds.sv:7")
    assert site["statement"] == "if (t)"
    assert api.trace_cone(**site["cells"][0]["follow_up"]["arguments"])["node_count"] > 1
