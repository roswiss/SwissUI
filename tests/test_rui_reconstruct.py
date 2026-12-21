"""Temporary image inputs through the public MCP interface. No cached scenes."""
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw
import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_core as core
import rui_mcp
import rui_reconstruct as recon


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "live", lambda *a, **k: None)
    session = rui_mcp.Session()

    def call(name="rui_reconstruct", fail=False, **args):
        packet = {"jsonrpc": "2.0", "method": "tools/call", "id": 1,
                  "params": {"name": name, "arguments": args}}
        response = session.handle(packet)["result"]
        text = response["content"][0]["text"]
        assert response["isError"] is fail and "Traceback" not in text, text[:500]
        return text if fail else json.loads(text)
    call.dest = str(tmp_path / "out" / "copy.swissui")
    return call


def picture(folder, name="shape", color="#2F3754", blank=False):
    im = Image.new("RGB", (320, 240), "#101218")
    if not blank:
        ImageDraw.Draw(im).rectangle((50, 80, 249, 159), fill=color)
    path = folder / (name + ".png")
    im.save(path)
    return str(path)


def test_preview_has_no_side_effects_and_no_scene_input(tmp_path, run):
    path = picture(tmp_path)
    original = Path(path).read_bytes()
    result = run(images=[path], ocr=False, dest=run.dest)
    assert result["dryRun"] and not result["written"] and not result["sceneCache"]
    assert len(result["menus"]) == 1
    assert result["coverage"]["nativePx"] == 200*80
    assert result["menus"][0]["layers"][0]["kind"] == "panel"
    assert not Path(run.dest).parent.exists()
    assert Path(path).read_bytes() == original
    run(images=[path], fresh=False, fail=True)
    run(images=[path], scene={"nodes": []}, fail=True)


def test_fidelity_distinguishes_rest_only_and_uncovered(tmp_path, run):
    path = picture(tmp_path, blank=True)
    result = run(images=[path], ocr=False, rest=True, dryRun=False, dest=run.dest)
    assert result["coverage"]["nativePx"] == 0 and result["coverage"]["restPct"] == 100
    before = Path(run.dest).read_bytes()
    measured = run("rui_fidelity", path=run.dest)
    assert result["coverage"] == measured["coverage"] and result["revision"] == measured["revision"]
    assert not measured["written"] and result["warnings"]
    run("rui_fidelity", path=run.dest, menu="missing", fail=True)
    run(images=[path], ocr=False, dryRun=False, dest=run.dest, fail=True)
    assert before == Path(run.dest).read_bytes()
    no_rest = run(images=[path], ocr=False, rest=False)
    assert no_rest["coverage"]["uncoveredPct"] == 100


def test_real_project_edit_and_hidden_ancestor(tmp_path, run):
    result = run(images=[picture(tmp_path)], ocr=False, rest=True, dryRun=False, dest=run.dest)
    first = result["menus"][0]["layers"][0]
    dest = str(tmp_path / "out" / "variant.swissui")
    run("rui_bildstudio", path=run.dest, revision=result["revision"], out=dest,
        ops=[{"op": "edit", "id": first["id"], "hidden": True},
             {"op": "create", "kind": "panel", "parent": first["id"],
              "box": {"x": 80, "y": 90, "w": 48, "h": 40}}])
    measured = run("rui_fidelity", path=dest)
    assert measured["menus"][0]["visibleLayers"] == 0
    assert measured["coverage"]["nativePx"] == 0
    assert measured["coverage"]["uncoveredPx"] == 200*80
    assert measured["coverage"]["restPx"] == 320*240-200*80


def test_overlap_and_placement_never_double_count(tmp_path, run):
    result = run(images=[picture(tmp_path)], ocr=False, dryRun=False, dest=run.dest)
    first = result["menus"][0]["layers"][0]
    dest = str(tmp_path / "out" / "overlap.swissui")
    run("rui_bildstudio", path=run.dest, out=dest, ops=[
        {"op": "duplicate", "id": first["id"], "dx": 10, "dy": 0}])
    c = run("rui_fidelity", path=dest)["coverage"]
    assert c["nativePx"] == 210*80
    assert sum(c[name+"Px"] for name in ("rest", "native", "raster", "uncovered")) == c["pixels"]


def test_temporarily_mocked_ocr_only_and_real_menu_linker(tmp_path, run, monkeypatch):
    # The platform-specific OCR is isolated here. All geometry, linking, encoding
    # and re-reading are real and receive no prepared scene or rectangle hints.
    words = iter([("LOBBY", "SHOP"), ("SHOP", "BACK")])

    def read(image):
        title, caption = next(words)
        return {"words": [
            dict(text=title, line=0, x=105, y=14, w=110, h=36),
            dict(text=caption, line=1, x=118, y=106, w=72, h=24),
        ]}
    monkeypatch.setattr(recon, "_analysis", read)
    paths = [picture(tmp_path, "lobby"), picture(tmp_path, "shop", "#A28F6A")]
    result = run(images=paths, names=["Lobby", "Shop"], dryRun=False, dest=run.dest)
    a, b = result["menus"]
    assert a["links"][0]["target"] == b["id"]
    assert b["links"][0]["target"] == "back"
    assert next(n for n in a["layers"] if n.get("link"))["box"] == [50, 80, 200, 80]
    assert a["textLayers"] == b["textLayers"] == 2
    assert run("rui_fidelity", path=run.dest, menu=b["id"])["coverage"] == b["coverage"]
    assert run("rui_bildstudio", path=run.dest, menu=b["id"])["menu"] == b["id"]


def test_invalid_arguments_and_bad_images_never_write(tmp_path, run):
    path = picture(tmp_path)
    for invalid in [
        {"images": []}, {"images": [path]*9}, {"images": [path], "names": ["a", "b"]},
        {"images": [path], "dryRun": "false"}, {"images": [path], "dryRun": False},
        {"images": [path], "rest": True, "adaptive": True},
        {"images": [path], "dryRun": False, "dest": str(tmp_path / "wrong.swissui")},
        {"images": [path], "dryRun": False, "dest": str(tmp_path / "out" / "wrong.txt")},
    ]:
        run(**invalid, fail=True)
    p = tmp_path / "broken.png"
    p.write_bytes(b"not a PNG")
    run(images=[str(p)], dryRun=False, dest=run.dest, fail=True)
    assert not Path(run.dest).exists()


def test_tampered_projects_refused(tmp_path, run):
    p = tmp_path / "broken.swissui"
    p.write_bytes(b"Not a project")
    run("rui_fidelity", path=str(p), fail=True)


def test_pixel_realignment_keeps_navigation(tmp_path, run, monkeypatch):
    main = picture(tmp_path, "lobby")
    target = picture(tmp_path, "shop", blank=True)
    with Image.open(target) as im:
        ImageDraw.Draw(im).rectangle((20, 16, 72, 24), fill="#FFFFFF")
        im.save(target)
    captions = iter([
        [{"text":"LOBBY", "line":0, "x":105, "y":14, "w":110, "h":36},
         {"text":"SHOP", "line":1, "x":118, "y":106, "w":72, "h":24}],
        [{"text":"BACK", "line":0, "x":20, "y":30, "w":52, "h":12},
         {"text":"SHOP", "line":1, "x":120, "y":71, "w":80, "h":26}],
    ])
    monkeypatch.setattr(recon, "_analysis", lambda im: {"words": next(captions)})
    result = run(images=[main, target], names=["Lobby", "Shop"])
    back = next(b for b in result["menus"][1]["layers"] if b["name"] == "BACK")
    assert back["link"] == "back" and back["box"][1] < 20


def test_ocr_always_uses_fresh_mode_and_never_returns_scenes(monkeypatch):
    def fake(command, **kwargs):
        assert command[-1] == "--fresh"
        assert kwargs["input"].startswith(b"\x89PNG")
        return type("Result", (), {"stdout": b'{"scene":{"nodes":[]}}'})
    monkeypatch.setattr(recon.subprocess, "run", fake)
    result = recon._analysis(Image.new("RGB", (32, 32)))
    assert result["words"] == [] and "warning" in result and "scene" not in result
