"""Real guide operations through MCP, isolated from project files and live editing."""
import json
from pathlib import Path
import sys

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_core as core  # noqa: E402
import rui_mcp  # noqa: E402


@pytest.fixture
def rpc(tmp_path, monkeypatch):
    path = tmp_path / "guides.json"
    path.write_bytes((AI / "templates" / "canvas.json").read_bytes())
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "live", lambda *a, **kw: None)
    session = rui_mcp.Session()

    def call(*ops, tool="rui_canvas", error=False, **args):
        if ops:
            args["ops"] = list(ops)
        output = session.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": tool, "arguments": {"path": str(path), **args}}})["result"]
        text = output["content"][0]["text"]
        assert output["isError"] is error and "Traceback" not in text, text
        return text if error else json.loads(text)

    call.read = lambda: json.loads(path.read_bytes())
    call.guides = lambda: call.read().get("extensions", {}).get("swissui.canvas", {}).get("guides", {})
    call({"op": "create", "id": "box", "type": "frame", "parent": "main-gui", "size": [880, 460]},
         {"op": "create", "id": "label", "type": "text", "text": "Titel", "parent": "box"})
    return call


def guides(id="box", **kwargs):
    return {"op": "guides", "id": id, **kwargs}


def test_mcp_guides_merge_and_inspect_without_native_objects(rpc):
    before = rpc.read()
    op = guides(grids=[{"type": "columns", "count": 10, "margin": 18, "gutter": 12},
                       {"type": "grid", "size": 12.5, "color": "#e46f33", "opacity": .08},
                       {"type": "rows", "visible": False}], rulers=True)
    assert not rpc(op, dryRun=True)["written"]
    assert rpc.read() == before
    rpc(op, guides("main-gui", rulers=True), guides(lines=[{"axis": "x", "at": 21.125}, {"axis": "y", "at": 89}]))
    values = rpc.guides()
    data = values["box"]
    assert data["grids"][1] == {"type": "grid", "size": 12.5, "margin": 0, "visible": True,
                                "color": "#E46F33", "opacity": .08}
    assert not data["grids"][2]["visible"] and data["grids"][2]["count"] == 6
    assert data["lines"][0]["at"] == 21.125 and data["lines"][1]["axis"] == "y"
    assert values["main-gui"] == {"rulers": True} and data["rulers"]
    assert rpc(tool="rui_inspect", ids=["box"])["layers"][0]["guides"] == data
    assert rpc.read()["root"] == before["root"]
    rpc(guides(grids=[], visible=False))
    assert rpc.guides()["box"] == {"lines": data["lines"], "rulers": True, "visible": False}
    rpc(guides(lines=None, visible=True, rulers=False), guides("main-gui", rulers=False))
    assert not rpc.guides()


def test_guides_copy_lock_and_cleanup(rpc):
    rpc(guides(grids=[{}], lines=[{"at": 91, "axis": "x", "visible": False}]),
        {"op": "duplicate", "id": "box", "newId": "other"})
    assert rpc.guides()["box"] == rpc.guides()["other"]
    rpc(guides("other", lines=[]), {"op": "edit", "id": "box", "locked": True})
    assert "lines" in rpc.guides()["box"] and "lines" not in rpc.guides()["other"]
    assert "gesperrt" in rpc(guides(visible=False), error=True)
    rpc({"op": "edit", "id": "box", "locked": False},
        {"op": "remove", "id": "box"}, {"op": "remove", "id": "other"})
    assert not rpc.guides()


@pytest.mark.parametrize("invalid", [
    guides(), guides("label", rulers=True), guides("missing", grids=[{}]),
    guides(rulers="true"), guides(visible=1), guides(red=True),
    guides(grids=[{}] * 17), guides(grids=[{"size": False}]), guides(grids=[{"type": "unknown"}]),
    guides(grids=[{"type": "rows", "count": 1.3}]), guides(grids=[{"type": "columns", "gutter": -1}]),
    guides(grids=[{"type": "grid", "gutter": 12}]), guides(grids=[{"margin": -18}]),
    guides(lines=[{"at": 1, "axis": "z"}]), guides(lines=[{"axis": "x"}]), guides(lines="wrong"),
    guides(lines=[{"axis": "y", "at": 2, "color": "url(https://example.com)"}]),
    guides(lines=[{"axis": "y", "at": 2, "opacity": 2}]), guides(lines=[{"axis": "x", "at": 2}] * 257),
])
def test_guides_error_is_atomic(rpc, invalid):
    before = rpc.read()
    rpc(guides(rulers=True), invalid, error=True)
    assert rpc.read() == before
