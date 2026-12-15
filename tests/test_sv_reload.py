# SPDX-License-Identifier: Apache-2.0
"""A second load_systemverilog replaces the loaded design.

Without an explicit reset_universe, the second elaboration used to land in the
same top NLDB and default library as the first one, and najaeda failed with a
misleading "No top design was found after parsing systemverilog". Found while
switching an agent between two CVA6 configurations in one session.
"""
import pytest

from naja_scope import api
from naja_scope.errors import ResolveError, ScopeError
from naja_scope.session import SESSION


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text)
    return str(path)


@pytest.fixture
def two_designs(tmp_path):
    first = _write(tmp_path, "first.sv",
                   "module leaf_a(input logic a, output logic y); assign y = a; endmodule\n"
                   "module first(input logic a, output logic y); leaf_a u(.a(a), .y(y)); endmodule\n")
    second = _write(tmp_path, "second.sv",
                    "module leaf_b(input logic a, output logic y); assign y = ~a; endmodule\n"
                    "module second(input logic a, input logic b, output logic y);\n"
                    "  leaf_b u(.a(a ^ b), .y(y));\n"
                    "endmodule\n")
    return first, second


def test_second_load_replaces_first(two_designs):
    first, second = two_designs
    SESSION.reset()
    assert api.load_systemverilog(files=[first])["top"]["name"] == "first"
    # No reset_universe in between: the new design replaces the old one.
    assert api.load_systemverilog(files=[second])["top"]["name"] == "second"
    status = api.status()
    assert status["top"]["name"] == "second"
    assert status["loaded_files"] == [second]
    children = api.get_hierarchy(path=["second"], depth=1)["root"]["children"]
    assert "leaf_b" in [c["model"] for c in children]
    assert "leaf_a" not in [c["model"] for c in children]
    with pytest.raises(ResolveError):
        api.resolve(["first"])


def test_reload_with_same_module_names(tmp_path):
    v1 = _write(tmp_path, "v1.sv", "module top(input logic a, output logic y); assign y = a; endmodule\n")
    v2 = _write(tmp_path, "v2.sv",
                "module top(input logic a, input logic b, output logic y); assign y = a & b; endmodule\n")
    SESSION.reset()
    api.load_systemverilog(files=[v1])
    api.load_systemverilog(files=[v2])
    assert api.status()["top"]["name"] == "top"
    kinds = {m["kind"] for m in api.resolve(["top", "b"])["matches"]}
    assert kinds  # the second design's extra port b exists


def test_reload_with_explicit_top(two_designs):
    first, second = two_designs
    SESSION.reset()
    api.load_systemverilog(files=[first], top="first")
    assert api.load_systemverilog(files=[second], top="second")["top"]["name"] == "second"


def test_missing_source_keeps_loaded_design(two_designs, tmp_path):
    first, _ = two_designs
    SESSION.reset()
    api.load_systemverilog(files=[first])
    with pytest.raises(ScopeError):
        api.load_systemverilog(files=[str(tmp_path / "does_not_exist.sv")])
    assert api.status()["top"]["name"] == "first"
    with pytest.raises(ScopeError):
        api.load_systemverilog(flist=str(tmp_path / "missing.f"))
    assert api.status()["top"]["name"] == "first"


def test_reload_drops_stale_intent_link(two_designs):
    first, second = two_designs
    SESSION.reset()
    api.load_systemverilog(files=[first], intent=True)
    if not SESSION.intent_available:
        pytest.skip("this najaeda build has no live AST link")
    api.load_systemverilog(files=[second])
    assert not SESSION.intent_available
