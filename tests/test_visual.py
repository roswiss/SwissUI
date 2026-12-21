"""Ausbaustufe 14: Datenlagen, Pseudo-Sprache, Dokument-Diff, Pixel-Diff (ohne Browser)."""
import copy
import json
import os
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ai"))
import rui_visual as visual  # noqa: E402

SHOP = os.path.join(ROOT, "schema", "examples", "shop-ui.json")


def shop():
    return json.load(open(SHOP, encoding="utf-8"))


def test_scenarios_auto():
    d = shop()
    leer = visual.scenario_doc(d, "leer")["state"]["variables"]
    assert leer["items"]["mock"] == [] and leer["coins"]["mock"] == 0
    ext = visual.scenario_doc(d, "extrem")["state"]["variables"]
    assert len(ext["items"]["mock"]) >= 30 and ext["coins"]["mock"] == 9999999
    ids = [i["id"] for i in ext["items"]["mock"]]
    assert len(set(ids)) == len(ids), "repeat-Keys muessen eindeutig bleiben"
    assert ext["items"]["mock"][0]["icon"].startswith("rbxassetid://")
    assert visual.scenario_doc(d, "normal") == d


def test_own_scenario_wins():
    d = shop()
    d["state"]["variables"]["coins"]["scenarios"] = {"extrem": 5}
    assert visual.scenario_doc(d, "extrem")["state"]["variables"]["coins"]["mock"] == 5


def test_pseudo_keeps_placeholders_and_grows():
    t = visual.pseudo("{value} Coins")
    assert "{value}" in t and t.startswith("[") and t.endswith("]")
    assert len(visual.pseudo("Kaufen jetzt")) >= len("Kaufen jetzt") * 1.3
    d = visual.pseudo_doc(shop())
    assert "Shop" not in json.dumps(d["screens"][1]["children"][-1]["children"][0])  # Header-Titel umgewandelt


def test_doc_changes_lists_token_and_property():
    a = shop()
    b = copy.deepcopy(a)
    b["stylesheets"][0]["tokens"]["Green700"] = {"$type": "Color3", "value": "#B45309"}
    b["screens"][1]["children"][-1]["properties"]["Position"] = {"$type": "UDim2", "value": [0.5, 0, 0.4, 0]}
    ch = visual.doc_changes(a, b)
    assert any(c.startswith("Token tokens.Green700") for c in ch), ch
    assert any(".Position:" in c for c in ch), ch
    assert visual.doc_changes(a, a) == []


def test_pixel_diff(tmp_path):
    from PIL import Image
    a = Image.new("RGB", (64, 64), (10, 10, 10))
    b = a.copy()
    b.paste((200, 0, 0), (16, 16, 32, 32))
    a.save(tmp_path / "a.png")
    b.save(tmp_path / "b.png")
    r = visual.pixel_diff(str(tmp_path / "a.png"), str(tmp_path / "b.png"), str(tmp_path / "d.png"))
    assert r["changedPixels"] == 256 and r["bbox"] == [16, 16, 32, 32] and r["cells"] == 1
    same = visual.pixel_diff(str(tmp_path / "a.png"), str(tmp_path / "a.png"), str(tmp_path / "e.png"))
    assert same["changedPixels"] == 0


@pytest.mark.skipif(not shutil.which("node") or os.environ.get("RUI_SKIP_RENDER") == "1", reason="kein Node/Browser")
def test_matrix_has_at_least_24_images():
    try:
        r = visual.matrix("schema/examples/shop-ui.json")
    except Exception as e:  # Browser fehlt
        pytest.skip(str(e)[:200])
    assert r["count"] >= 24 and os.path.exists(os.path.join(ROOT, r["sheet"]))
