"""Static export decoration. All test files are isolated in temporary directories."""
import copy
import json
from pathlib import Path
import sys

from PIL import Image
import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import canvas_bake  # noqa: E402
import rui_canvas as canvas  # noqa: E402
import rui_core as core  # noqa: E402


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    # All source and asset resolution happens in the temporary repository.
    monkeypatch.setattr(core, "ROOT", str(tmp_path))
    return tmp_path / "images"


def document():
    return json.loads((AI / "templates" / "canvas.json").read_bytes())


def shape(doc, key, kind="frame", **fields):
    canvas.apply(doc, {"op": "create", "type": kind, "id": key, "parent": "main-gui",
                       "size": [64, 40], "position": [24, 31], "fill": "#001234", **fields})
    return canvas.locate(doc, key)[0]


def gradient(kind="radial"):
    return {"type": kind, "scale": [.85, 1], "center": [.5, .5], "angle": 10,
            "stops": [{"at": 0, "color": "#FFFF00"}, {"at": 1, "color": "#A00334", "opacity": 0}]}


def test_transparent_gradients_preserve_geometry_children_and_deduplicate(workspace):
    doc = document()
    original = shape(doc, "panel", gradient=gradient(), rotation=15, anchor=[.5, .5], radius=10,
                     stroke={"width": 2, "color": "#AABBCC"}, shadow={"x": 2, "y": 5})
    shape(doc, "duplicate", gradient=gradient(), position=[88, 110])
    shape(doc, "title", "text", text="Editable", parent="panel")
    shape(doc, "button", "button", text="Start", parent="panel")
    shape(doc, "linear", gradient={"type": "linear", "colors": ["#FFFFFF", "#000000"]})
    shape(doc, "image", "imageButton", gradient=gradient("angular"), events={"Activated": []})
    shape(doc, "diamond", gradient=gradient("diamond"))
    before = copy.deepcopy(doc)
    result, report = canvas_bake.bake(doc, workspace, scale=2)
    assert doc == before
    assert not report["warnings"], report
    assert len(report["baked"]) == 4 and len(report["files"]) == 3
    assert all(r["width"] == 128 and r["height"] == 80 for r in report["baked"])
    assert report["baked"][0]["file"] == report["baked"][1]["file"]
    with Image.open(workspace.parent / report["files"][0]) as texture:
        assert texture.getpixel((0, 0))[3] == 0
        assert texture.getpixel((64, 40))[3] > 230
    target = canvas.locate(result, "panel")[0]
    assert target["className"] == "ImageLabel"
    for prop in ("Position", "Size", "AnchorPoint", "Rotation"):
        assert target["properties"][prop] == original["properties"][prop]
    assert target["children"] == [c for c in original["children"] if c["className"] != "UIGradient"]
    assert canvas.locate(result, "linear")[0] == canvas.locate(doc, "linear")[0]
    button = canvas.locate(result, "image")[0]
    assert button["className"] == "ImageButton" and button["events"] == {"Activated": []}
    assert canvas.canvas_meta(result, "paints").keys() == {"linear"}
    again, second = canvas_bake.bake(result, workspace)
    assert not second["baked"] and again == result


def test_masks_stacked_fills_unsupported_effects_and_local_images(workspace):
    doc = document()
    shape(doc, "mask", size=[.05, 0, 0, 40])
    canvas.apply(doc, {"op": "paintStack", "id": "mask", "mask": {"type": "ellipse"},
                       "fills": [{"type": "solid", "color": "#F92060"}],
                       "effects": [{"type": "innerShadow"}, {"type": "backdropBlur"}, {"type": "shadow"}]})
    result, report = canvas_bake.bake(doc, workspace)
    assert report["baked"][0]["width"] == 96
    assert any("backdropBlur" in m for m in report["warnings"])
    assert any("Relative" in m for m in report["warnings"])
    assert [e["type"] for e in canvas.canvas_meta(result, "stacks")["mask"]["effects"]] == ["backdropBlur", "shadow"]
    with Image.open(workspace.parent / report["files"][0]) as texture:
        assert texture.getpixel((0, 0))[3] == 0 and texture.getpixel((48, 20))[3] == 255
    shape(result, "tile", fill=None)
    canvas.apply(result, {"op": "paintStack", "id": "tile", "fills": [
        {"type": "image", "asset": result["assets"][0]["id"]}]})
    final, detail = canvas_bake.bake(result, workspace)
    assert [v["id"] for v in detail["baked"]] == ["tile"], detail
    assert canvas.locate(final, "tile")[0]["className"] == "ImageLabel"


def test_unbakeable_layers_do_not_start_the_renderer_or_change_source(monkeypatch, workspace):
    monkeypatch.setattr(canvas, "node_task", lambda *a: pytest.fail("Unexpected renderer"))
    doc = document()
    shape(doc, "text", "button", text="Play", gradient=gradient())
    shape(doc, "big", size=[4097, 64], gradient=gradient())
    dynamic = shape(doc, "dynamic", gradient=gradient())
    dynamic["properties"]["BackgroundTransparency"] = {"$state": "opacity"}
    shape(doc, "external")
    doc["assets"] = [{"id": "art", "kind": "image", "source": {"uri": "rbxassetid://1234"}}]
    canvas.apply(doc, {"op": "paintStack", "id": "external", "fills": [{"type": "image", "asset": "art"}]})
    shape(doc, "group")
    shape(doc, "child", parent="group")
    canvas.apply(doc, {"op": "paintStack", "id": "group", "mask": {"type": "ellipse"}})
    result, report = canvas_bake.bake(doc, workspace)
    assert result == doc and result is not doc
    assert len(report["skipped"]) == 5 and not report["files"]
    assert not workspace.exists()


@pytest.mark.parametrize("scale", [0, 5, True, 1.5, "2"])
def test_bounds(scale, workspace):
    with pytest.raises(core.RuiError):
        canvas_bake.bake(document(), workspace, scale=scale)


def test_folder_and_failed_renderer(monkeypatch, workspace):
    doc = document()
    shape(doc, "panel", gradient=gradient())
    with pytest.raises(core.RuiError, match="Repository"):
        canvas_bake.bake(doc, workspace.parent.parent / "outside")

    def fail(*_args):
        raise core.RuiError("kein Chrome")
    monkeypatch.setattr(canvas, "node_task", fail)
    result, report = canvas_bake.bake(doc, workspace)
    assert result == doc and "kein Chrome" in report["warnings"][0]
    assert not workspace.exists()
