"""MCP lighting/material plans are pure. Only explicit rui_canvas calls write to tmp_path."""
import json
from pathlib import Path
import sys

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_core as core  # noqa: E402
import rui_lighting as lighting  # noqa: E402
import rui_mcp  # noqa: E402


@pytest.fixture
def rpc(tmp_path, monkeypatch):
    path = tmp_path / "light.json"
    path.write_bytes((AI / "templates" / "canvas.json").read_bytes())
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "live", lambda *a, **kw: None)
    session = rui_mcp.Session()

    def call(tool="rui_lighting", error=False, **args):
        if tool in ("rui_lighting", "rui_material"):
            args.setdefault("ids", ["card"])
        reply = session.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": tool, "arguments": {"path": str(path), **args}}})["result"]
        text = reply["content"][0]["text"]
        assert reply["isError"] is error and "Traceback" not in text, text
        if error:
            return text
        result = json.loads(text)
        assert result.get("ok", True), text
        return result

    call.write = lambda *ops: call("rui_canvas", ops=list(ops))
    call.path = path
    call.inspect = lambda: call("rui_inspect", ids=["card"], activity=False)["layers"][0]
    call.write({"op": "create", "id": "card", "parent": "main-gui", "type": "frame", "size": [240, 160],
                "fill": "#6655BB", "opacity": .8, "radius": 12},
               {"op": "create", "id": "icon", "parent": "card", "size": [80, 75], "rotation": 90})
    return call


@pytest.mark.parametrize("preset", [*lighting.SHADOWS, *lighting.MATERIALS])
def test_all_presets_are_repeatable_and_preflighted(rpc, preset):
    tool = "rui_lighting" if preset in lighting.SHADOWS else "rui_material"
    before = rpc.path.read_bytes()
    plan = rpc(tool, preset=preset)
    assert plan["validation"]["ok"] and not plan["validation"]["written"] and not plan["written"]
    assert plan["ops"] == plan["canvas"]["ops"]
    assert plan["revision"] == plan["canvas"]["revision"]
    assert rpc.path.read_bytes() == before
    result = rpc("rui_canvas", **plan["canvas"])
    assert result["written"]
    layer = rpc.inspect()
    assert layer["properties"]["BackgroundTransparency"] == pytest.approx(.2)
    if preset in lighting.MATERIALS:
        assert layer["gradient"]["type"] == "linear"
        assert layer["gradient"]["angle"] == 45
        assert "card-gradient" in layer["children"]
    elif preset != "inset":
        assert "card-shadow" in layer["children"]
    if preset == "glass":
        effects = layer["paintStack"]["effects"]
        assert [e["type"] for e in effects] == ["backdropBlur", "innerShadow", "innerShadow"]
        assert all(s["opacity"] < 1 for s in layer["gradient"]["stops"])
    repeat = rpc(tool, preset=preset)
    assert repeat["layers"] == plan["layers"]
    assert not rpc("rui_canvas", **repeat["canvas"])["written"]


def test_global_light_heights_rotation_and_native_rounding(rpc):
    p = rpc(ids=["card", "icon"], angle=180, distance=12, heights={"card": .5, "icon": 1.5})
    assert [l["offset"] for l in p["layers"]] == [[6, 0], [0, -18]]
    assert rpc(preset="glow", angle=90)["layers"][0]["offset"] == [0, 0]
    assert rpc(mode="stack", angle=225)["layers"][0]["offset"] == [7.071, 7.071]
    assert rpc(mode="native", angle=225)["layers"][0]["offset"] == [7, 7]
    assert rpc(heights={"card": 0})["layers"][0]["offset"] == [0, 0]


def test_preserve_native_and_other_sections(rpc):
    rpc.write({"op": "edit", "id": "card", "shadow": {"color": "#AA00DD"},
               "gradient": {"colors": ["#000000", "#AABBCC"]}},
              {"op": "paintStack", "id": "card", "mask": {"type": "ellipse"}, "opacity": .6,
               "blend": "multiply", "effects": [{"type": "contrast", "amount": 1.1}],
               "fills": [{"type": "solid", "color": "#123ABC", "visible": False}]})
    original = rpc.inspect()
    for tool, preset in (("rui_lighting", "studio"), ("rui_material", "glass")):
        plan = rpc(tool, preset=preset)
        assert plan["layers"][0]["output"] == "stack"
        assert plan["warnings"] and "card" in plan["validation"]["nativeApproximations"]
        rpc("rui_canvas", **plan["canvas"])
    changed = rpc.inspect()
    assert changed["gradient"] == original["gradient"]
    assert changed["children"] == original["children"]
    for key in ("mask", "opacity", "blend"):
        assert changed["paintStack"][key] == original["paintStack"][key]
    for key in ("effects", "fills"):
        assert changed["paintStack"][key][0] == original["paintStack"][key][0]
    assert "UIShadow" in rpc(mode="native", error=True)
    plan = rpc(mode="native", replaceNative=True, preset="studio")
    assert len(plan["ops"]) == 1 and plan["warnings"]
    rpc("rui_canvas", **plan["canvas"])
    assert rpc.inspect()["paintStack"] == changed["paintStack"]


def test_page_revisions_and_stale_plan(rpc):
    rpc.write({"op": "page", "action": "duplicate", "id": "copy", "name": "Kopie"})
    plan = rpc("rui_material", pageId="copy", preset="metal")
    assert plan["canvas"]["pageId"] == "copy"
    rpc("rui_canvas", **plan["canvas"])
    assert "gradient" not in rpc.inspect()
    assert "gradient" in rpc("rui_inspect", pageId="copy", ids=["card"])["layers"][0]
    assert "Version" in rpc(revision=plan["revision"], error=True)
    assert "Version" in rpc("rui_canvas", **plan["canvas"], error=True)


def test_no_truncation_and_inherited_lock(rpc):
    rpc.write({"op": "paintStack", "id": "card", "effects": [{"type": "contrast"}]*12})
    assert "Limit" in rpc(preset="studio", error=True)
    assert len(rpc.inspect()["paintStack"]["effects"]) == 12
    rpc.write({"op": "edit", "id": "card", "locked": True})
    assert "gesperrt" in rpc(ids=["icon"], error=True)


@pytest.mark.parametrize("bad", [
    {"preset": "unknown"}, {"ids": []}, {"ids": ["card", "card"]}, {"ids": ["missing"]},
    {"ids": ["main-gui"]}, {"mode": "native", "preset": "inset"}, {"mode": "stack", "replaceNative": True},
    {"intensity": True}, {"distance": -1}, {"heights": {"unknown": 1}}, {"heights": {"card": 10}},
    {"color": "url(bad)"}, {"unknown": 1}, {"tool": "rui_material", "roughness": 1.2},
    {"tool": "rui_material", "distance": 11}
])
def test_invalid_inputs_leave_no_changes(rpc, bad):
    before = rpc.path.read_bytes()
    rpc(error=True, **bad)
    assert rpc.path.read_bytes() == before
