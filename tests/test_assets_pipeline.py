"""Issue #12: Asset-Pipeline (Status, Nachbearbeitung, 9-Slice, Upload mit Sperrdatei, Export, Pruefstatus)."""
import json
import os
import sys

import pytest
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ai"))
import rui_assets as assets  # noqa: E402
import rui_core as core  # noqa: E402


@pytest.fixture
def game(tmp_path, monkeypatch):
    monkeypatch.setenv("SWISSUI_PROJECTS", str(tmp_path / "store.json"))
    for k in ("ROBLOX_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    g = tmp_path / "Game"
    g.mkdir()
    core.project_add(str(g))
    return g


def frame_png(path, size=96, border=12):
    im = Image.new("RGBA", (size + 20, size + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((10, 10, 10 + size - 1, 10 + size - 1), fill=(40, 40, 60, 255), outline=(250, 200, 0, 255), width=border)
    im.save(path)


def doc_with(game, files):
    d = {"$schema": "x", "schemaVersion": 2, "target": "roblox", "meta": {"name": "AssetTest"},
         "root": {"id": "sg", "className": "ScreenGui", "name": "AssetTest", "children": []},
         "assets": [{"id": i, "kind": "image", "source": {"file": f}} for i, f in files.items()]}
    p = game / "asset-test.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    return p


def test_postprocess_trims_and_limits(tmp_path):
    p = tmp_path / "big.png"
    im = Image.new("RGBA", (2048, 2048), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((200, 300, 1800, 1700), fill=(255, 0, 0, 255))
    im.save(p)
    info = assets.postprocess(str(p))
    assert max(info["width"], info["height"]) == 1024
    out = Image.open(p)
    assert out.size == (info["width"], info["height"])


def test_suggest_slice_finds_frame_center(tmp_path):
    p = tmp_path / "frame.png"
    frame_png(p)
    assets.postprocess(str(p))
    r = assets.suggest_slice(str(p))
    assert r is not None
    x0, y0, x1, y1 = r["value"]
    w, h = Image.open(p).size
    assert 10 <= x0 <= 20 and 10 <= y0 <= 20 and w - 20 <= x1 <= w - 10 and h - 20 <= y1 <= h - 10


def test_upload_once_lockfile_and_export(game):
    a = game / "a.png"
    b = game / "b.png"
    frame_png(a)
    Image.new("RGBA", (32, 32), (0, 200, 0, 255)).save(b)
    p = doc_with(game, {"img-a": str(a), "img-b": str(b)})
    calls = []

    def fake_upload(path, name):
        calls.append(name)
        return str(1000 + len(calls))
    r = assets.upload(str(p), str(game), uploader=fake_upload, moderation=lambda aid: "Reviewing")
    assert sorted(r["uploaded"]) == ["img-a", "img-b"] and len(calls) == 2
    lock = json.loads((game / "rui.assets.lock.json").read_text(encoding="utf-8"))
    assert all("key" not in json.dumps(e).lower() for e in lock["assets"].values())
    r2 = assets.upload(str(p), str(game), uploader=fake_upload, moderation=lambda aid: "Approved")
    assert r2["uploaded"] == [] and len(calls) == 2, "zweiter Lauf darf nichts hochladen"
    # Export liest die Sperrdatei, das Dokument bleibt unveraendert
    before = p.read_text(encoding="utf-8")
    ex = core.export(str(p), into=str(game))
    text = (game / "src" / "client" / "UI" / "AssetTest" / "Assets.luau").read_text(encoding="utf-8")
    assert "rbxassetid://1001" in text and "rbxassetid://1002" in text and "MISSING" not in text
    assert p.read_text(encoding="utf-8") == before
    assert any(w.startswith("W14") and "noch nicht geprueft" in w for w in ex["warnings"])
    # Pruefstatus aktualisieren: abgelehnt landet im Exportbericht
    assets.refresh_moderation(str(game), moderation=lambda aid: "Rejected" if aid == "1001" else "Approved")
    ex = core.export(str(p), into=str(game))
    assert any("abgelehnt" in w for w in ex["warnings"]), ex["warnings"]


def test_status_table(game):
    a = game / "a.png"
    frame_png(a)
    p = doc_with(game, {"img-a": str(a)})
    r = assets.status(str(p), str(game))
    assert r["assets"][0]["state"] == "Datei bereit" and r["summary"]["Datei bereit"] == 1


def test_generate_without_yes_only_plans(game, monkeypatch):
    monkeypatch.setenv("SWISSUI_IMAGE_BACKEND", "openai")
    d = {"$schema": "x", "schemaVersion": 2, "target": "roblox", "meta": {"name": "Gen", "imageStyle": "Cartoon"},
         "root": {"id": "sg", "className": "ScreenGui", "name": "Gen", "children": []},
         "assets": [{"id": f"i{n}", "kind": "image", "source": {"file": f"assets/generated/gen/i{n}.png", "prompt": f"Icon {n}"}}
                    for n in range(5)]}
    p = game / "gen.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    r = assets.generate(str(p))
    assert r["count"] == 5 and r["usdEstimate"] > 0 and "--yes" in r["note"]
    assert "Cartoon" in r["plan"][0]["prompt"] and "no known characters" in r["plan"][0]["prompt"]
    assert not (game / "assets").exists()


def test_export_without_upload_warns_w14_and_placeholder():
    _, files, warns = core._exporter().export_document(json.load(open(os.path.join(ROOT, "schema", "examples", "shop-ui.json"), encoding="utf-8")))
    assert any(w.startswith("W14 Asset icon-close") for w in warns)
    assert 'RunService:IsStudio() then "rbxasset://textures/ui/GuiImagePlaceholder.png"' in files["Assets.luau"]
    assert "function ShopUI.preload()" in files["init.luau"] and "PreloadAsync" in files["init.luau"]
