# SPDX-License-Identifier: Apache-2.0
"""Id-based primitive pin and anonymous net addressing through the raw API."""
import xml.etree.ElementTree as ET

import pytest
from najaeda import naja

from naja_scope import api, schematic, snl
from naja_scope.errors import ResolveError, ScopeError
from naja_scope.resolve import resolve_path
from naja_scope.runtime import DESIGN_LOCK
from naja_scope.session import SESSION


@pytest.fixture(params=[pytest.param(0b1000, id="and"), pytest.param(0b1110, id="or")])
def gate(request):
    # Create unnamed terms directly so the test exercises ID addressing
    # independently of the HDL frontends' gate and pin naming conventions.
    SESSION.reset()
    with DESIGN_LOCK:
        universe = naja.NLUniverse.create()
        db = naja.NLDB.create(universe)
        work = naja.NLLibrary.create(db, "work")
        top = naja.SNLDesign.create(work, "top")
        primitives = naja.NLLibrary.createPrimitives(db, "primitives")
        model = naja.SNLDesign.createPrimitive(primitives, "gate")
        direction = naja.SNLTerm.Direction
        output = naja.SNLScalarTerm.create(model, direction.Output)
        inputs = naja.SNLBusTerm.create(model, direction.Input, 1, 0)
        model.setTruthTable(request.param)
        inst = naja.SNLInstance.create(top, model)
        for name, pin in (("a", inputs.getBusTermBit(0)),
                          ("b", inputs.getBusTermBit(1)), ("y", output)):
            port = naja.SNLScalarTerm.create(top, pin.getDirection(), name)
            net = naja.SNLScalarNet.create(top, name)
            port.setNet(net)
            inst.getInstTerm(pin).setNet(net)
        universe.setTopDB(db)
        universe.setTopDesign(top)
    yield [top.getName(), snl.inst_segment(inst)], inst.getID()
    schematic.close()
    SESSION.reset()


def test_resolve_and_walk_unnamed_pins(gate):
    path, _ = gate
    output = api.resolve(path + ["#0"], kind="term")["matches"][0]
    assert (output["term_id"], output["label"], output["dir"]) == (0, "<pin #0>", "output")
    pin = api.resolve(path + ["#1"], kind="term", bit=1)["matches"][0]
    assert (pin["term_id"], pin["bit"], pin["label"], pin["width"]) == (1, 1, "<pin #1>[1]", 1)
    assert api.get_drivers(pin["path"], bit=pin["bit"])["top_drivers"]
    driver, = api.get_drivers(output["path"])["leaf_drivers"]
    assert driver["pin"] == "<pin #0>"
    assert driver["term_id"] == 0
    assert driver["label"] == f"<{path[-1]}>"
    assert api.resolve(driver["pin_path"], kind="term", bit=driver["pin_bit"])["matches"][0] == output
    assert api.trace_cone(driver["pin_path"], "fanin", kind="term")["frontier"]["port_count"] == 2
    found = api.find(path + ["*"], kind="port")["matches"]
    assert {r["label"] for r in found} == {"<pin #0>", "<pin #1>"}
    with pytest.raises(ResolveError):
        api.resolve(path + ["#999999"], kind="term")
    with pytest.raises(ScopeError, match="unnamed bus.*bit"):
        api.resolve(path + ["#1"], kind="term")
    with pytest.raises(ScopeError, match="unnamed bus.*bit"):
        api.get_drivers(path + ["#1"])
    with pytest.raises(ResolveError):
        api.resolve(path + ["#1"], kind="term", bit=2)
    with pytest.raises(ResolveError):
        api.resolve(path + ["<pin #0>"], kind="term")


def test_anonymous_nets(gate):
    top = snl.top_design()
    net = naja.SNLScalarNet.create(top)
    bus = naja.SNLBusNet.create(top, 3, 0)
    path = [top.getName(), f"#{net.getID()}"]
    resolved = resolve_path(SESSION, path, kind="net")[0]
    assert resolved.obj == net
    descriptor = api.resolve(path, kind="net")["matches"][0]
    assert descriptor["label"] == f"<net #{net.getID()}>"
    assert descriptor["net_id"] == net.getID()
    assert api.get_drivers(path)["bits_queried"] == 1
    bus_path = [top.getName(), f"#{bus.getID()}"]
    with pytest.raises(ScopeError, match="unnamed bus.*bit"):
        api.resolve(bus_path, kind="net")
    assert resolve_path(SESSION, bus_path, kind="net", bit=2)[0].obj == bus.getBit(2)
    assert any(r["path"] == path for r in api.find(["*"], kind="net")["matches"])
    with pytest.raises(ResolveError):
        api.resolve([top.getName(), "#999999"], kind="net")


def test_schematic_id_protocol(gate):
    pytest.importorskip("naja_schematic")
    from test_schematic import connect, receive
    path, inst_id = gate
    opened = api.open_schematic()
    with connect(opened["url"]) as ws:
        ws.send('{"request": "load_root"}')
        receive(ws, "root_response")
        api.annotate_schematic([
            {"kind": "term", "path": path + ["#0"], "message": "output"},
            {"kind": "term", "path": path + ["#1"], "bit": 1, "message": "input"},
        ])
        output, pin = receive(ws, "diagnosis_response")["items"]
        assert output["term_id"] == 0 and output["id_path"] == [inst_id]
        assert pin["term_id"] == 1 and pin["bit"] == 1
        assert "terminal" not in output and "terminal" not in pin
        api.show_schematic_net(path + ["#0"], trace=True)
        shown = receive(ws, "show_net")
        assert shown["term_id"] == 0 and shown["id_path"] == [inst_id]
        api.show_schematic_net(path + ["#1"], bit=1)
        shown = receive(ws, "show_net")
        assert shown["term_id"] == 1 and shown["bit"] == 1


def test_export_unnamed_pin_trace(gate, tmp_path):
    pytest.importorskip("naja_schematic")
    path, inst_id = gate
    file = tmp_path / "trace.svg"
    result = api.export_schematic(str(file), traces=[{"path": path + ["#0"]}],
                                  nets=[{"path": path + ["#1"], "bit": 1}])
    assert result["bytes"] > 0
    root = ET.parse(file).getroot()
    assert root.tag.endswith("svg")
    assert any(e.get("data-id-path") == str(inst_id) for e in root.iter())
    assert any(e.get("class") == "net" for e in root.iter())


@pytest.mark.parametrize("kind", ["term", "net"])
def test_id_segments_preserve_literal_names(gate, kind):
    top = snl.top_design()
    def make(name=None):
        args = [top]
        create = naja.SNLScalarNet.create
        if kind == "term":
            create = naja.SNLScalarTerm.create
            args.append(naja.SNLTerm.Direction.Input)
        if name is not None:
            args.append(name)
        return create(*args)
    anonymous = make()
    literal = make(f"#{anonymous.getID()}")
    segment = snl.object_segment(anonymous, kind)
    assert segment == f"##{anonymous.getID()}"
    assert resolve_path(SESSION, [segment], kind=kind)[0].obj == anonymous
    assert resolve_path(SESSION, [literal.getName()], kind=kind)[0].obj == literal
    assert resolve_path(SESSION, [f"#{literal.getID()}"], kind=kind)[0].obj == literal
    assert api.resolve([segment], kind=kind)["matches"][0]["label"] == snl.object_label(anonymous, kind)
