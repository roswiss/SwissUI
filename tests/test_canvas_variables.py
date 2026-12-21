"""Exercise the design-time collections through the same MCP writes as the web editor."""
import json
from pathlib import Path
import sys

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_core as core
import rui_mcp


@pytest.fixture
def edit(tmp_path, monkeypatch):
    path = tmp_path / "variables.json"
    path.write_bytes((AI / "templates" / "canvas.json").read_bytes())
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "live", lambda *args, **kw: None)
    session = rui_mcp.Session()

    def send(*ops, tool="rui_canvas", reject=False, **kw):
        if ops:
            kw["ops"] = list(ops)
        before = path.read_bytes()
        result = session.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": tool, "arguments": {"path": str(path), **kw}}})["result"]
        text = result["content"][0]["text"]
        assert result["isError"] is reject, text[:500]
        assert "Traceback" not in text
        if reject or kw.get("dryRun"):
            assert path.read_bytes() == before
        if reject:
            return text
        body = json.loads(text)
        assert body.get("ok", True), body
        return body

    send.inspect = lambda **kw: send(tool="rui_inspect", properties=True, **kw)
    send.read = lambda: json.loads(path.read_text(encoding="utf-8"))
    return send


DAY, NIGHT = "Tag / hell", "Nacht 🌙"


def op(action, cid="ui", **kw):
    return dict(op="collection", action=action, collection=cid, **kw)


def group(cid="ui"):
    return op("create", cid, name="Oberfläche", modes=[DAY, NIGHT])


def var(key, kind, day, night, cid="ui"):
    return op("variable", cid, kind=kind, variable=key, values={DAY: day, NIGHT: night})


def bind(id, prop, variable, cid="ui"):
    return op("bind", cid, id=id, property=prop, variable=variable)


def layer(id, parent="main-gui", kind="frame", **kw):
    return dict(op="create", id=id, type=kind, size=[110, 60], position=[10, 20], parent=parent, **kw)


def props(edit, key):
    return next(n["properties"] for n in edit.inspect()["layers"] if n["id"] == key)


def test_primitive_assignments_overrides_and_history(edit):
    ops = [layer("card"), layer("title", "card", "text", text="Vorher"), group(),
           var("primary", "color", "#0C0CAB", "#FDFDFD"),
           var("ink", "color", {"alias": "primary"}, {"alias": "primary"}),
           var("message", "text", "Guten Tag", "Gute Nacht"),
           var("size", "number", 16, 24.5), var("show", "boolean", True, False),
           bind("title", "TextColor3", "ink"), bind("title", "Text", "message"),
           bind("title", "TextSize", "size"), bind("title", "Visible", "show")]
    edit(*ops, dryRun=True)
    initial = edit(*ops)
    assert props(edit, "title")["Text"] == "Guten Tag"
    local = edit(op("override", id="card", mode=NIGHT))
    p = props(edit, "title")
    assert p["TextColor3"] == {"$type": "Color3", "value": "#FDFDFD"}
    assert p["TextSize"] == 24.5 and p["Visible"] is False and p["Text"] == "Gute Nacht"
    assert edit.inspect()["modeOverrides"] == {"card": {"ui": NIGHT}}
    edit(op("switch", mode=NIGHT), revision=initial["revision"], reject=True)
    edit(tool="rui_history", action="restore", revision=local["revision"], version=initial["revision"])
    assert props(edit, "title")["Visible"] is True
    edit(op("switch", mode=NIGHT), op("override", id="title", mode=DAY))
    assert props(edit, "title")["TextSize"] == 16
    edit(op("override", id="title", mode=None))
    assert props(edit, "title")["TextSize"] == 24.5


def test_cross_collection_modes_and_alias_safety(edit):
    ref = {"collection": "base", "alias": "primary"}
    edit(layer("a"), group(), group("base"), var("primary", "color", "#123456", "#EEEEEE", "base"),
         var("ink", "color", ref, ref), bind("a", "BackgroundColor3", "ink"))
    edit(op("switch", "base", mode=NIGHT))
    assert props(edit, "a")["BackgroundColor3"]["value"] == "#EEEEEE"
    edit(op("override", "base", id="a", mode=DAY))
    assert props(edit, "a")["BackgroundColor3"]["value"] == "#123456"
    edit(op("remove", "base"), reject=True)
    edit(op("removeVariable", "base", variable="primary"), reject=True)
    edit(op("removeVariable", variable="ink"), reject=True)
    edit(op("remove"), reject=True)
    edit(op("set", "base", variable="primary", mode=DAY, value={"collection": "ui", "alias": "ink"}), reject=True)
    edit(op("set", variable="ink", mode=NIGHT, value={"alias": "missing"}), reject=True)
    edit(var("a", "color", "#ffffff", {"alias": "b"}), var("b", "color", "#ffffff", {"alias": "a"}), reject=True)
    edit(var("text", "text", "a", ref), reject=True)
    edit(dict(op="collection", action="unbind", id="a", property="BackgroundColor3"),
         op("remove"), op("remove", "base"))
    assert props(edit, "a")["BackgroundColor3"]["value"] == "#123456"
    assert not edit.read().get("extensions", {}).get("swissui.canvas", {}).get("collections")


@pytest.mark.parametrize("kind,bad", [
    ("number", True), ("number", "2"), ("number", None), ("boolean", 0), ("text", []),
    ("text", True), ("color", "#fff"), ("color", {"alias": "bad", "other": "x"}), ("object", {})])
def test_type_safety_inactive_modes(edit, kind, bad):
    default = {"color": "#FFFFFF", "number": 10, "boolean": True, "text": "ok"}.get(kind)
    edit(group(), var("bad", kind, default, bad), reject=True)


def test_numeric_bounds_invalid_targets_and_explicit_edits(edit):
    edit(layer("n"), group(), var("amount", "number", 0.5, 1.1), var("title", "text", "a", "b"))
    edit(bind("n", "BackgroundTransparency", "amount"), reject=True)
    edit(bind("n", "LayoutOrder", "amount"), reject=True)
    edit(bind("n", "Visible", "amount"), reject=True)
    edit(bind("n", "Text", "title"), reject=True)
    edit(bind("n", "Name", "title"), reject=True)
    edit(op("set", variable="amount", mode=NIGHT, value=0), bind("n", "BackgroundTransparency", "amount"))
    edit(dict(op="edit", id="n", fill="#000000"), reject=True)
    edit(dict(op="edit", id="n", properties={"BackgroundTransparency": 1}), reject=True)
    edit(op("unbind", id="n", property="BackgroundTransparency"), dict(op="edit", id="n", fill="#112233"))
    assert props(edit, "n")["BackgroundTransparency"] == 0


def test_mode_management_duplicate_and_cleanup(edit):
    edit(layer("card"), layer("child", "card"), group(), var("color", "color", "#111111", "#555555"),
         bind("child", "BackgroundColor3", "color"), op("override", id="card", mode=NIGHT))
    edit(op("addMode", mode="Dämmerung", **{"from": NIGHT}), op("renameMode", mode=NIGHT, name="Dunkel"),
         op("rename", name="Design"), op("rename", variable="color", name="Fläche"),
         dict(op="duplicate", id="card", newId="sibling"))
    status = edit.inspect()
    assert status["collections"]["ui"]["name"] == "Design"
    assert status["collections"]["ui"]["variables"]["color"]["name"] == "Fläche"
    assert status["modeOverrides"]["sibling"]["ui"] == "Dunkel"
    assert status["bindings"]["sibling-child"] == status["bindings"]["child"]
    edit(op("removeMode", mode="Dunkel"), dict(op="remove", id="card"))
    assert props(edit, "sibling-child")["BackgroundColor3"]["value"] == "#111111"
    assert "child" not in edit.inspect()["bindings"]
    assert not edit.inspect().get("modeOverrides")
    edit(op("switch", mode="Dämmerung"))
    assert props(edit, "sibling-child")["BackgroundColor3"]["value"] == "#555555"
    edit(op("removeMode", mode=DAY))
    edit(op("removeMode", mode="Dämmerung"), reject=True)
    edit(op("addMode", mode="Dämmerung"), reject=True)
    edit(op("addMode", mode="  "), reject=True)


def test_locked_children_and_ancestor_modes(edit):
    edit(layer("box"), layer("child", "box"), group(), var("on", "boolean", True, False),
         bind("child", "Visible", "on"))
    edit(dict(op="edit", id="box", locked=True))
    edit(op("switch", mode=NIGHT), reject=True)
    edit(op("set", variable="on", mode=DAY, value=False), reject=True)
    edit(op("override", id="child", mode=DAY), reject=True)
    edit(op("unbind", id="child", property="Visible"), reject=True)
    edit(bind("child", "Active", "on"), reject=True)
    assert props(edit, "child")["Visible"] is True
    edit(dict(op="edit", id="box", locked=False), op("switch", mode=NIGHT))
    assert props(edit, "child")["Visible"] is False


def test_master_custom_text_and_parallel_themes(edit):
    edit(layer("panel"), layer("caption", "panel", "text", text="Start"), group(),
         var("text", "text", "Hallo", "Guten Abend"), var("ink", "color", "#111111", "#EEEEEE"),
         bind("caption", "Text", "text"), bind("caption", "TextColor3", "ink"),
         dict(op="symbol", action="define", id="panel"))
    edit(dict(op="symbol", action="insert", id="night", master="panel", parent="main-gui"),
         op("override", id="night", mode=NIGHT))
    assert props(edit, "night-caption")["Text"] == "Guten Abend"
    assert props(edit, "caption")["Text"] == "Hallo"
    edit(dict(op="edit", id="night-caption", text="Privat"))
    edit(op("set", variable="text", mode=NIGHT, value="Neu"), op("set", variable="ink", mode=NIGHT, value="#AABBCC"))
    child = props(edit, "night-caption")
    assert child["Text"] == "Privat" and child["TextColor3"]["value"] == "#AABBCC"
    edit(dict(op="symbol", action="reset", id="night"))
    assert props(edit, "night-caption")["Text"] == "Neu"


def test_nested_sources_instance_overrides_and_slot_swap(edit):
    edit(group(), var("text", "text", "Am Tag", "Bei Nacht"),
         var("alt", "text", "Hell", "Dunkel"), var("ink", "color", "#112233", "#FFEEDD"),
         layer("base", kind="text", text="A"), layer("alternate", kind="text", text="B"),
         bind("base", "Text", "text"), bind("alternate", "Text", "alt"),
         bind("base", "TextColor3", "ink"), bind("alternate", "TextColor3", "ink"),
         dict(op="symbol", action="define", id="base", name="Basis"),
         dict(op="symbol", action="define", id="alternate", name="Alternative"), layer("card"))
    edit(dict(op="symbol", action="insert", id="slot", master="base", parent="card"),
         dict(op="symbol", action="define", id="card", name="Karte"),
         dict(op="symbol", action="insert", id="second", master="card", parent="main-gui"),
         op("override", id="second", mode=NIGHT))
    assert props(edit, "second-slot")["Text"] == "Bei Nacht"
    assert props(edit, "slot")["Text"] == "Am Tag"
    edit(dict(op="edit", id="slot", text="Individuell"), op("switch", mode=NIGHT))
    assert props(edit, "second-slot")["Text"] == "Individuell"
    assert props(edit, "second-slot")["TextColor3"]["value"] == "#FFEEDD"
    edit(op("switch", mode=DAY), dict(op="symbol", id="second", action="slot", slot="slot", master="alternate"))
    assert props(edit, "second-slot")["Text"] == "Dunkel"
    assert props(edit, "slot")["Text"] == "Individuell"
    edit(op("override", id="second-slot", mode=DAY))
    assert props(edit, "second-slot")["Text"] == "Hell"
    edit(dict(op="edit", id="second-slot", text="Lokal"), op("switch", mode=NIGHT))
    assert props(edit, "second-slot")["Text"] == "Lokal"
    assert props(edit, "second-slot")["TextColor3"]["value"] == "#112233"


def test_local_bindings_override_master_and_revert(edit):
    edit(group(), layer("master", kind="text", text="A"), var("base", "text", "Tag", "Nacht"),
         var("special", "text", "Sonne", "Mond"), bind("master", "Text", "base"),
         dict(op="symbol", action="define", id="master"),
         dict(op="symbol", action="insert", id="copy", master="master", parent="main-gui"),
         bind("copy", "Text", "special"), op("override", id="copy", mode=NIGHT))
    assert props(edit, "copy")["Text"] == "Mond"
    edit(op("unbind", id="copy", property="Text"))
    assert props(edit, "copy")["Text"] == "Nacht"
    edit(dict(op="edit", id="copy", text="Eigener Titel"), op("override", id="copy", mode=None))
    edit(op("switch", mode=NIGHT))
    assert props(edit, "copy")["Text"] == "Eigener Titel"


def test_pages_have_independent_collections(edit):
    edit(group(), layer("box"), var("status", "boolean", True, False), bind("box", "Visible", "status"))
    edit(dict(op="page", action="duplicate", id="second", name="Zweite"))
    edit(op("switch", mode=NIGHT), pageId="second")
    assert props(edit, "box")["Visible"] is True
    assert edit.inspect(pageId="second")["collections"]["ui"]["active"] == NIGHT
    assert edit.inspect()["collections"]["ui"]["active"] == DAY


def test_invalid_collection_names_and_missing_modes(edit):
    edit(op("create", modes=[]), reject=True)
    edit(op("create", modes=["Tag", "Tag"]), reject=True)
    edit(op("create", "__proto__"), reject=True)
    edit(op("create", modes=[{}]), reject=True)
    edit(group(), op("variable", variable="foo", kind="number", values={DAY: 1}), reject=True)
    edit(group(), op("variable", variable="foo", kind="number", values={DAY: 1, NIGHT: 2, "X": 3}), reject=True)
    edit(group(), op("variable", variable="foo", kind="number", values={DAY: 1, NIGHT: {"alias": []}}), reject=True)
    edit(group(), op("switch", mode="X"), reject=True)
    edit(group(), op("unknown"), reject=True)


def test_legacy_palette_and_style_rule_are_preserved(edit):
    edit(layer("box", tags=["SwissUI_BackgroundColor3_old"]),
         dict(op="sheet", value=dict(id="colors", name="Farben", role="tokens")),
         dict(op="token", sheet="colors", key="Mint", value={"$type": "Color3", "value": "#11EEBB"}),
         dict(op="sheet", value=dict(id="design", name="Design", role="design", derives=[{"stylesheet":"colors"}])),
         dict(op="edit", id="main-gui", styleLink="design"),
         dict(op="rule", sheet="design", value=dict(id="existing", selector=".SwissUI_BackgroundColor3_old",
             properties={"BackgroundColor3":{"$token":"Mint"}})))
    saved = edit.read()["stylesheets"]
    edit(group(), var("Mint", "color", "#112233", "#EEEEEE"), bind("box", "BackgroundColor3", "Mint"))
    edit(op("switch", mode=NIGHT))
    assert props(edit, "box")["BackgroundColor3"]["value"] == "#EEEEEE"
    edit(op("unbind", id="box", property="BackgroundColor3"),
         dict(op="edit", id="box", properties={"BackgroundColor3": None}))
    assert edit.read()["stylesheets"] == saved
