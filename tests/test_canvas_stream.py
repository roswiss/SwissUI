"""Regressions for the pre-commit MCP / viewer handshake."""
from concurrent.futures import ThreadPoolExecutor
import json
import time
import pytest
from test_canvas_activity import edit, frame, canvas, core
import canvas_stream


def test_complete_large_menu_plan():
    """Last submenu must still be visible after more than 120 placements."""
    plan = canvas_stream.Plan()
    doc = {"root": {"id": "main", "className": "ScreenGui", "children": []}}
    for index in range(500):
        key = "item-" + str(index)
        doc["root"]["children"].append({"id": key, "className": "Frame", "properties": {}})
        plan.append(doc, {"op": "create", "id": key})
    plan.arrange()
    assert len(plan.steps) == 500
    assert plan.steps[-1]["id"] == "item-499"


def watch(edit):
    folder=canvas_stream.room(edit.path,"main")
    folder.mkdir(exist_ok=True, parents=True)
    (folder/"watch").touch()
    return folder


def wait_draft(folder):
    end=time.monotonic()+2
    while time.monotonic()<end:
        for f in folder.glob("*.json"):
            data=json.loads(f.read_bytes())
            f.with_suffix(".seen").touch()
            return f,data
        time.sleep(.015)
    pytest.fail("Draft missing")


def test_gesture_before_save(edit):
    folder=watch(edit)
    with ThreadPoolExecutor() as pool:
        future=pool.submit(edit,frame("box",fill="#FF5533"),frame("sub","box"),
                           dict(op="edit",id="box",fill="#CCCCCC"),
                           agent="Layout",cursorColor="#1234AB",revision=edit.initial)
        file,data=wait_draft(folder)
        assert data["color"]=="#1234AB" and data["thread"]=="Layout"
        assert [s["id"] for s in data["steps"]]==["box","sub","box"]
        assert data["steps"][0]["node"]["children"]==[]
        assert data["steps"][0]["node"]["properties"]["BackgroundColor3"]["value"]=="#FF5533"
        assert canvas.digest(edit.path.read_bytes())==edit.initial
        assert not future.done()
        file.with_suffix(".done").touch()
        result=future.result(5)
    assert not file.exists()
    assert result["live"]=={"shown":True,"completed":True,"steps":3}
    assert edit.web()["activity"][-1]["gesture"]==data["key"]
    assert edit.web()["revision"]==result["revision"]!=edit.initial


def test_another_writer_while_drawing(edit):
    folder=watch(edit)
    with ThreadPoolExecutor() as pool:
        future=pool.submit(edit,frame("card"),revision=edit.initial,merge=True)
        file,data=wait_draft(folder)
        try:
            other=edit(frame("left"),revision=edit.initial,merge=True,animate=False)
        finally:
            file.with_suffix(".done").touch()
        result=future.result(5)
    assert result["previous"]==other["revision"]
    assert {n["id"] for n in edit.web()["document"]["root"]["children"]}=={"left","card"}


def test_conflict_during_gesture(edit):
    folder=watch(edit)
    with ThreadPoolExecutor() as pool:
        future=pool.submit(edit,frame("same"),revision=edit.initial,merge=True)
        file,data=wait_draft(folder)
        try:
            other=edit(frame("same",fill="#224488"),animate=False)
        finally:
            file.with_suffix(".done").touch()
        with pytest.raises(core.RuiError):
            future.result(5)
    assert not file.exists() and edit.web()["revision"]==other["revision"]
    assert len(edit.web()["activity"])==1


def test_no_phantom_gestures(edit):
    assert "live" not in edit(frame("initial"))
    folder=watch(edit)
    assert "live" not in edit(frame("dry"),dryRun=True)
    assert "live" not in edit(frame("manual"),animate=False)
    assert "live" not in edit(dict(op="page",action="create",id="next",name="Andere"))
    assert "live" not in edit(frame("different"),pageId="next")
    assert "live" not in edit(frame("bad",properties={"Invalid123":True}))
    assert not list(folder.glob("*.json"))


def test_instance_depth_and_colour_are_ready_before_drag(edit):
    edit(frame("base", z=3, fill="#FF6633"), frame("child", "base"),
         dict(op="symbol", action="define", id="base", name="Kreis"),animate=False)
    folder=watch(edit)
    with ThreadPoolExecutor() as pool:
        future=pool.submit(edit,
            dict(op="symbol",action="insert",master="base",parent="main-gui",id="front"),
            dict(op="edit",id="front",fill="#55AAEE",z=8),
            dict(op="symbol",action="insert",master="base",parent="main-gui",id="back",z=1,fill="#123456"),
            dict(op="order",id="front",index=0))
        file,data=wait_draft(folder)
        file.with_suffix(".done").touch()
        assert future.result(5)["live"]["completed"]
    front,back=data["steps"]
    assert data["orders"]["main-gui"]==["front","base","back"]
    saved={n["id"]:n for n in edit.web()["document"]["root"]["children"]}
    for step,z,fill in [(front,8,"#55AAEE"),(back,1,"#123456")]:
        assert step["action"]=="insert" and step["role"]=="instance"
        assert step["node"]["children"]
        props=step["node"]["properties"]
        assert props["ZIndex"]==z and props["BackgroundColor3"]["value"]==fill
        assert props==saved[step["id"]]["properties"]


def test_later_depth_change_does_not_reveal_future_content(edit):
    folder=watch(edit)
    with ThreadPoolExecutor() as pool:
        future=pool.submit(edit,frame("front",z=1,fill="#123456"),frame("back",z=3),
                           dict(op="edit",id="front",z=8,fill="#ABABAB"))
        file,data=wait_draft(folder)
        file.with_suffix(".done").touch()
        assert future.result(5)["ok"]
    first,_,last=data["steps"]
    assert first["node"]["properties"]["ZIndex"]==last["node"]["properties"]["ZIndex"]==8
    assert first["node"]["properties"]["BackgroundColor3"]["value"]=="#123456"


def test_live_context_contains_late_layout_rules_and_route_before_placement(edit):
    folder=watch(edit)
    route={"$state":"route","map":{"cases":[{"when":"settings","value":True}],"default":False}}
    sheet=dict(id="design",name="Design",role="design",rules=[
        dict(id="large",selector=".Row",properties={"Position":canvas.dim([20,100])},priority=1)])
    with ThreadPoolExecutor() as pool:
        future=pool.submit(edit,
            dict(op="state",id="route",value={"type":"string","default":"home","source":"local"}),
            dict(op="edit",id="main-gui",styleLink="design"),
            frame("options",properties={"Visible":route}),frame("button","options",tags=["Row"]),
            dict(op="sheet",value=sheet))
        file,data=wait_draft(folder)
        file.with_suffix(".done").touch()
        assert future.result(5)["ok"]
    assert [step["id"] for step in data["steps"]]==["options","button"]
    assert data["context"]["stylesheets"]==[sheet]
    assert data["context"]["links"]=={"main-gui":"design"}
    assert data["context"]["state"]["variables"]["route"]["default"]=="home"
    assert "actions" not in data["context"]
