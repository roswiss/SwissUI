"""Real MCP transactions for SwissUI preview layers. No screenshots or live projects."""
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
    path = tmp_path / "preview.json"
    path.write_bytes((AI / "templates" / "canvas.json").read_bytes())
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "live", lambda *a, **kw: None)
    session = rui_mcp.Session()

    def call(*ops, tool="rui_canvas", error=False, **args):
        if ops:
            args["ops"] = list(ops)
        out = session.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": tool, "arguments": {"path": str(path), **args}}})["result"]
        text = out["content"][0]["text"]
        assert out["isError"] is error and "Traceback" not in text, text
        if not error:
            result = json.loads(text)
            assert result.get("ok", True), text
            return result
        return text

    call.path = path
    call.read = lambda: json.loads(path.read_bytes())
    call.stack = lambda: call.read()["extensions"]["swissui.canvas"]["stacks"]
    call({"op": "create", "id": "box", "type": "frame", "parent": "main-gui", "size": [300, 160],
          "fill": "#111111", "radius": 16, "shadow": {"x": 1, "y": 3}},
         {"op": "asset", "value": {"id": "art", "kind": "image", "source": {"uri": "rbxassetid://123456"}}})
    return call


def stack(id="box", **data):
    return {"op": "paintStack", "id": id, **data}


RAMP = {"type": "linear", "stops": [{"color": "#00ff44", "at": .3, "opacity": .2},
                                     {"color": "#ff2233", "at": .8}]}
LAYERS = [{"type": "solid", "color": "#aaccee", "opacity": .5, "blend": "multiply"},
          {"type": "gradient", "gradient": RAMP, "visible": False},
          {"type": "image", "asset": "art", "fit": "tile", "tileSize": [24, 32]}]
EFFECTS = [{"type": "shadow", "color": "#FF0055", "x": -4, "opacity": .4}, {"type": "shadow", "spread": -2},
           {"type": "innerShadow"}, {"type": "blur"}, {"type": "backdropBlur", "radius": 24},
           {"type": "brightness", "amount": 1.5}, {"type": "contrast"}, {"type": "saturate", "amount": 0}]


def test_stack_roundtrip_inspect_optional_sections_and_reversible_native_base(rpc):
    before = rpc.read()["root"]
    op = stack(fills=LAYERS, effects=EFFECTS, opacity=.8, blend="difference",
               mask={"type": "image", "asset": "art", "mode": "luminance", "invert": True})
    preview = rpc(op, dryRun=True)
    assert not preview["written"] and "box" in preview["nativeApproximations"]
    assert not rpc.read().get("extensions", {}).get("swissui.canvas", {}).get("stacks")
    assert rpc(op)["written"]
    data = rpc.stack()["box"]
    assert rpc(tool="rui_inspect", ids=["box"])["layers"][0]["paintStack"] == data
    assert [f["type"] for f in data["fills"]] == ["solid", "gradient", "image"]
    assert data["fills"][0]["color"] == "#AACCEE"
    assert data["fills"][1]["gradient"]["stops"][0]["opacity"] == .2
    assert data["fills"][2]["tileSize"] == [24, 32]
    assert [e["type"] for e in data["effects"]] == [e["type"] for e in EFFECTS]
    assert data["mask"]["invert"] and data["mask"]["mode"] == "luminance"
    rpc(stack(mask=None, opacity=1))
    assert rpc.stack()["box"] == {k: v for k, v in data.items() if k not in ("mask", "opacity")}
    rpc(stack(fills=[], effects=None, blend="normal"))
    assert "paintStack" not in rpc(tool="rui_inspect", ids=["box"])["layers"][0]
    assert rpc.read()["root"] == before


@pytest.mark.parametrize("mask", [
    {"type": "rectangle", "radius": 24, "scale": [.8, .75], "center": [.4, .5]},
    {"type": "ellipse", "center": [.8, .6]},
    {"type": "polygon", "points": [[.5, 0], [1, 1], [0, 1]]},
    {"type": "gradient", "gradient": RAMP, "mode": "alpha"},
])
def test_mask_duplicate_copy_locks_and_cleanup(rpc, mask):
    rpc(stack(mask=mask), {"op": "duplicate", "id": "box", "newId": "second", "dx": 300})
    assert rpc.stack()["box"] == rpc.stack()["second"]
    rpc(stack("second", mask=None), {"op": "edit", "id": "box", "locked": True})
    assert "second" not in rpc.stack()
    assert "gesperrt" in rpc(stack(mask=None), error=True)
    rpc({"op": "edit", "id": "box", "locked": False}, {"op": "remove", "id": "box"})
    assert not rpc.read().get("extensions", {}).get("swissui.canvas", {}).get("stacks")


@pytest.mark.parametrize("invalid", [
    stack(), stack(locked=False), stack(opacity=True), stack(blend="url(https://example.com)"),
    stack(fills=[LAYERS[0]]*17), stack(fills=[{"type": "solid", "color": "red"}]),
    stack(fills=[{"type": "image", "asset": "https://example.com/image.png"}]),
    stack(fills=[{"type": "image", "asset": "art", "url": "file:///somewhere"}]),
    stack(fills=[{"type": "gradient", "gradient": dict(RAMP, scale=[0, 1])}]),
    stack(fills=[{"type": "gradient", "gradient": dict(RAMP, angle=10**999)}]),
    stack(fills=[{"type": "gradient", "gradient": dict(RAMP, css="url(secret)")}]),
    stack(mask={"type": "polygon", "points": [[0, 0], [1, 1]]}),
    stack(mask={"type": "image", "asset": "missing"}),
    stack(mask={"type": "ellipse", "invert": "true"}),
    stack(effects=[{"type": "blur", "radius": 1024}]), stack(effects=[{"type": "url"}]),
    stack(effects=[{"type": "shadow", "opacity": 1.3}]), stack(effects=[{"type": "blur"}]*13),
    stack("main-gui", opacity=.3),
])
def test_invalid_stack_rolls_back_batch(rpc, invalid):
    before = rpc.path.read_bytes()
    assert "Operation 2" in rpc({"op": "edit", "id": "box", "fill": "#005599"}, invalid, error=True)
    assert rpc.path.read_bytes() == before


def test_w3_active_overlay_requests_review_inactive_overlay_uses_base(rpc):
    rpc({"op": "create", "type": "text", "parent": "box", "id": "label", "text": "Beispiel",
         "size": [100, 30], "fontSize": 16, "ink": "#FFFFFF"})
    warnings = rpc(stack(fills=LAYERS))["warnings"]
    assert any(w.startswith("W3 label:") and "Füllstapel" in w for w in warnings)
    assert not any(w.startswith("W3 label:") for w in rpc(stack(fills=[dict(LAYERS[0], visible=False)]))["warnings"])


def test_native_approximation_notice_preserves_existing_gradient_reasons(rpc):
    out = rpc({"op": "edit", "id": "box", "gradient": dict(RAMP, type="diamond")}, stack(fills=LAYERS))
    reasons = out["nativeApproximations"]["box"]
    assert any("diamond" in r for r in reasons) and any("Füllstapel" in r for r in reasons)
