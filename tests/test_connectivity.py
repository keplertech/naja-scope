# SPDX-License-Identifier: Apache-2.0
"""Drivers/loads/cone: the resolve -> get_drivers -> get_source workflow."""

from naja_scope import api
from naja_scope.session import SESSION


def test_assign_glue_is_transparent(tmp_path):
    source = tmp_path / "assign_chain.v"
    source.write_text(
        "module assign_chain(input i, output o);\n"
        "  wire n;\n"
        "  assign n = i;\n"
        "  assign o = n;\n"
        "endmodule\n"
    )
    SESSION.reset()
    SESSION.load_verilog([str(source)])

    drivers = api.get_drivers(['assign_chain', 'o'])
    assert drivers["leaf_drivers"] == []
    assert drivers["top_drivers"] == [{"port": ["assign_chain", "i"], "path": ["assign_chain", "i"], "kind": "term", "bit": None, "dir": "input", "term_id": 0, "label": "i"}]

    loads = api.get_loads(['assign_chain', 'i'])
    assert loads["leaf_loads"] == []
    assert loads["top_loads"] == [{"port": ["assign_chain", "o"], "path": ["assign_chain", "o"], "kind": "term", "bit": None, "dir": "output", "term_id": 1, "label": "o"}]


def test_drivers_of_registered_output_is_ff(uart_session):
    out = api.get_drivers(['uart_top', 'tx_o'])
    leaf = out["leaf_drivers"]
    assert len(leaf) == 1, out
    d = leaf[0]
    assert "dff" in d["model"]
    assert d["is_sequential"] is True
    assert d["pin"] == "Q"
    assert "src" in d and "uart.sv" in d["src"]


def test_loads_of_clock_hits_limit(uart_session):
    # FFs are word-level primitives (naja_dffrn__w8), so clk has one load
    # per register (5 here), not per bit.
    out = api.get_loads(['uart_top', 'clk'], limit=3)
    assert len(out["leaf_loads"]) <= 3
    assert out["truncated"] is True


def test_drivers_of_input_port_is_empty_or_top(uart_session):
    out = api.get_drivers(['uart_top', 'tx_start'])
    assert out["leaf_drivers"] == []
    assert len(out["top_drivers"]) >= 1


def test_equipotential_size_reported(uart_session):
    out = api.get_drivers(['uart_top', 'tx_o'])
    assert "equipotential_size" in out
    assert out["equipotential_size"] >= 1


# -- trace_cone (SNLLogicalCone-backed) ---------------------------------------

def test_cone_fanin_reaches_ff(uart_session):
    out = api.trace_cone(['uart_top', 'tx_o'], "fanin")
    assert out["direction"] == "fanin"
    # tx_o is a registered output: the cone is seeded at its driver, the
    # flop's Q pin, which is itself the frontier.
    assert out["node_count"] >= 1
    fr = out["frontier"]
    assert fr["flop_count"] == 1
    ff = fr["flops"][0]
    assert ff["pins"] == ["Q"]
    # Anonymous lowered flop: addressed by its stable `#id` segment, with a
    # display label alongside and actual output nets separately.
    assert ff["path"][:2] == ["uart_top", "u_tx"] and ff["path"][2].startswith("#")
    assert ff["label"] == f"<{ff['path'][-1]}>"
    assert "tx_o" in ff["output_nets"]
    assert "dff" in ff["model"]
    assert "uart.sv" in ff["src"]


def test_cone_traverses_logic_gates_no_blackboxes(uart_session):
    # Lowered and/or/not gates get combinatorial modeling, so the cone crosses
    # them instead of stopping at a `blackbox` barrier.
    out = api.trace_cone(['uart_top', 'u_tx', 'state_n'], "fanin")
    assert out["frontier"]["blackbox_count"] == 0
    assert out["counts_by_kind"].get("blackbox", 0) == 0
    assert out["counts_by_kind"].get("internal", 0) >= 1


def test_cone_cross_hierarchy_summary(uart_session):
    out = api.trace_cone(['uart_top', 'u_tx', 'state_n'], "fanin")
    ch = out["cross_hierarchy"]
    # Root lives in the u_tx subtree; the summary is anchored there.
    assert ch["root_subtree"] == ['uart_top', 'u_tx']
    assert out["frontier"]["flop_count"] >= 1
    # by_subtree counts sum to the full (deduped) flop frontier.
    assert out["frontier"]["flop_count"] == sum(
        b["count"] for b in ch["by_subtree"])
    # outside == every by_subtree bucket that is not the root subtree.
    expect_outside = sum(c["count"] for c in ch["by_subtree"]
                         if c["path"] != ch["root_subtree"])
    assert ch["outside_root_subtree"]["count"] == expect_outside
    assert ch["root_subtree"] not in ch["outside_root_subtree"]["subtrees"]


def test_cone_frontier_bounded(uart_session):
    # Counts stay exact; emitted lists are capped with a truncation marker.
    full = api.trace_cone(['uart_top', 'u_tx', 'state_n'], "fanin")
    capped = api.trace_cone(['uart_top', 'u_tx', 'state_n'], "fanin", max_frontier=1)
    assert capped["frontier"]["flop_count"] == full["frontier"]["flop_count"]
    assert len(capped["frontier"]["flops"]) <= 1
    if full["frontier"]["flop_count"] > 1:
        assert capped["frontier"]["truncated"] is True


def test_cone_fanout_reaches_ff(uart_session):
    out = api.trace_cone(['uart_top', 'tx_start'], "fanout")
    assert out["direction"] == "fanout"
    assert out["frontier"]["flop_count"] >= 1


def _flop_paths(out):
    return {tuple(f["path"]) for f in out["frontier"]["flops"]}


def _uart_state_driver():
    # The state signal is stable across changes in lowering and allocation IDs.
    driver, = api.get_drivers(["uart_top", "u_tx", "state"], bit=0)["leaf_drivers"]
    assert driver["is_sequential"] and driver["pin"] == "Q"
    return driver


def test_cone_port_is_directional_net_is_whole(uart_session):
    # u_tx.tx_busy is both an output port of u_tx and the net inside u_tx that
    # also feeds u_div_cnt.en. As a port it is a pin: fanout goes outward only.
    port = api.trace_cone(['uart_top', 'u_tx', 'tx_busy'], "fanout")
    assert port["seed"] == "pin"
    assert _flop_paths(port) == set()
    assert [p["port"] for p in port["frontier"]["ports"]] == [['uart_top', 'tx_busy']]
    # As a net it covers every load, on both sides of the u_tx boundary.
    net = api.trace_cone(['uart_top', 'u_tx', 'tx_busy'], "fanout", kind="net")
    assert net["seed"] == "net"
    assert ('uart_top', 'u_tx', 'u_div_cnt', '#7') in _flop_paths(net)
    assert [p["port"] for p in net["frontier"]["ports"]] == [['uart_top', 'tx_busy']]


def test_cone_submodule_input_port_stays_inside(uart_session):
    # Fanout of u_div_cnt's input `en` reaches only u_div_cnt's register, not
    # the top-level tx_busy port that shares the same net outside.
    out = api.trace_cone(['uart_top', 'u_tx', 'u_div_cnt', 'en'], "fanout")
    assert _flop_paths(out) == {('uart_top', 'u_tx', 'u_div_cnt', '#7')}
    assert out["frontier"]["ports"] == []


def test_cone_kind_net_and_missing_kind(uart_session):
    import pytest
    from naja_scope.errors import ScopeError
    # The net `en` inside u_div_cnt is the same equipotential as tx_busy, so
    # as a net it also reaches the top-level tx_busy output.
    net = api.trace_cone(['uart_top', 'u_tx', 'u_div_cnt', 'en'], "fanout", kind="net")
    assert _flop_paths(net) == {('uart_top', 'u_tx', 'u_div_cnt', '#7')}
    assert [p["port"] for p in net["frontier"]["ports"]] == [['uart_top', 'tx_busy']]
    # A leaf-cell pin has no net of that name.
    q_path = _uart_state_driver()["pin_path"]
    with pytest.raises(ScopeError):
        api.trace_cone(q_path, "fanin", kind="net")


def test_cone_shared_net_reaches_every_load(uart_session):
    # clr_cnt = (state == IDLE) shares its comparator with tx_busy and the FSM
    # case mux: every load of the net is in the cone, matching get_loads.
    out = api.trace_cone(['uart_top', 'u_tx', 'clr_cnt'], "fanout")
    assert out["seed"] == "net"
    assert _flop_paths(out) == {
        tuple(_uart_state_driver()["path"]),
        ('uart_top', 'u_tx', 'u_bit_cnt', '#6'),
        ('uart_top', 'u_tx', 'u_div_cnt', '#7'),
    }


def test_cone_frontier_lists_reached_pins(uart_session):
    out = api.trace_cone(['uart_top', 'u_tx', 'u_div_cnt', 'en'], "fanout")
    [flop] = out["frontier"]["flops"]
    assert flop["path"] == ['uart_top', 'u_tx', 'u_div_cnt', '#7']
    assert flop["pins"] == ['D[0]', 'D[1]', 'D[2]', 'D[3]']
    # node_count counts crossed pins; cell_count counts distinct leaf cells.
    assert out["cell_count"] >= 1
    assert out["node_count"] > out["cell_count"]


def test_cone_fanin_of_register_output_is_the_register(uart_session):
    driver = _uart_state_driver()
    out = api.trace_cone(driver["pin_path"], "fanin")
    [flop] = out["frontier"]["flops"]
    assert flop["path"] == driver["path"]
    assert flop["pins"] == ['Q[0]', 'Q[1]']


def test_cone_fanin_of_top_input_is_the_port(uart_session):
    out = api.trace_cone(['uart_top', 'tx_start'], "fanin")
    assert [p["port"] for p in out["frontier"]["ports"]] == [['uart_top', 'tx_start']]
    assert out["frontier"]["flop_count"] == 0


def test_cone_rejects_bad_direction(uart_session):
    import pytest

    from naja_scope.errors import ScopeError
    with pytest.raises(ScopeError):
        api.trace_cone(['uart_top', 'tx_o'], "sideways")
