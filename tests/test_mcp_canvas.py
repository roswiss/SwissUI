"""End-to-end tests for native canvas edits over the MCP JSON-RPC boundary."""
import hashlib
import json
import re
from pathlib import Path
import sys

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_core as core  # noqa: E402
import rui_mcp  # noqa: E402


@pytest.fixture
def rpc(tmp_path, monkeypatch):
    path = tmp_path / "sample.json"
    path.write_bytes((AI / "templates" / "canvas.json").read_bytes())
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    live = []
    monkeypatch.setattr(core, "live", lambda thread, path, **kw: live.append((thread, path)))
    session = rui_mcp.Session()

    def call(tool="rui_canvas", *, error=False, **args):
        response = session.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": tool, "arguments": {"path": str(path), **args}}})
        result = response["result"]
        content, = result["content"]
        text = content["text"]
        assert result["isError"] is error, text
        assert "Traceback" not in text, text
        return text if error else json.loads(text)

    call.path, call.live = path, live
    return call


def rect(key, x=0, y=0, parent="main-gui"):
    return {"op": "create", "type": "rectangle", "id": key, "parent": parent,
            "position": [x, y], "size": [20, 14], "fill": "#00aa22"}


def layers(rpc, **args):
    return {n["id"]: n for n in rpc("rui_inspect", properties=True, **args)["layers"]}


def test_documented_canvas_example_passes_device_validation(rpc):
    text, images = rui_mcp.Session().call("rui_canvas_help", {})
    assert not images
    sample = json.loads(re.search(r"```json\s*(.*?)\s*```", text, re.S)[1])
    sample["path"] = str(rpc.path)
    preview = rpc(**sample)
    assert preview["ok"] and not preview["warnings"] and not preview["written"], preview
    result = rpc(**{**sample, "revision": preview["revision"], "dryRun": False})
    assert result["written"] and "open" in layers(rpc)


def test_viewport_menu_shadow_and_style_roundtrip(rpc):
    result = rpc(ops=[{"op": "viewport", "size": [1120, 740]},
                      {"op": "menu", "id": "main-gui", "enabled": True},
                      {**rect("badge"), "shadow": {"x": 3, "y": 5, "blur": 8, "opacity": 0.2}}])
    assert result["ok"], result
    doc = json.loads(rpc.path.read_bytes())
    assert doc["meta"]["designViewport"]["value"] == [1120, 740]
    var = doc["root"]["properties"]["Enabled"]["$state"]
    assert doc["services"]["GuiService"]["TouchControlsEnabled"]["$state"] == var
    assert layers(rpc)["badge-shadow"]["properties"]["Offset"]["value"] == [0, 3, 0, 5]
    rpc(ops=[{"op":"menu","id":"main-gui","enabled": True}], error=True)
    rpc(ops=[{"op":"viewport","size":[0,100]}], error=True)
    assert json.loads(rpc.path.read_bytes()) == doc
    off = rpc(ops=[{"op": "menu", "id": "main-gui", "enabled": False},
                   {"op":"edit","id":"badge","shadow":None}])
    assert off["written"] and "badge-shadow" not in layers(rpc)
    restored = json.loads(rpc.path.read_bytes())
    assert "services" not in restored and "Enabled" not in restored["root"]["properties"]


def test_group_align_distribute_and_ungroup_preserve_order_and_offsets(rpc):
    ids = ["c", "b", "a"]
    result = rpc(ops=[rect("a", 10, 20), rect("b", 31, 40), rect("c", 90, 70),
                      {"op": "align", "edge": "top", "ids": ids},
                      {"op": "distribute", "axis": "x", "ids": ids},
                      {"op": "group", "id": "pack", "ids": ids}])
    assert result["written"], result
    nodes = layers(rpc)
    group = nodes["pack"]
    assert group["children"] == ["a", "b", "c"]
    assert group["properties"]["Position"]["value"] == [0, 10, 0, 20]
    assert group["properties"]["Size"]["value"] == [0, 100, 0, 14]
    for key, x in zip("abc", [0, 40, 80]):
        assert nodes[key]["properties"]["Position"]["value"] == [0, x, 0, 0]
    assert rpc(ops=[{"op": "move", "id": "pack", "dx": 5, "dy": 6},
                    {"op": "ungroup", "id": "pack"}])["written"]
    nodes = layers(rpc)
    assert "pack" not in nodes
    assert nodes["main-gui"]["children"] == ["a", "b", "c"]
    for key, x in zip("abc", [15, 55, 95]):
        assert nodes[key]["properties"]["Position"]["value"] == [0, x, 0, 26]


def test_layout_replacement_and_managed_positions(rpc):
    change = {"op": "layout", "id": "panel", "gap": 6}
    result = rpc(ops=[rect("panel"), rect("a", parent="panel"), rect("b", parent="panel"),
                      dict(change, mode="row", padding=[1, 2, 3, 4])])
    assert result["written"], result
    props = {n["type"]: n["properties"] for n in layers(rpc).values()}
    assert props["UIListLayout"]["FillDirection"]["value"] == "Horizontal"
    assert props["UIListLayout"]["Padding"]["value"] == [0, 6]
    for k, v in zip(("Top", "Right", "Bottom", "Left"), range(1, 5)):
        assert props["UIPadding"]["Padding" + k]["value"] == [0, v]
    assert "Auto-Layout" in rpc(error=True, ops=[{"op": "align", "ids": ["a", "b"], "edge": "left"}])
    assert rpc(ops=[dict(change, mode="grid", cell=[20, 30], columns=2)])["written"]
    props = {n["type"]: n["properties"] for n in layers(rpc).values()}
    assert "UIListLayout" not in props
    assert props["UIGridLayout"]["CellSize"]["value"] == [0, 20, 0, 30]
    assert props["UIGridLayout"]["CellPadding"]["value"] == [0, 6, 0, 6]
    assert props["UIGridLayout"]["FillDirectionMaxCells"] == 2
    assert rpc(ops=[dict(change, mode="none", padding=0)])["written"]
    assert layers(rpc)["panel"]["children"] == ["a", "b"]


def test_preview_revision_conflict_and_history_roundtrip(rpc):
    original = rpc.path.read_bytes()
    rev = hashlib.sha256(original).hexdigest()
    preview = rpc(ops=[rect("a")], dryRun=True, revision=rev)
    assert preview["ok"] and not preview["written"] and preview["revision"] == rev
    assert rpc.path.read_bytes() == original and not rpc.live
    assert rpc("rui_history", action="list")["versions"] == []
    committed = rpc(ops=[rect("a")], revision=rev, thread="test")
    edited = rpc.path.read_bytes()
    assert committed["written"] and committed["previous"] == rev
    current = committed["revision"]
    assert current == hashlib.sha256(edited).hexdigest() != rev
    rpc(error=True, ops=[rect("b")], revision=rev)
    rpc("rui_history", action="restore", revision=rev, version=rev, error=True)
    assert rpc.path.read_bytes() == edited and rpc.live == [("test", committed["path"])]
    assert [v["version"] for v in rpc("rui_history", action="list")["versions"]] == [rev]
    restored = rpc("rui_history", action="restore", revision=current, version=rev)
    assert restored["revision"] == rev and rpc.path.read_bytes() == original
    assert len(rpc.live) == 2
    assert {v["version"] for v in rpc("rui_history", action="save")["versions"]} == {rev, current}


@pytest.mark.parametrize("invalid", [
    {"op": "move", "id": "missing", "dx": 10},
    {"op": "edit", "id": "a", "opacity": 1.5},
    {**rect("typo"), "opactiy": .1},
    {"op": "group", "id": "pack", "ids": ["a", "a"]},
    {"op": "reparent", "id": "a", "parent": "a"},
    {"op": "layout", "id": "a", "mode": "grid"},
    {"op": "unknown"}, None,
])
def test_invalid_second_operation_rolls_back_entire_batch(rpc, invalid):
    original = rpc.path.read_bytes()
    assert "Operation 2" in rpc(ops=[rect("a"), invalid], error=True)
    assert rpc.path.read_bytes() == original and not rpc.live
    assert rpc("rui_history", action="list")["versions"] == []


def test_failed_schema_validation_does_not_commit(rpc):
    raw = rpc.path.read_bytes()
    result = rpc(ops=[rect("a"), {"op": "edit", "id": "a", "properties": {"InventedProp": 1}}])
    assert not result["ok"] and not result["written"] and result["errors"]
    assert rpc.path.read_bytes() == raw and not rpc.live


def test_library_revision_validation_and_instance_resolution(rpc, tmp_path):
    file = tmp_path / "kit.design.json"
    component = {"inputs": {"label": {"type": "string", "default": "OK"}},
                 "root": {"id": "btn", "name": "Button", "className": "TextButton",
                          "properties": {"Text": {"$input": "label"}}}}
    ops = [{"op": "component", "name": "PrimaryButton", "value": component}]
    result = rpc("rui_library", path=str(file), ops=ops, name="Kit")
    assert result["written"], result
    library = rpc("rui_library", path=str(file))
    assert library["library"]["components"]["PrimaryButton"] == component
    rev = library["revision"]
    rpc("rui_library", path=str(file), ops=ops, error=True)
    component["root"]["properties"]["Text"]["$input"] = "undefined"
    invalid = rpc("rui_library", path=str(file), ops=ops, revision=rev)
    assert not invalid["written"] and invalid["errors"]
    assert rpc("rui_library", path=str(file)) == library
    instance = {"op": "component", "id": "primary", "type": "button", "parent": "main-gui",
                "component": {"name": "PrimaryButton", "props": {"label": "Go"}}}
    result = rpc(ops=[{"op": "import", "file": file.name}, instance])
    assert result["written"], result
    assert layers(rpc, resolved=True)["primary"]["properties"]["Text"] == "Go"


def test_figma_import_relative_bounds_text_and_unsupported_graphics(rpc):
    node = {"id": "9:1", "type": "FRAME", "name": "Menu",
            "absoluteBoundingBox": {"x": 100, "y": 50, "width": 200, "height": 150},
            "children": [{"id": "9:2", "type": "TEXT", "characters": "Hallo",
                          "style": {"fontSize": 16, "fontWeight": 700, "textAlignHorizontal": "LEFT"},
                          "absoluteBoundingBox": {"x": 112, "y": 66, "width": 80, "height": 24}},
                         {"id": "9:3", "type": "VECTOR",
                          "absoluteBoundingBox": {"x": 122, "y": 74, "width": 10, "height": 10}}]}
    args = {"parent": "main-gui", "node": node, "position": [4, 8]}
    preview = rpc("rui_figma_import", dryRun=True, **args)
    assert not preview["written"] and not rpc.live
    result = rpc("rui_figma_import", **args)
    assert result["written"] and len(rpc.live) == 1, result
    assert "9:3" in {key for key, reason in result["review"]}
    ids = result["mapping"]
    assert ids == preview["mapping"]
    nodes = layers(rpc)
    assert nodes[ids["9:1"]]["properties"]["Position"]["value"] == [0, 4, 0, 8]
    label = nodes[ids["9:2"]]
    assert label["parent"] == ids["9:1"] and label["type"] == "TextLabel"
    assert label["properties"]["Position"]["value"] == [0, 12, 0, 16]
    assert label["properties"]["Text"] == "Hallo"
    assert label["properties"]["FontFace"]["weight"] == "Bold"


def test_figma_import_rejects_inconsistent_input(rpc):
    original = rpc.path.read_bytes()
    node = {"id": "1:0", "type": "FRAME"}
    assert "absoluteBoundingBox" in rpc("rui_figma_import", parent="main-gui", node=node, error=True)
    node["absoluteBoundingBox"] = {"x": 0, "y": 0, "width": 100, "height": 100}
    node["children"] = [node.copy()]
    assert "Doppelte Figma-ID" in rpc("rui_figma_import", parent="main-gui", node=node, error=True)
    assert rpc.path.read_bytes() == original and not rpc.live
