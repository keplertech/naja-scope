# SPDX-License-Identifier: Apache-2.0
"""A latched signal feeding an automatically blackboxed module.

Najaeda 0.8.13 rejects it with "Multiple drivers on latch output", counting the
inout ports of automatic blackboxes as drivers (naja #745). 0.8.14 fixes it.
Run with a chosen najaeda environment; exits nonzero on elaboration failure.
"""
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from najaeda import naja

SOURCE = """module top(input en, input [3:0] d);
  reg [3:0] q;
  unknown_macro u_macro(.i(q));
  always @(*) if (en) q = d;
endmodule
"""

print(f"najaeda {version('najaeda')}", flush=True)
universe = naja.NLUniverse.create()
db = naja.NLDB.create(universe)
universe.setTopDB(db)
with TemporaryDirectory() as directory:
    source = Path(directory) / "latched_blackbox_input.sv"
    source.write_text(SOURCE, encoding="utf-8")
    top = db.loadSystemVerilog([str(source)], diagnostics_report_path=None,
                               blackbox_unknown_modules=True)
    print(f"Elaborated {top.getName()}")
