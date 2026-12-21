"""Page, component, collaboration and prototype regressions at the MCP boundary."""
import sys
from pathlib import Path
import json
import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0,str(AI))
import rui_mcp
import rui_core as core


@pytest.fixture
def edit(tmp_path,monkeypatch):
    p=tmp_path/"design.json"
    p.write_bytes((AI/"templates"/"canvas.json").read_bytes())
    monkeypatch.setattr(core,"approved_projects",lambda:[str(tmp_path)])
    monkeypatch.setattr(core,"OUT_DIR",str(tmp_path/"out"))
    monkeypatch.setattr(core,"live",lambda *a,**kw:None)
    session=rui_mcp.Session()
    def invoke(*ops,tool="rui_canvas",error=False,**kw):
        if ops:
            kw.update(ops=list(ops))
        r=session.handle({"jsonrpc":"2.0","id":1,"method":"tools/call",
             "params":{"name":tool,"arguments":{"path":str(p),**kw}}})["result"]
        text=r["content"][0]["text"]
        assert r["isError"] is error,text[:500]
        if error:
            assert "Traceback" not in text
            return text
        result=json.loads(text)
        assert result.get("ok",True),result
        return result
    invoke.path=p
    invoke.inspect=lambda **kw: invoke(tool="rui_inspect",properties=True,**kw)
    return invoke


def frame(k,parent="main-gui",**kw):
    return dict(op="create",id=k,type="frame",parent=parent,position=[50,50],size=[120,50],**kw)


def props(edit,k,**kw):
    return next(n["properties"] for n in edit.inspect(**kw)["layers"] if n["id"]==k)


def test_pages_keep_identical_layer_ids_isolated(edit):
    edit(frame("a",fill="#111111"))
    edit(dict(op="page",action="create",id="poster",name="Poster"))
    edit(frame("a",fill="#223344"),pageId="poster")
    assert props(edit,"a")["BackgroundColor3"]["value"]=="#111111"
    assert props(edit,"a",pageId="poster")["BackgroundColor3"]["value"]=="#223344"
    assert len(edit.inspect()["pages"])==2
    assert edit(tool="rui_read",pageId="poster")["document"]["meta"]["name"]=="Poster"


def test_duplicate_and_restore_pages(edit):
    edit(frame("widget"))
    duplicate=edit({"op":"page","action":"duplicate","id":"copy","name":"Kopie"})
    edit({"op":"page","action":"order","id":"copy","index":0})
    edit({"op":"page","action":"rename","id":"copy","name":"Neu"})
    assert edit.inspect()["pages"][0]=={"id":"copy","name":"Neu"}
    edit(dict(op="move",id="widget",dx=9),pageId="copy")
    assert props(edit,"widget")["Position"]["value"][1]==50
    assert props(edit,"widget",pageId="copy")["Position"]["value"][1]==59
    gone=edit({"op":"page","action":"remove","id":"copy"},pageId="copy")
    assert gone["pageId"]=="main"
    edit(tool="rui_history",action="restore",version=duplicate["revision"],revision=gone["revision"])
    assert props(edit,"widget",pageId="copy")["Position"]["value"][1]==50


def test_pages_are_atomic(edit):
    before=edit.path.read_bytes()
    edit({"op":"page","action":"create","id":"main","name":"Oops"},error=True)
    edit({"op":"page","action":"create","id":"other","name":"Neu"},frame("a"),error=True)
    edit(frame("a"),pageId="../bad",error=True)
    edit({"op":"page","action":"remove","id":"main"},error=True)
    edit({"op":"page","action":"create","id":"copy","name":"Copie"},dryRun=True)
    assert before==edit.path.read_bytes()


def test_comments_reply_and_reopen(edit):
    edit(frame("a"))
    add=edit(dict(op="comment",action="add",id="note",text="Review",target="a",author="Design"))
    edit(dict(op="comment",action="resolve",id="note"))
    edit(dict(op="comment",action="reply",id="note",text="Done",author="MCP"),revision=add["revision"],merge=True)
    comment=edit.inspect()["comments"]["note"]
    assert not comment["resolved"] and comment["messages"][1]["author"]=="MCP"
    edit(dict(op="comment",action="reply",id="note",text=""),error=True)


def test_concurrent_different_ids_and_rejected_same_id(edit):
    start=edit(frame("a"),frame("b"))["revision"]
    a=edit(dict(op="move",id="a",dx=13),revision=start)
    b=edit(dict(op="move",id="b",dy=7),revision=start,merge=True)
    assert b["previous"]==a["revision"]
    assert props(edit,"b")["Position"]["value"][3]==57
    assert props(edit,"a")["Position"]["value"][1]==63
    edit(dict(op="move",id="a",dx=10),revision=start,merge=True,error=True)
    assert edit.inspect()["revision"]==b["revision"]


def test_changed_ancestor_rejects_merge(edit):
    start=edit(frame("a"),frame("b","a"))["revision"]
    edit(dict(op="move",id="a",dx=13))
    edit(dict(op="move",id="b",dy=7),revision=start,merge=True,error=True)


def test_animations_persist_and_validate(edit):
    edit({**frame("btn"),"type":"button","text":"Next","position":[0.5,-60,0.5,-25]})
    for kind in ("fade","slideLeft","slideUp","slideDown","slideRight","smart","scale"):
        edit(dict(op="transition",id="btn",kind=kind,easing="spring",duration=590))
        assert edit.inspect(ids=["btn"])["layers"][0]["transitions"]["Activated"]["kind"]==kind
    edit(dict(op="transition",id="btn",duration=-1),error=True)
    edit(dict(op="transition",id="btn",kind="script"),error=True)
    edit(dict(op="transition",id="btn",kind="none"))
    assert "transitions" not in edit.inspect(ids=["btn"])["layers"][0]


def test_master_propagates_with_instance_overrides_and_swap(edit):
    for i,color in enumerate(("#112233","#556677")):
        k="label"+str(i)
        edit(frame(k,fill=color),{**frame(k+"-node",k),"type":"text","text":"A","name":"Caption"},
             dict(op="symbol",action="define",id=k,name="Button",variant="V"+str(i)))
    edit(dict(op="symbol",action="insert",id="example",master="label0",parent="main-gui",position=[93,201]))
    edit(dict(op="edit",id="example-label0-node",text="Special"))
    edit(dict(op="edit",id="label0",fill="#336699"),dict(op="edit",id="label0-node",text="B"))
    assert props(edit,"example")["BackgroundColor3"]["value"]=="#336699"
    assert props(edit,"example-label0-node")["Text"]=="Special"
    edit(dict(op="symbol",action="swap",id="example",master="label1"))
    assert props(edit,"example-label1-node")["Text"]=="Special"
    assert props(edit,"example")["Position"]["value"]==[0,93,0,201]
    edit(dict(op="symbol",action="reset",id="example"))
    assert props(edit,"example-label1-node")["Text"]=="A"
    edit(dict(op="remove",id="label1"),error=True)
    edit(dict(op="symbol",action="detach",id="example"),dict(op="remove",id="label1"))
    assert props(edit,"example-label1-node")["Text"]=="A"


def test_recursive_component_rejected(edit):
    edit(frame("master"),dict(op="symbol",action="define",id="master"))
    before=edit.path.read_bytes()
    edit(dict(op="symbol",action="insert",id="copy",master="master",parent="master"),error=True)
    assert edit.path.read_bytes()==before


def test_rich_text_instance_keeps_local_format(edit):
    edit({**frame("heading"),"type":"text","text":"Titel"},
         dict(op="symbol",action="define",id="heading"))
    edit(dict(op="symbol",action="insert",id="copy",master="heading",parent="main-gui"))
    edit(dict(op="richText",id="copy",ranges=[dict(start=0,end=3,bold=True)]))
    edit(dict(op="edit",id="heading",text="Neuer Titel"))
    assert props(edit,"copy")["RichText"] is True
    assert props(edit,"copy")["Text"]=="<b>Tit</b>el"
    edit(dict(op="symbol",id="copy",action="reset"))
    assert props(edit,"copy")["Text"]=="Neuer Titel"


def test_border_alignment_and_opacity(edit):
    edit(frame("card",stroke={"width":1.25,"color":"#445566","position":"Center","opacity":.75}))
    line=props(edit,"card-stroke")
    assert line["BorderStrokePosition"]["value"]=="Center"
    assert line["Transparency"]==.25
    assert line["Thickness"]==1.25
    edit(dict(op="edit",id="card",stroke={"position":"Wrong","color":"#FFFFFF"}),error=True)
    edit(dict(op="edit",id="card",stroke={"opacity":2,"color":"#FFFFFF"}),error=True)
