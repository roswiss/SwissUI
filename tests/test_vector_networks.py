"""Vektorbearbeitung über denselben Handler wie MCP, ohne PNG-Export."""
import copy
import json
from pathlib import Path
import sys

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_canvas as canvas  # noqa: E402
import rui_core as core  # noqa: E402


def drawing():
    doc = json.loads((AI / "templates" / "canvas.json").read_text(encoding="utf8"))
    canvas.apply(doc, {"op": "create", "type": "image", "parent": "main-gui", "id": "icon"})
    scene = {"width": 96, "height": 96, "layers": [
        {"type": "path", "d": "M 3 32 L 50 80 L 80 40", "fill": None,
         "stroke": {"color": "#9977FF", "width": 4}},
        {"type": "ellipse", "box": [0, 0, 85, 85]},
    ]}
    canvas.apply(doc, {"op": "vector", "id": "icon", "scene": scene})
    return doc


def test_existing_scene_geometry_and_dynamic_mask():
    doc = drawing()
    op = {"op": "vector", "id": "icon", "edits": [
        {"action": "curve", "index": 0, "c1": {"x": 2, "y": 93}, "c2": {"x": 33, "y": 8}},
        {"action": "split", "index": 0, "t": 0.25},
        {"action": "branch", "index": 1, "x": 85, "y": 30},
        {"action": "move", "index": 1, "x": 30, "y": 10},
        {"action": "clip", "layer": 0, "source": 1},
    ]}
    canvas.apply(doc, op)
    layer = canvas.canvas_meta(doc, "vectors")["icon"]["layers"][0]
    assert layer["d"].count("C") == 2
    assert layer["d"].endswith("M 30 10 L 85 30")
    assert layer["network"]["joins"] == [[[0, 1], [1, 0]]]
    assert layer["clipSource"] == 1
    assert layer["stroke"]["width"] == 4


@pytest.mark.parametrize("edits", [
    [], [{"action": "move", "index": 3000, "x": 1, "y": 1}],
    [{"action": "split"}, {"action": "clip", "source": 0}],
    [{"action": "invalid"}], [{"action": "split"}] * 129,
])
def test_invalid_edit_is_atomic(edits):
    doc = drawing()
    original = copy.deepcopy(doc)
    with pytest.raises(core.RuiError):
        canvas.apply(doc, {"op": "vector", "id": "icon", "edits": edits})
    assert doc == original


def test_svg_arc_and_short_commands_convert_to_editable_controls():
    doc = drawing()
    scene = canvas.canvas_meta(doc, "vectors")["icon"]
    scene["layers"][0]["d"] = "M 10 40 a 30 30 0 0160 0 Q 80 20 90 50 t 5 10"
    canvas.apply(doc, {"op": "vector", "id": "icon", "edits": [
        {"action": "toPath"}, {"action": "handle", "index": 0, "side": "out", "x": 10, "y": 33},
    ]})
    after = canvas.canvas_meta(doc, "vectors")["icon"]["layers"][0]
    assert after["d"].startswith("M 10 40 C 10 33 ")
    assert after["d"].count("C") == 6
    assert after["d"].endswith("95 60")
    assert after["stroke"]["width"] == 4


def test_dry_run_accepts_incremental_edit_without_scene_or_render(tmp_path, monkeypatch):
    doc = drawing()
    path = tmp_path / "vector.json"
    path.write_text(json.dumps(doc), encoding="utf8")
    before = path.read_bytes()
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "rel", lambda p: Path(p).relative_to(tmp_path).as_posix())
    result = canvas.transaction({"path": str(path), "dryRun": True, "ops": [
        {"op": "vector", "id": "icon", "edits": [{"action": "split", "t": 0.75}]}
    ]})
    assert result["ok"] and not result["written"]
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]
