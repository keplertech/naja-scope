# SPDX-License-Identifier: Apache-2.0
"""Compressed inputs and power-aware netlists (najaeda>=0.8.5).

najaeda reads gzip-compressed SystemVerilog, VHDL, gate-level Verilog and
Liberty, recognising compression by content. naja-scope passes such files
through unchanged and inflates them itself when get_source quotes them.
Liberty pg_pin groups are recorded without becoming terms, so netlists that
connect supply pins by name (LVS, OpenROAD -include_pwr_gnd) load.
"""
import gzip
import os
import shutil

import pytest

from naja_scope import api
from naja_scope.session import SESSION

HERE = os.path.dirname(__file__)
UART = os.path.join(HERE, "fixtures", "uart.sv")
LIB = os.path.join(HERE, "..", "examples", "stdcells.lib")
NETLIST = os.path.join(HERE, "..", "examples", "counter2.v")


def _gzip(src, dst):
    with open(src, "rb") as fin, gzip.open(dst, "wb") as fout:
        shutil.copyfileobj(fin, fout)
    return str(dst)


@pytest.fixture(autouse=True)
def _reset():
    SESSION.reset()
    yield
    SESSION.reset()


def test_gzip_systemverilog_loads_and_quotes_source(tmp_path):
    plain = api.load_systemverilog([UART], top="uart_top")
    plain_stats = api.get_stats()
    SESSION.reset()

    gz = _gzip(UART, tmp_path / "uart.sv.gz")
    out = api.load_systemverilog([gz], top="uart_top")
    assert out["top"]["model"] == plain["top"]["model"]
    assert api.get_stats() == plain_stats

    src = api.get_source(['uart_top', 'tx_o'])
    assert "error" not in src, src
    assert "uart.sv.gz:" in src["src"]
    assert "tx_o" in src["text"]


def test_gzip_gate_level_and_liberty(tmp_path):
    api.load_liberty([LIB])
    api.load_verilog([NETLIST])
    plain_stats = api.get_stats()
    SESSION.reset()

    api.load_liberty([_gzip(LIB, tmp_path / "stdcells.lib.gz")])
    api.load_verilog([_gzip(NETLIST, tmp_path / "counter2.v.gz")])
    assert api.get_stats() == plain_stats


def test_truncated_gzip_is_a_load_error(tmp_path):
    gz = _gzip(UART, tmp_path / "uart.sv.gz")
    data = open(gz, "rb").read()
    cut = tmp_path / "cut.sv.gz"
    cut.write_bytes(data[: len(data) // 2])
    with pytest.raises(Exception):
        api.load_systemverilog([str(cut)], top="uart_top")


PG_LIB = """library (pg) {
  cell (INV) {
    pg_pin (VDD) { pg_type : primary_power ; }
    pg_pin (VSS) { pg_type : primary_ground ; }
    pin (I) { direction : input ; }
    pin (Z) { direction : output ; function : "!I" ; }
  }
}
"""

PG_NETLIST = """module top (input a, output y);
  wire VDD, VSS;
  INV u_inv (.VDD(VDD), .VSS(VSS), .I(a), .Z(y));
endmodule
"""


def test_power_aware_netlist_drops_pg_connections(tmp_path):
    lib = tmp_path / "pg.lib"
    lib.write_text(PG_LIB)
    net = tmp_path / "top.v"
    net.write_text(PG_NETLIST)
    api.load_liberty([str(lib)])
    api.load_verilog([str(net)])
    # Supply pins are not terms; the logic connectivity is intact.
    drivers = api.get_drivers(['top', 'y'])
    [drv] = drivers["leaf_drivers"]
    assert drv["path"] == ['top', 'u_inv'] and drv["pin"] == "Z"
    cone = api.trace_cone(['top', 'y'], "fanin")
    assert [p["port"] for p in cone["frontier"]["ports"]] == [['top', 'a']]


VHDL = """library ieee;
use ieee.std_logic_1164.all;
entity wire_top is
  port (a : in std_logic; y : out std_logic);
end entity;
architecture rtl of wire_top is
begin
  y <= a;
end architecture;
"""


def test_gzip_vhdl(tmp_path):
    src = tmp_path / "wire.vhd"
    src.write_text(VHDL)
    gz = _gzip(src, tmp_path / "wire.vhd.gz")
    with pytest.warns(RuntimeWarning, match="Beta"):
        out = api.load_vhdl(gz, top="wire_top")
    assert out["top"]["model"] == "wire_top"
    assert out["top"]["terms"] == 2
    [drv] = api.get_drivers(['wire_top', 'y'])["top_drivers"]
    assert drv["port"] == ['wire_top', 'a']
