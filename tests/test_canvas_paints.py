"""Round-trip MCP commands and inspect native gradient keypoints without images."""
import json
import sys
from pathlib import Path

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_core as core  # noqa: E402
import rui_mcp  # noqa: E402


@pytest.fixture
def canvas(tmp_path, monkeypatch):
    path = tmp_path / "paints.json"
    path.write_bytes((AI / "templates" / "canvas.json").read_bytes())
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "live", lambda *args, **kwargs: None)
    session = rui_mcp.Session()

    def call(*ops, tool="rui_canvas", error=None, **params):
        args = {"path": str(path), **params}
        if ops:
            args["ops"] = list(ops)
        response = session.handle({"jsonrpc":"2.0", "id":1, "method":"tools/call",
                                   "params":{"name":tool, "arguments":args}})["result"]
        content, = response["content"]
        text = content["text"]
        assert response["isError"] is (error is not None), text
        if error is not None:
            assert error in text
            return
        result = json.loads(text)
        assert result.get("ok", True), text
        return result

    call.doc = lambda: json.loads(path.read_bytes())
    call.layers = lambda: {n["id"]: n for n in call(tool="rui_inspect", properties=True)["layers"]}
    return call


def rect(key="a", parent="main-gui", **kwargs):
    return {"op":"create", "type":"rectangle", "id":key, "parent":parent, "size":[200,100], **kwargs}


STOPS = [{"at":.8, "color":"#aa0000"}, {"at":.3, "color":"#00aa00", "opacity":.25}]


@pytest.mark.parametrize("kind, native", [("linear","Linear"), ("radial","Elliptical"),
                                         ("angular","Conical"), ("diamond","Elliptical")])
def test_native_and_canvas_roundtrip(canvas, kind, native):
    result = canvas(rect(gradient={"type":kind, "angle":45, "center":[.75,.5], "scale":[.5,.6], "stops":STOPS}, opacity=.8))
    layers = canvas.layers()
    paint = layers["a"]["gradient"]
    assert paint == canvas.doc()["extensions"]["swissui.canvas"]["paints"]["a"]
    assert paint["type"] == kind and [s["at"] for s in paint["stops"]] == [.3,.8]
    assert bool(paint.get("nativeApproximation")) == (kind != "linear")
    assert bool(result.get("nativeApproximations")) == (kind != "linear")
    assert layers["a"]["properties"]["BackgroundTransparency"] == pytest.approx(.2)
    native_props = layers["a-gradient"]["properties"]
    assert native_props.get("Type", {"value":"Linear"})["value"] == native
    assert native_props["Rotation"] == 45 and native_props["Offset"]["value"] == [.25,0]
    colors = native_props["Color"]["keypoints"]
    assert [s["time"] for s in colors] == [0,.3,.8,1]
    assert [s["color"] for s in colors] == ["#00AA00"]*2 + ["#AA0000"]*2
    assert [s["value"] for s in native_props["Transparency"]["keypoints"]] == [.75,.75,0,0]


@pytest.mark.parametrize("at", [0,.5,1])
def test_twenty_coincident_stops_preserve_editor_order_and_native_limits(canvas, at):
    stops = [{"at":at, "color":f"#{i:06X}", "opacity":i/19} for i in range(20)]
    canvas(rect(gradient={"stops":stops}))
    layers = canvas.layers()
    assert layers["a"]["gradient"]["stops"] == stops
    props = layers["a-gradient"]["properties"]
    times = [s["time"] for s in props["Color"]["keypoints"]]
    assert 2 <= len(times) <= 20 and times[0] == 0 and times[-1] == 1
    assert times == sorted(set(times)) == [s["time"] for s in props["Transparency"]["keypoints"]]


def test_duplicates_keep_paints_independent_fill_and_removal_clear_them(canvas):
    canvas(rect("group"), rect("a", "group", gradient={"colors":["#aabbcc","#102030"]}),
           {"op":"duplicate","id":"group","newId":"clone"})
    layers = canvas.layers()
    assert layers["a"]["gradient"] == layers["clone-a"]["gradient"]
    assert layers["a"]["gradient"]["angle"] == 90
    canvas({"op":"edit","id":"clone-a","fill":"#000000"})
    layers = canvas.layers()
    assert "gradient" not in layers["clone-a"] and not layers["clone-a"]["children"]
    assert set(canvas.doc()["extensions"]["swissui.canvas"]["paints"]) == {"a"}
    canvas({"op":"remove","id":"group"})
    assert "swissui.canvas" not in canvas.doc().get("extensions", {})
    canvas({"op":"edit","id":"clone-a","gradient":{"stops":STOPS}})
    canvas({"op":"remove","id":"clone-a-gradient"})
    assert "gradient" not in canvas.layers()["clone-a"]


def test_locks_cover_descendants_group_operations_destinations_and_batch_rollback(canvas):
    canvas(rect("box"), rect(parent="box"), rect("b"), {"op":"edit","id":"box","locked":True})
    layers = canvas.layers()
    assert layers["a"]["lockedBy"] == "box" and layers["box"]["locked"]
    original = canvas.doc()
    for op in [{"op":"edit","id":"a","locked":False}, {"op":"move","id":"box","dx":42},
               {"op":"remove","id":"a"}, rect("new","box"), {"op":"reparent","id":"b","parent":"box"},
               {"op":"group","id":"pack","ids":["box","b"]}, {"op":"align","ids":["box","b"],"edge":"top"}]:
        canvas({"op":"edit","id":"b","fill":"#ff0000"}, op, error="gesperrt")
        assert canvas.doc() == original
    canvas({"op":"edit","id":"box","locked":False},{"op":"edit","id":"a","locked":True})
    canvas({"op":"remove","id":"box"}, error="gesperrt")
    canvas({"op":"edit","id":"a","locked":False}, {"op":"remove","id":"box"})
    assert not canvas.layers()["b"]["locked"]


def test_locked_copies_and_invalid_input(canvas):
    canvas(rect(locked=True), {"op":"duplicate","id":"a","newId":"copy"})
    assert canvas.layers()["copy"]["locked"]
    canvas({"op":"edit","id":"copy","locked":False})
    assert canvas.layers()["a"]["locked"]
    for patch in [{"locked":1}, {"gradient":{"stops":STOPS[:1]}}, {"gradient":{"stops":STOPS*11}},
                  {"gradient":{"stops":STOPS,"scale":[0,1]}}, {"gradient":{"stops":STOPS,"type":"invalid"}},
                  {"gradient":{"stops":[STOPS[0],dict(STOPS[1],opacity=2)]}}]:
        canvas({"op":"edit","id":"copy",**patch},error="Operation 1")


def test_figma_import_keeps_positions_opacity_and_locks(canvas):
    paint = {"type":"GRADIENT_RADIAL", "gradientHandlePositions":[{"x":.2,"y":.5},{"x":.5,"y":.5},{"x":.2,"y":.9}],
             "gradientStops":[{"position":t,"color":{"r":1,"g":0,"b":0,"a":.4}} for t in [.2,.2,.7]]}
    node = {"type":"FRAME","id":"one", "locked":True, "absoluteBoundingBox":{"x":0,"y":0,"width":200,"height":100},
            "fills":[paint],"children":[{"id":"two","type":"RECTANGLE","absoluteBoundingBox":{"x":0,"y":0,"width":10,"height":10}}]}
    mapping = canvas(tool="rui_figma_import",parent="main-gui",node=node)["mapping"]
    layers = canvas.layers()
    assert layers[mapping["two"]]["lockedBy"] == mapping["one"]
    gradient = layers[mapping["one"]]["gradient"]
    assert gradient["type"] == "radial" and gradient["center"] == [.2,.5]
    assert gradient["scale"] == pytest.approx([.6,.8])
    assert [(s["at"],s["opacity"]) for s in gradient["stops"]] == [(.2,.4),(.2,.4),(.7,.4)]
