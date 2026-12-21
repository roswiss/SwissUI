"""Tests fuer das Studio-Plugin (studio-plugin/): Build, Registry-Modul und die Patch-Ops, die es sendet."""
import json
import os
import subprocess
import sys
import xml.dom.minidom

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ai"))
sys.path.insert(0, os.path.join(ROOT, "studio-plugin"))
import build as plugin_build  # noqa: E402
import rui_core as core  # noqa: E402


@pytest.fixture
def doc_path():
    name = "pytest-studio-plugin"
    p = os.path.join(core.DOCS_DIR, name + ".json")
    if os.path.exists(p):
        os.remove(p)
    yield core.new(name)["path"]
    os.remove(p)


def test_build_rbxmx(tmp_path):
    out = plugin_build.build(str(tmp_path / "p.rbxmx"))
    dom = xml.dom.minidom.parse(out)
    items = dom.getElementsByTagName("Item")
    names = {}
    for it in items:
        props = it.getElementsByTagName("Properties")[0]
        name = [s for s in props.getElementsByTagName("string") if s.getAttribute("name") == "Name"][0].firstChild.data
        src = props.getElementsByTagName("ProtectedString")[0]
        names[name] = (it.getAttribute("class"), "".join(n.data for n in src.childNodes))
    assert names["AIRobloxUIStudio"][0] == "Script"
    for m in ("Importer", "Serializer", "Http", "Registry", "Version"):
        assert names[m][0] == "ModuleScript", m
    # Importer ist derselbe wie in den E2E-Tests und im Instances-Export
    with open(os.path.join(ROOT, "e2e", "studio", "importer.luau"), encoding="utf-8") as f:
        with open(os.path.join(ROOT, "export", "react-luau", "runtime", "StudioFx.luau"), encoding="utf-8") as fx:
            runtime = fx.read()
        assert runtime in names["Importer"][1]
        assert names["Importer"][1] == f.read().replace('"" -- @SWISSUI_FX@', '[====[' + runtime + ']====]')
    # alle require() im Plugin zeigen auf vorhandene Module
    import re
    for src in (names["AIRobloxUIStudio"][1], names["Serializer"][1]):
        for mod in re.findall(r"require\(script(?:\.Parent)?\.(\w+)\)", src):
            assert mod in names, mod


def test_cdata_escape():
    assert plugin_build.cdata("a]]>b") == "<![CDATA[a]]]]><![CDATA[>b]]>"
    dom = xml.dom.minidom.parseString("<x>" + plugin_build.cdata("x = t[[1]]>2") + "</x>")
    assert "".join(n.data for n in dom.documentElement.childNodes) == "x = t[[1]]>2"


def test_registry_module_lists_writable_properties():
    src = plugin_build.registry_module()
    frame = next(l for l in src.splitlines() if l.strip().startswith('["Frame"]'))
    assert 's = "GuiObject"' in frame and "c = true" in frame
    gui = next(l for l in src.splitlines() if l.strip().startswith('["GuiObject"]'))
    for p in ('"Size","UDim2"', '"BackgroundColor3","Color3"', '"AnchorPoint","Vector2"', '"LayoutOrder","int"'):
        assert p in gui, p
    # schreibgeschuetzt, veraltet oder Instance-Verweis: nicht im Diff
    assert '"AbsoluteSize"' not in src
    assert '"BackgroundColor",' not in src
    assert '"NextSelectionUp"' not in src
    text = next(l for l in src.splitlines() if l.strip().startswith('["TextLabel"]'))
    assert '"Text","string"' in text and '"FontFace","Font"' in text


def test_patch_attr_renames_node(doc_path):
    r = core.patch(doc_path, [{"op": "attr", "id": "title", "key": "name", "value": "Ueberschrift"},
                              {"op": "set", "id": "title", "property": "Text", "value": "Neu"}])
    assert r["ok"], r["errors"]
    d = json.dumps(core.read(doc_path)["document"])
    assert '"name": "Ueberschrift"' in d and '"Text": "Neu"' in d


def test_patch_attr_rejects_other_keys(doc_path):
    with pytest.raises(core.RuiError):
        core.patch(doc_path, [{"op": "attr", "id": "title", "key": "children", "value": []}])


def test_cli_patch_reads_ops_from_stdin(doc_path):
    """So ruft die Web-App den Patch fuer das Plugin auf (app/server/ruiPlugin.ts, runRui)."""
    ops = [{"op": "set", "id": "title", "property": "Text", "value": "Aus Studio"}]
    p = subprocess.run([sys.executable, os.path.join(ROOT, "ai", "rui.py"), "patch", doc_path],
                       input=json.dumps(ops), capture_output=True, text=True, cwd=ROOT, timeout=60)
    r = json.loads(p.stdout)
    assert r["ok"], r
    assert '"Text": "Aus Studio"' in json.dumps(core.read(doc_path)["document"], ensure_ascii=False)


def test_cli_write_from_stdin_like_plugin(tmp_path):
    """Neues Dokument aus Studio: so speichert die Web-App es (rui.py write <pfad> -)."""
    doc = {"$schema": "../schema/roblox-ui-document.schema.json", "schemaVersion": 2, "target": "roblox",
           "meta": {"name": "StudioUi", "generator": "ai-roblox-ui-studio/studio-plugin"},
           "screens": [{"id": "studio-ui", "className": "ScreenGui", "name": "StudioUi", "children": [
               {"id": "panel", "className": "Frame", "name": "Panel", "properties": {
                   "Size": {"$type": "UDim2", "value": [0.5, 0, 0.5, 0]},
                   "BackgroundColor3": {"$type": "Color3", "value": "#181C29"}}}]}]}
    rel = "documents/pytest-studio-new.json"
    try:
        p = subprocess.run([sys.executable, os.path.join(ROOT, "ai", "rui.py"), "write", rel, "-"],
                           input=json.dumps(doc), capture_output=True, text=True, cwd=ROOT, timeout=60)
        r = json.loads(p.stdout)
        assert r["written"] and r["ok"], r
    finally:
        f = os.path.join(ROOT, rel)
        if os.path.exists(f):
            os.remove(f)


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "STUDIO_DIR", str(tmp_path / ".rui-studio"))
    return tmp_path / ".rui-studio"


def test_studio_offline(bridge):
    assert core.studio("status")["online"] is False
    with pytest.raises(core.RuiError):
        core.studio("push")


def test_studio_roundtrip_with_fake_plugin(bridge):
    """Spielt Web-App + Plugin nach: Befehl abholen, Ergebnis schreiben."""
    import threading
    import time
    bridge.mkdir()
    (bridge / "status.json").write_text(json.dumps({"placeId": 0, "aiAllowed": True, "seenAtMs": time.time() * 1000}))
    seen = {}

    def plugin():
        cmds = bridge / "commands"
        for _ in range(100):
            if cmds.exists() and list(cmds.glob("*.json")):
                f = next(cmds.glob("*.json"))
                cmd = json.loads(f.read_text())
                f.unlink()
                seen.update(cmd)
                (bridge / "results").mkdir(exist_ok=True)
                (bridge / "results" / f.name).write_text(json.dumps({"ok": True, "message": "ShopUI importiert"}))
                return
            time.sleep(0.05)

    t = threading.Thread(target=plugin)
    t.start()
    r = core.studio("import", "schema/examples/shop-ui.json", timeout=10)
    t.join()
    assert r["ok"] and r["action"] == "import"
    assert seen["doc"] == os.path.realpath(os.path.join(ROOT, "schema", "examples", "shop-ui.json"))


def test_studio_error_from_plugin_raises(bridge):
    import threading
    import time
    bridge.mkdir()
    (bridge / "status.json").write_text(json.dumps({"seenAtMs": time.time() * 1000}))

    def plugin():
        for _ in range(100):
            fs = list((bridge / "commands").glob("*.json")) if (bridge / "commands").exists() else []
            if fs:
                fs[0].unlink()
                (bridge / "results").mkdir(exist_ok=True)
                (bridge / "results" / fs[0].name).write_text(json.dumps({"ok": False, "error": "nicht freigegeben"}))
                return
            time.sleep(0.05)

    t = threading.Thread(target=plugin)
    t.start()
    with pytest.raises(core.RuiError, match="nicht freigegeben"):
        core.studio("remove", timeout=10)
    t.join()


def test_mcp_lists_rui_studio():
    import rui_mcp
    names = [t["name"] for t in rui_mcp.TOOLS]
    assert "rui_studio" in names
