"""Components and slot overrides through the same MCP entry point as production."""
import json
import sys
from pathlib import Path

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_core as core
import rui_mcp
import rui_canvas as canvas
import canvas_slots


@pytest.fixture
def edit(tmp_path, monkeypatch):
    path = tmp_path / "slots.json"
    path.write_bytes((AI / "templates" / "canvas.json").read_bytes())
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "live", lambda *a, **kw: None)
    session = rui_mcp.Session()

    def run(*ops, error=False):
        before = path.read_bytes()
        method = "rui_canvas" if ops else "rui_inspect"
        args = {"path": str(path), **({"ops": list(ops)} if ops else {"properties": True})}
        result = session.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": method, "arguments": args}})["result"]
        text = result["content"][0]["text"]
        assert result["isError"] is error, text[:600]
        if error:
            assert before == path.read_bytes()
            assert "Traceback" not in text
            return text
        return json.loads(text)

    run.doc = lambda: json.loads(path.read_bytes())
    run.props = lambda key: canvas.locate(run.doc(), key)[0]["properties"]
    run.table = lambda field: canvas.canvas_meta(run.doc(), field)
    return run


def create(key, parent="main-gui", kind="frame", **fields):
    return {"op": "create", "type": kind, "id": key, "parent": parent,
            "size": [120, 50], "position": [0, 0], **fields}


def symbol(action, key, **fields):
    return dict(op="symbol", action=action, id=key, **fields)


def insert(key, master, parent="main-gui", **fields):
    return symbol("insert", key, master=master, parent=parent, **fields)


def change(key, **fields):
    return dict(op="edit", id=key, **fields)


def design(edit):
    # Create the dependents before the dependencies to exercise graph ordering.
    ops = []
    for key in ("coin", "bolt"):
        ops += [create(key), create(key+"-text", key, "text", name="Label", text=key),
                symbol("define", key)]
    edit(*ops, create("badge"), symbol("define", "badge"), create("card"),
         symbol("define", "card"), insert("a", "card"), insert("b", "card"),
         insert("tag", "badge", "card", name="Status"),
         insert("icon", "bolt", "badge", position=[8, 10], name="Symbol"))


def test_dependent_updates_on_all_levels_and_slot_metadata(edit):
    design(edit)
    edit(change("bolt-text", text="Global"))
    for prefix in ("", "icon-", "tag-icon-", "a-tag-icon-", "b-tag-icon-"):
        assert edit.props(prefix+"bolt-text")["Text"] == "Global"
    ref = edit()["instances"]["b"]
    assert ref["availableSlots"]["tag/icon"] == {
        "node": "b-tag-icon", "name": "Symbol", "master": "bolt", "defaultMaster": "bolt"}
    assert ref["map"]["tag/icon/bolt-text"] == "b-tag-icon-bolt-text"
    assert ref["sources"]["b-tag-icon-bolt-text"] == "tag-icon-bolt-text"
    edit(change("icon-bolt-text", text="Lokal"), change("bolt-text", text="Neu"))
    assert edit.props("b-tag-icon-bolt-text")["Text"] == "Lokal"
    assert edit.props("bolt-text")["Text"] == "Neu"
    edit(symbol("reset", "icon"))
    assert edit.props("b-tag-icon-bolt-text")["Text"] == "Neu"


def test_nested_slot_swap_and_resets_preserve_sibling_overrides(edit):
    design(edit)
    edit(change("b", fill="#123456"), change("b-tag-icon-bolt-text", text="Lokal"))
    edit(symbol("slot", "b", slot="tag/icon", master="coin"))
    assert edit.props("b-tag-icon")["Position"]["value"] == [0, 8, 0, 10]
    assert edit.props("b-tag-icon-coin-text")["Text"] == "Lokal"
    assert edit.props("a-tag-icon-bolt-text")["Text"] == "bolt"
    assert edit()["instances"]["b"]["sources"]["b-tag-icon"] == "coin"
    edit(change("coin-text", text="Neu"), symbol("reset", "b", target="b-tag-icon-coin-text"))
    assert edit.props("b-tag-icon-coin-text")["Text"] == "Neu"
    assert edit()["instances"]["b"]["slots"] == {"tag/icon": "coin"}
    edit(change("b-tag-icon-coin-text", text="Weg"), symbol("reset", "b", slot="tag"))
    assert edit.props("b-tag-icon-bolt-text")["Text"] == "bolt"
    assert edit.props("b")["BackgroundColor3"]["value"] == "#123456"
    assert edit()["instances"]["b"]["slots"] == {}
    edit(symbol("reset", "b"))
    assert edit()["instances"]["b"]["overrides"] == {}


def test_repeated_slot_same_master_and_rich_text_are_independent(edit):
    design(edit)
    edit(insert("side", "badge", "card"),
         symbol("slot", "b", slot="tag/icon", master="coin"),
         symbol("slot", "b", slot="side/icon", master="coin"))
    edit(dict(op="richText", id="b-tag-icon-coin-text", ranges=[dict(start=0, end=2, bold=True)]))
    edit(change("coin-text", text="Neu"))
    assert edit.props("b-side-icon-coin-text")["Text"] == "Neu"
    assert edit.props("b-tag-icon-coin-text")["RichText"] is True
    edit(symbol("slot", "b", slot="tag/icon", master=None))
    assert edit.props("b-tag-icon-bolt-text")["Text"] == "bolt"
    assert edit.props("b-side-icon-coin-text")["Text"] == "Neu"
    assert edit()["instances"]["b"]["slots"] == {"side/icon": "coin"}


def test_guides_and_paint_modifiers_follow_master(edit):
    design(edit)
    edit(dict(op="guides", id="bolt", grids=[{"type": "columns", "count": 4}]),
         change("bolt", gradient={"type": "radial", "stops": [
             {"at": 0, "color": "#001122"}, {"at": 1, "color": "#112233"}]}))
    for field in ("paints", "guides"):
        assert edit.table(field)["b-tag-icon"] == edit.table(field)["bolt"]
    edit(change("b-tag-icon", fill="#FFFFFF"))
    assert "b-tag-icon" not in edit.table("paints")
    keys = edit()["instances"]["b"]["map"]
    assert all(not value.endswith("-gradient") for value in keys.values())
    edit(symbol("reset", "b", target="b-tag-icon"))
    assert edit.table("paints")["b-tag-icon"] == edit.table("paints")["bolt"]
    edit(symbol("slot", "b", slot="tag/icon", master="coin"))
    for field in ("paints", "guides"):
        assert "b-tag-icon" not in edit.table(field)
        assert "a-tag-icon" in edit.table(field)


def test_button_transition_inherits_local_event_and_reset(edit):
    center = [0.5, -60, 0.5, -25]
    edit(create("tap", kind="button", text="Los", position=center), symbol("define", "tap"),
         create("panel", position=center), symbol("define", "panel"),
         insert("primary", "tap", "panel"), insert("copy", "panel", position=center))
    edit(dict(op="transition", id="tap", kind="fade"),
         dict(op="transition", id="copy-primary", kind="scale"))
    edit(dict(op="transition", id="tap", kind="slideUp"),
         dict(op="transition", id="tap", event="MouseEnter", kind="slideDown"))
    events = edit.table("transitions")["copy-primary"]
    assert events["Activated"]["kind"] == "scale" and events["MouseEnter"]["kind"] == "slideDown"
    edit(dict(op="transition", id="copy-primary", kind="none"))
    assert "Activated" not in edit.table("transitions")["copy-primary"]
    edit(symbol("reset", "copy", target="copy-primary"))
    assert edit.table("transitions")["copy-primary"] == edit.table("transitions")["tap"]


def test_reject_cycles_bad_slots_and_structural_edits_atomically(edit):
    design(edit)
    for op in [insert("loop", "card", "bolt"), insert("loop", "card", "card"),
               insert("child", "bolt", "a-tag"), insert("a", "coin"),
               symbol("slot", "a", slot="tag", master="card"),
               symbol("slot", "a", slot="tag/icon", master="badge"),
               symbol("slot", "a", slot="tag/icon", master="missing"),
               symbol("slot", "a", slot="bad", master=None),
               symbol("reset", "a", target="b-tag"),
               symbol("reset", "a", slot="tag", target="a"),
               symbol("define", "a-tag"), dict(op="remove", id="a-tag")]:
        edit(change("coin-text", text="Abbruch"), op, error=True)


def test_detach_and_delete_protection(edit):
    design(edit)
    edit(symbol("slot", "a", slot="tag/icon", master="coin"))
    edit(symbol("detach", "coin"), error=True)
    edit(dict(op="remove", id="coin"), error=True)
    edit(symbol("detach", "a"), symbol("detach", "coin"), change("coin-text", text="Neu"))
    assert "a" not in edit()["instances"]
    assert edit.props("a-tag-icon-coin-text")["Text"] == "coin"


def test_id_collision_and_size_limits_never_replace_data(edit, monkeypatch):
    edit(create("box"), create("label", "box"), symbol("define", "box"), create("copy-label"))
    edit(insert("copy", "box"), error=True)
    edit(insert("not_legal", "box"), error=True)
    long_id = "x" * 64
    edit(insert(long_id, "box"))
    key = edit()["instances"][long_id]["map"]["label"]
    assert len(key) <= 64 and key != long_id
    edit(change("label", fill="#223344"))
    assert edit()["instances"][long_id]["map"]["label"] == key
    monkeypatch.setattr(canvas_slots, "MAX_NODES", 1)
    edit(insert("new", "box"), error=True)
    monkeypatch.setattr(canvas_slots, "MAX_NODES", 2)
    monkeypatch.setattr(canvas_slots, "MAX_TOTAL", 3)
    edit(insert("new", "box"), error=True)


def test_links_and_locks(edit, monkeypatch):
    design(edit)
    edit(change("a-tag", locked=True))
    edit(change("bolt-text", text="Neu"))
    assert edit.props("a-tag-icon-bolt-text")["Text"] == "bolt"
    assert edit.props("b-tag-icon-bolt-text")["Text"] == "Neu"
    edit(symbol("slot", "a", slot="tag/icon", master="coin"), error=True)
    edit(change("a-tag", locked=False))
    assert edit.props("a-tag-icon-bolt-text")["Text"] == "Neu"
    monkeypatch.setattr(canvas_slots, "MAX_LINKS", 2)
    edit(insert("third", "card"), error=True)


def test_local_guide_and_stack_overrides_only_own_supplied_fields(edit):
    design(edit)
    edit(dict(op="guides", id="b-tag-icon", lines=[{"axis": "x", "at": 23}]),
         dict(op="paintStack", id="b-tag-icon", opacity=.7))
    edit(dict(op="guides", id="bolt", grids=[{"size": 12}]),
         dict(op="paintStack", id="bolt", opacity=.3, fills=[{"type": "solid", "color": "#ABCDEF"}]))
    stack = edit.table("stacks")
    guides = edit.table("guides")
    assert stack["b-tag-icon"]["opacity"] == .7 and stack["a-tag-icon"]["opacity"] == .3
    assert stack["b-tag-icon"]["fills"] == stack["bolt"]["fills"]
    assert guides["b-tag-icon"]["lines"][0]["at"] == 23
    assert guides["b-tag-icon"]["grids"] == guides["bolt"]["grids"]
    edit(symbol("reset", "b", target="b-tag-icon"))
    assert edit.table("stacks")["b-tag-icon"] == stack["bolt"]
    assert edit.table("guides")["b-tag-icon"] == guides["bolt"]


def test_link_and_transition_overrides_are_independent(edit):
    center = [0.5, -60, 0.5, -25]
    edit(create("tap", kind="button", text="Los", position=center), symbol("define", "tap"),
         insert("instance", "tap", position=center),
         dict(op="state", id="open", value={"type": "boolean", "source": "local", "default": True}),
         dict(op="action", value={"id": "toggle", "kind": "toggleState", "variable": "open"}),
         dict(op="link", id="instance", actions=["toggle"]))
    edit(dict(op="transition", id="tap", kind="smart"),
         dict(op="link", id="tap", event="MouseEnter", actions=["toggle"]))
    events = canvas.locate(edit.doc(), "instance")[0]["events"]
    assert events == {"Activated": ["toggle"], "MouseEnter": ["toggle"]}
    assert edit.table("transitions")["instance"]["Activated"]["kind"] == "smart"
    edit(symbol("reset", "instance"))
    assert canvas.locate(edit.doc(), "instance")[0]["events"] == {"MouseEnter": ["toggle"]}


def test_internal_refs_resolve_to_the_correct_occurrence(edit):
    design(edit)
    edit(insert("side", "badge", "card"),
         symbol("slot", "b", slot="tag/icon", master="coin"),
         symbol("slot", "b", slot="side/icon", master="coin"))
    edit(change("coin", properties={"NextSelectionDown": {"$type": "Ref", "node": "coin-text"}}))
    for key in ("b-side-icon", "b-tag-icon"):
        assert edit.props(key)["NextSelectionDown"]["node"] == key+"-coin-text"


def test_deleted_layer_never_redirects_local_edits_by_name(edit):
    edit(create("box"), create("one", "box", "text", name="Caption", text="A"),
         create("two", "box", "text", name="Caption", text="B"),
         symbol("define", "box"), insert("copy", "box"))
    edit(change("copy-one", text="Lokal"))
    edit(dict(op="remove", id="one"))
    assert edit.props("copy-two")["Text"] == "B"
    assert edit()["instances"]["copy"]["overrides"] == {}


def test_outer_variant_change_moves_named_slot_and_nested_overrides(edit):
    design(edit)
    edit(create("compact"), symbol("define", "compact", name="Card", variant="Klein"),
         insert("small-tag", "badge", "compact", name="Status"))
    edit(symbol("slot", "b", slot="tag/icon", master="coin"),
         change("b-tag-icon-coin-text", text="Spezial"))
    edit(symbol("swap", "b", master="compact"))
    ref = edit()["instances"]["b"]
    assert ref["slots"] == {"small-tag/icon": "coin"}
    assert edit.props("b-small-tag-icon-coin-text")["Text"] == "Spezial"
    edit(symbol("swap", "b", master="card"))
    assert edit.props("b-tag-icon-coin-text")["Text"] == "Spezial"
    assert edit.props("a-tag-icon-bolt-text")["Text"] == "bolt"


def test_move_resize_and_explicit_modifier_survive_new_master_content(edit):
    design(edit)
    edit(dict(op="move", id="b-tag-icon", dx=11, dy=13),
         dict(op="resize", id="b-tag-icon", size=[48, 50]))
    edit(change("bolt", size=[80, 90]))
    assert edit.props("b-tag-icon")["Position"]["value"] == [0, 19, 0, 23]
    assert edit.props("b-tag-icon")["Size"]["value"] == [0, 48, 0, 50]
    assert edit.props("a-tag-icon")["Size"]["value"] == [0, 80, 0, 90]
    edit(symbol("reset", "b", target="b-tag-icon"))
    assert edit.props("b-tag-icon")["Position"]["value"] == [0, 8, 0, 10]
    long_id = "a" * 64
    edit(insert(long_id, "coin"), change(long_id, radius=6))
    node = canvas.locate(edit.doc(), long_id)[0]
    corners = [c for c in node["children"] if c["className"] == "UICorner"]
    assert len(corners) == 1 and len(corners[0]["id"]) <= 64
