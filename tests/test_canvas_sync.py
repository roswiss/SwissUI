"""Round-trip the public MCP interface against isolated projects."""
import json
import pytest
from test_canvas_fig import project, rui_mcp, binary, core


def fig(key, kind="TEXT", **values):
    return dict(id=key, name="Node "+key, type=kind, absoluteBoundingBox=dict(x=4, y=8, width=100, height=40), **values)


@pytest.fixture
def run(project):
    session = rui_mcp.Session()

    def call(node=None, **opts):
        if isinstance(node, list):
            return session.call("rui_canvas", {"path":str(project), "ops":node})[0]
        method = "rui_fig_file" if "file" in opts else "rui_figma_import"
        if node is not None:
            opts["node"] = node
        return session.call(method, dict(path=str(project), parent="main-gui", **opts))[0]
    return call


def test_reimport_keeps_stable_ids_and_local_position(project, run):
    label = fig("2:1", characters="Start")
    tree = fig("1:1","FRAME",children=[label])
    first = run(tree, prefix="karte")
    assert first["sync"]["root"] == "karte-1"
    again = run(tree, updateId="karte-1")
    assert not again["written"]
    run([dict(op="edit", id="karte-1", position=[51,73]), dict(op="edit", id="karte-2", text="Lokal")])
    tree["children"].insert(0, fig("2:2", characters="Eins"))
    label["style"]={"fontSize":23}
    second = run(tree, updateId="karte-1")
    assert second["mapping"]["2:1"] == "karte-2"
    assert second["sync"]["created"] == ["2:2"] and not second["sync"]["conflicts"]
    frame = json.loads(project.read_bytes())["root"]["children"][0]
    assert frame["properties"]["Position"]["value"] == [0,51,0,73]
    props = next(n for n in frame["children"] if n["id"]=="karte-2")["properties"]
    assert props["Text"]=="Lokal" and props["TextSize"]==23 and props["ZIndex"]==2
    assert not run(tree, updateId="karte-1")["written"]


@pytest.mark.parametrize("decision,expected", [("local","Piste"),("source","Loipe")])
def test_divergent_fields_require_explicit_decision(project,run,decision,expected):
    label = fig("2:1", characters="Tal")
    run(label)
    run([dict(op="edit", id="fig-1", text="Piste")])
    before=project.read_bytes()
    label.update(characters="Loipe")
    conflict, = run(label, updateId="fig-1", dryRun=True)["sync"]["conflicts"]
    assert conflict["field"]=="Text"
    with pytest.raises(core.RuiError, match="Konflikt"):
        run(label,updateId="fig-1")
    assert project.read_bytes()==before
    run(label,updateId="fig-1",decisions={conflict["key"]:decision})
    assert json.loads(project.read_bytes())["root"]["children"][0]["properties"]["Text"]==expected
    assert not run(label,updateId="fig-1")["written"]


def test_delete_only_untouched_and_preserve_bound_or_locked(project,run):
    tree = fig("1:1","FRAME",children=[fig(str(i),characters="A") for i in range(4)])
    run(tree)
    run([dict(op="edit",id="fig-3",text="Bleibt"), dict(op="edit",id="fig-4",locked=True),
         dict(op="paintStack",id="fig-5",adjustments=[{"type":"invert"}])])
    tree["children"][2]["characters"]="B"
    result=run(tree,updateId="fig-1")
    assert any(x["field"]=="Text" and x["source"]=="2" for x in result["sync"]["kept"])
    tree["children"]=[]
    result=run(tree,updateId="fig-1")
    assert result["sync"]["removed"]==["0"]
    assert {x["source"] for x in result["sync"]["kept"]}=={"1","2","3"}


def test_binary_refresh_preserves_local_adjustments(project,run):
    file=project.with_suffix(".fig")
    file.write_bytes(binary())
    run(file=str(file),prefix="fig")
    run([dict(op="paintStack",id="fig-1",adjustments=[{"type":"grayscale"}])])
    file.write_bytes(binary(stacked=True))
    report=run(file=str(file),updateId="fig-1")["sync"]
    assert not report["conflicts"]
    stack=json.loads(project.read_bytes())["extensions"]["swissui.canvas"]["stacks"]["fig-1"]
    assert stack["adjustments"][0]["type"]=="grayscale" and stack["effects"]


def test_unrelated_frame_or_injected_step_is_rejected(project,run):
    run(fig("1:2"))
    before=project.read_bytes()
    with pytest.raises(core.RuiError, match="Anderer"):
        run(fig("1:3"), updateId="fig-1")
    with pytest.raises(core.RuiError):
        run([dict(op="figSync", mapping={"1:2":"foo"},steps=[dict(op="remove",id="foo",parent="main-gui")])])
    assert project.read_bytes()==before
