"""Vector edits through the MCP canvas, with isolated assets and no browser dependency."""
import json
from pathlib import Path
import sys

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_canvas as canvas  # noqa: E402
import rui_core as core  # noqa: E402
import rui_mcp  # noqa: E402


def create(key="picture", kind="image", **values):
    return {"op":"create", "type":kind, "parent":"main-gui", "id":key, "size":[16,16], **values}


def vector(key="picture", color="#9D87FF"):
    return {"op":"vector", "id":key, "scene":{"width":16, "height":16, "layers":[
        {"type":"path", "d":"M2 8 L6 12 L14 4", "fill":None, "stroke":{"width":3, "color":color}}]}}


@pytest.fixture
def edit(tmp_path, monkeypatch):
    path = tmp_path / "drawing.json"
    path.write_bytes((AI / "templates/canvas.json").read_bytes())
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "live", lambda *args, **kwargs: None)
    original = core.resolve

    def resolve(name, must_exist=True):
        return original(str(tmp_path / name) if name == "assets/vectors" else name, must_exist)

    monkeypatch.setattr(core, "resolve", resolve)
    monkeypatch.setattr(core, "rel", lambda p: Path(p).relative_to(tmp_path).as_posix())
    renders = []

    def render(script, scene):
        assert script == "vector.js"
        renders.append(scene)
        return b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="

    monkeypatch.setattr(canvas, "node_task", render)
    session = rui_mcp.Session()

    def call(*ops, **params):
        return session.call("rui_canvas", {"path":str(path), "ops":list(ops), **params})[0]

    call.path, call.renders = path, renders
    call.doc = lambda: json.loads(path.read_bytes())
    call.layers = lambda: {n["id"]:n for n in session.call(
        "rui_inspect", {"path":str(path), "properties":True})[0]["layers"]}
    return call


@pytest.mark.parametrize("kind", ["image", "imageButton"])
def test_vector_scene_asset_and_inspection_roundtrip(edit, tmp_path, kind):
    key = "a" * 64
    op = vector(key)
    result = edit(create(key, kind), op)
    assert result["written"] and edit.renders == [op["scene"]]
    item = edit.layers()[key]
    assert item["vector"] == edit.doc()["extensions"]["swissui.canvas"]["vectors"][key] == op["scene"]
    asset, = edit.doc()["assets"]
    assert item["properties"]["Image"] == {"$type":"Content", "asset":asset["id"]}
    assert asset == result["vector"]["asset"] and len(asset["id"]) <= 64
    image = tmp_path / asset["source"]["file"]
    assert image.read_bytes().startswith(b"\x89PNG")
    assert image.with_suffix(".json") == tmp_path / result["vector"]["source"]
    assert json.loads(image.with_suffix(".json").read_bytes()) == op["scene"]
    assert not edit(op)["written"] and len(edit.renders) == 1


def test_invalid_batches_and_previews_never_render_or_write(edit, tmp_path):
    original = edit.path.read_bytes()
    assert edit(create(), vector(), dryRun=True)["ok"]
    bad = edit(create(), vector(), {"op":"edit", "id":"picture", "properties":{"UnknownProperty":1}})
    assert not bad["ok"] and not bad["written"]
    for ops in [
        [create(), vector(), vector()],
        [create(kind="frame"), vector()],
        [create(locked=True), vector()],
        [create(), dict(vector(), scene={"width":0, "height":10, "layers":[]})],
        [create(), dict(vector(), scene={"width":4, "height":4, "layers":[{"type":"unknown"}]})],
        [create(), dict(vector(), scene={"width":4, "height":4, "layers":[{"type":"path"}]})],
        [create(), vector(), {"op":"edit", "id":"missing", "name":"Hello"}],
    ]:
        with pytest.raises(core.RuiError):
            edit(*ops)
    assert not edit.renders and edit.path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [edit.path]


def test_duplicate_subtree_repaint_and_remove_preserve_shared_assets(edit, tmp_path):
    first = edit(create("container", "frame"), create(parent="container"), vector(),
                 {"op":"duplicate", "id":"container", "newId":"copy"})
    original = first["vector"]["asset"]
    original_file = tmp_path / original["source"]["file"]
    data = original_file.read_bytes()
    assert edit.layers()["copy-picture"]["vector"] == vector()["scene"]
    second = edit(vector("copy-picture", "#112233"))
    assert second["vector"]["asset"]["id"] != original["id"]
    assert original_file.read_bytes() == data
    assert edit.layers()["picture"]["properties"]["Image"]["asset"] == original["id"]
    assert edit.layers()["picture"]["vector"] == vector()["scene"]
    assert edit.layers()["copy-picture"]["vector"] == vector(color="#112233")["scene"]
    assert len(edit.doc()["assets"]) == 2
    edit({"op":"remove", "id":"copy"})
    assert edit.doc()["assets"] == [original]
    assert list(edit.doc()["extensions"]["swissui.canvas"]["vectors"]) == ["picture"]
    edit({"op":"edit", "id":"picture", "properties":{"Image":None}})
    assert "vector" not in edit.layers()["picture"] and not edit.doc().get("assets")
    assert original_file.exists()  # Zurücksetzen auf frühere Versionen bleibt möglich.


def test_vector_id_collision_and_shared_lock(edit):
    scene = vector()["scene"]
    name = "vector-" + canvas.digest(b"picture\0" + canvas.vector_bytes(scene))[:32]
    existing = {"id":name, "kind":"image", "source":{"uri":"rbxassetid://1"}}
    result = edit({"op":"asset", "value":existing}, create(), vector(),
                  {"op":"duplicate","id":"picture","newId":"copy"})
    attached = result["vector"]["asset"]
    assert attached["id"] != name and edit.doc()["assets"][0] == existing
    edit({"op":"remove","id":"picture"}, {"op":"edit","id":"copy","locked":True})
    assert attached in edit.doc()["assets"]
    with pytest.raises(core.RuiError, match="gesperrt"):
        edit(vector("copy", "#112233"))
    with pytest.raises(core.RuiError, match="über vector"):
        edit({"op":"asset", "value":dict(existing,id=attached["id"])})
    assert len(edit.renders) == 1


def test_conflict_after_render_does_not_publish_assets(edit, tmp_path, monkeypatch):
    render = canvas.node_task
    external = edit.path.read_bytes() + b"\n"

    def competing_write(*args):
        edit.path.write_bytes(external)
        return render(*args)

    monkeypatch.setattr(canvas, "node_task", competing_write)
    with pytest.raises(core.RuiError, match="zwischenzeitlich"):
        edit(create(), vector())
    assert edit.path.read_bytes() == external and not (tmp_path / "assets").exists()


def test_removed_in_same_batch_does_not_render(edit, tmp_path):
    edit(create(), vector(), {"op":"remove", "id":"picture"})
    assert not edit.renders and not (tmp_path / "assets").exists()
    assert not edit.doc().get("assets") and not edit.doc().get("extensions")
