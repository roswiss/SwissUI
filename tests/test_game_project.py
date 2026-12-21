"""Issue #10: Export direkt und Rojo-sicher ins Spielprojekt (rui.project.json, --into, watch, remove)."""
import json
import os
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ai"))
import rui_core as core  # noqa: E402

SHOP = os.path.join(ROOT, "schema", "examples", "shop-ui.json")


@pytest.fixture
def game(tmp_path, monkeypatch):
    monkeypatch.setenv("SWISSUI_PROJECTS", str(tmp_path / "store" / "projects.json"))
    proj = tmp_path / "MyGame"
    proj.mkdir()
    return proj


def test_outside_repo_rejected_until_approved(game):
    with pytest.raises(core.RuiError, match="nicht freigegeben"):
        core.export("schema/examples/shop-ui.json", into=str(game))
    with pytest.raises(core.RuiError, match="ausserhalb"):
        core.export("schema/examples/shop-ui.json", out_dir=str(game / "x"))


def test_project_add_creates_config(game):
    r = core.project_add(str(game), "src/client/UI")
    assert r["created"] is True
    cfg = json.loads((game / "rui.project.json").read_text(encoding="utf-8"))
    assert cfg["exportDir"] == "src/client/UI"
    assert core.project_list()["projects"][0]["config"] is True


def test_project_inside_repo_rejected(game):
    with pytest.raises(core.RuiError, match="ausserhalb des Tool-Repositorys"):
        core.project_add(os.path.join(ROOT, "documents"))


def test_export_into_writes_only_changes(game):
    core.project_add(str(game))
    r1 = core.export("schema/examples/shop-ui.json", into=str(game))
    target = game / "src" / "client" / "UI" / "ShopUI"
    assert target.is_dir() and (target / "Manifest.luau").exists()
    assert sorted(r1["written"]) == sorted(r1["files"]) and r1["unchanged"] == []
    mtimes = {p.name: p.stat().st_mtime_ns for p in target.iterdir()}
    r2 = core.export("schema/examples/shop-ui.json", into=str(game))
    assert r2["written"] == [] and r2["removed"] == []
    assert {p.name: p.stat().st_mtime_ns for p in target.iterdir()} == mtimes
    assert not [p for p in target.iterdir() if p.name.endswith(".tmp")]


def test_document_change_touches_only_affected_files(game, tmp_path):
    core.project_add(str(game))
    doc = json.loads(open(SHOP, encoding="utf-8").read())
    src = game / "shop.json"
    src.write_text(json.dumps(doc), encoding="utf-8")
    core.export(str(src), into=str(game))
    # Mock-Daten aendern: nur Mock.luau und Manifest.luau duerfen sich aendern
    doc["state"]["variables"]["coins"]["mock"] = 99999
    src.write_text(json.dumps(doc), encoding="utf-8")
    r = core.export(str(src), into=str(game))
    assert "Manifest.luau" in r["written"]
    assert "App.luau" not in r["written"] and "Styles.luau" not in r["written"]


def test_config_options_passed_through(game):
    core.project_add(str(game))
    cfg = {"exportDir": "UI", "packages": 'game:GetService("ReplicatedStorage").Pkgs', "debugIds": True,
           "assetMap": "assets.json"}
    (game / "rui.project.json").write_text(json.dumps(cfg), encoding="utf-8")
    (game / "assets.json").write_text(json.dumps({"icon-coin": "rbxassetid://123"}), encoding="utf-8")
    core.export("schema/examples/shop-ui.json", into=str(game))
    out = game / "UI" / "ShopUI"
    assert 'local Packages = game:GetService("ReplicatedStorage").Pkgs' in (out / "App.luau").read_text(encoding="utf-8")
    assert "rui_id" in (out / "App.luau").read_text(encoding="utf-8")
    assert "rbxassetid://123" in (out / "Assets.luau").read_text(encoding="utf-8")


def test_export_dir_must_stay_inside_project(game):
    core.project_add(str(game))
    (game / "rui.project.json").write_text(json.dumps({"exportDir": "../elsewhere"}), encoding="utf-8")
    with pytest.raises(core.RuiError, match="ausserhalb des Spielprojekts"):
        core.export("schema/examples/shop-ui.json", into=str(game))


def test_remove_files_then_folder(game):
    core.project_add(str(game))
    core.export("schema/examples/shop-ui.json", into=str(game))
    r = core.remove("ShopUI", str(game))
    assert r["folderRemoved"] is True and "App.luau" in r["removed"]
    assert not (game / "src" / "client" / "UI" / "ShopUI").exists()
    assert (game / "src" / "client" / "UI").is_dir()


def test_remove_keeps_foreign_files(game):
    core.project_add(str(game))
    core.export("schema/examples/shop-ui.json", into=str(game))
    (game / "src" / "client" / "UI" / "ShopUI" / "notes.txt").write_text("x", encoding="utf-8")
    r = core.remove("ShopUI", str(game))
    assert r["folderRemoved"] is False and r["kept"] == ["notes.txt"]


def test_watch_exports_valid_and_keeps_last_on_error(game):
    core.project_add(str(game))
    shutil.copy(SHOP, game / "shop.json")
    cfg = json.loads((game / "rui.project.json").read_text(encoding="utf-8"))
    cfg["documents"] = ["shop.json"]
    (game / "rui.project.json").write_text(json.dumps(cfg), encoding="utf-8")
    state = {}
    ev = core.watch_step(str(game), state)
    assert ev and ev[0]["ok"] is True
    assert core.watch_step(str(game), state) == []  # keine Aenderung, nichts zu tun
    app = game / "src" / "client" / "UI" / "ShopUI" / "App.luau"
    before = app.read_text(encoding="utf-8")
    bad = json.loads((game / "shop.json").read_text(encoding="utf-8"))
    bad["screens"][1]["children"][1]["className"] = "NoSuchGuiClass"
    (game / "shop.json").write_text(json.dumps(bad), encoding="utf-8")
    os.utime(game / "shop.json", (1, 1))
    ev = core.watch_step(str(game), state)
    assert ev[0]["ok"] is False
    assert app.read_text(encoding="utf-8") == before
