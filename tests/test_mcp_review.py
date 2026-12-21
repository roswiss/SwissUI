"""Über den MCP-Einstieg testen, ohne Nutzerdokumente oder deren Versionsstände zu berühren."""
from copy import deepcopy
import json
from pathlib import Path
import sys

from PIL import Image
import pytest

AI=Path(__file__).resolve().parents[1]/"ai"
sys.path.insert(0,str(AI))
import rui_canvas as c
import rui_mcp
import rui_core as core
import rui_review as review


@pytest.fixture
def api(tmp_path,monkeypatch):
    out=tmp_path/"out"
    out.mkdir()
    target=out/"fixture.json"
    target.write_bytes((AI/"templates"/"canvas.json").read_bytes())
    monkeypatch.setattr(core,"OUT_DIR",str(out))
    monkeypatch.setattr(core,"approved_projects",lambda:[str(tmp_path)])
    monkeypatch.setattr(core,"live",lambda *a,**k:None)
    session=rui_mcp.Session()
    def call(tool,fail=False,**args):
        if tool not in ("evidence","reconstruct"):
            args.setdefault("path",str(target))
        r=session.handle({"jsonrpc":"2.0","id":1,"method":"tools/call",
                          "params":{"name":"rui_"+tool,"arguments":args}})["result"]
        msg=r["content"][0]["text"]
        assert r["isError"] is fail and "Traceback" not in msg,msg[:500]
        call.media=r["content"][1:]
        return msg if fail else json.loads(msg)
    call.path=target
    return call


def create(api,size=(100,26)):
    init=api("canvas",animate=False,ops=[
        {"op":"menu","id":"main-gui","enabled":True},
        {"op":"create","id":"button","parent":"main-gui","type":"button","text":"Test",
         "size":list(size),"position":[34,112],"fill":"#042149","ink":"#ffffff"}])
    assert init["ok"]
    return init["revision"]


def measured(path,devices,*args,**kwargs):
    doc=json.loads(Path(path).read_bytes())
    size=c.locate(doc,"button")[0]["properties"]["Size"]["value"]
    shots=[]
    for d in devices:
        w,h=(320,220) if d=="phone" else (620,270)
        p=Path(kwargs["out_dir"])/(d+".png")
        p.parent.mkdir(exist_ok=True,parents=True)
        Image.new("RGB",(w,h),"white").save(p)
        shots.append(dict(device=d,out=str(p),w=w,h=h,errors=[],log=[],activeQueries=[],visible=["button"],
                          layout=[{"id":"button","screen":"main-gui","class":"TextButton","text":"Test","textSize":16,
                                   "x":34,"y":112,"w":size[1],"h":size[3]}],
                          hitTest=[{"id":"button","reached":100,"ratio":1,"blocker":None}]))
    return {"images":shots}


def test_preview_safe_and_regressions_across_devices(api,monkeypatch):
    monkeypatch.setattr(core,"render",measured)
    revision=create(api)
    orig=api.path.read_bytes()
    p=api("auto_fix")
    assert p["winner"]==0 and p["recommendedOps"][0]["size"]==[0,100,0,44]
    assert not p["written"] and orig==api.path.read_bytes() and len(api.media)==1
    args=dict(revision=revision,candidates=[
        {"ops":[{"op":"edit","id":"button","size":[340,44]}]},
        {"ops":[{"op":"remove","id":"button"}]},
        {"ops":p["recommendedOps"]}])
    d=api("verify",**args,images=False)
    assert d["winner"]==2 and not api.media
    assert d["attempts"][0]["regressions"][0][0]=="phone"
    assert d["attempts"][1]["errors"]
    saved=api("verify",apply=True,animate=False,**args)
    assert saved["written"] and not api("evidence",action="validate",runId=p["runId"])["ok"]
    assert api("evidence",action="validate",runId=saved["runId"])["ok"]
    api("verify",fail=True,**args)
    assert not api("auto_fix")["suggestions"]


@pytest.mark.parametrize("name,args",[
    ("auto_fix",{"apply":True}),("evidence",{"action":"open","runId":"../evil"}),
    ("verify",{"candidates":[]}),("sweep",{"widths":[-1]}),("explore",{"maxStates":97}),
    ("pixel_diff",{"references":{}}),("design_audit",{"devices":["0x800"]})])
def test_invalid_limits_and_missing_revision(api,name,args):
    old=api.path.read_bytes()
    api(name,fail=True,**args)
    assert api.path.read_bytes()==old


def test_evidence_references_and_integrity(api,monkeypatch,tmp_path):
    monkeypatch.setattr(core,"render",measured)
    create(api)
    ref=tmp_path/"ref.png"
    image=Image.new("RGB",(320,220),"white")
    image.putpixel((60,120),(255,255,247))
    image.save(ref)
    r=api("pixel_diff",references={"phone":str(ref)})
    pix=r["shots"][0]["pixels"]
    assert pix["changed"]==1 and pix["overlappingLayers"][0]["id"]=="button"
    assert api("pixel_diff",references={"phone":str(ref)},threshold=8)["identical"]
    assert len(api("evidence",action="list",path=str(api.path))["runs"])==2
    key=r["runId"]
    assert not api("evidence",action="open",runId=key,image=1)["stale"] and api.media
    Image.new("RGB",(300,220)).save(ref)
    assert api("evidence",action="validate",runId=key)["stale"]
    api("pixel_diff",fail=True,references={"phone":str(ref)})
    (Path(r["directory"])/r["files"][0]["name"]).write_bytes(b"defekt")
    assert api("evidence",action="validate",runId=key)["damagedFiles"]
    api("evidence",action="open",runId=key,image=0,fail=True)


def test_changes_to_inputs_during_verify_prevent_save(api,monkeypatch,tmp_path):
    rev=create(api)
    ref=tmp_path/"mutable.png"
    Image.new("RGB",(320,220)).save(ref)
    def change(*args,**kwargs):
        Image.new("RGB",(320,220),"white").save(ref)
        return measured(*args,**kwargs)
    monkeypatch.setattr(core,"render",change)
    assert "während der Prüfung" in api("auto_fix",revision=rev,references={"phone":str(ref)},apply=True,fail=True)
    assert c.digest(api.path.read_bytes())==rev


def test_breakpoints_and_text_rules():
    doc={"root":{"className":"StyleQuery","id":"q","conditions":{"MaxSize":{"value":[400,1000]}}}}
    assert review.devices_for("rui_sweep",{"widths":[380,470]},doc)==[
        "380x720-touch","399x720-touch","400x720-touch","401x720-touch","470x720-touch"]
    sample={"root":{"id":"a","properties":{"TextSize":30}}}
    shot={"issues":[["a","Text grösser als Rahmen"]],"layout":[{"id":"a","w":120,"h":34,"tbW":180,"tbH":31}]}
    assert review.suggestions(sample,[shot],[])==[{"op":"edit","id":"a","fontSize":20}]
    shot["layout"][0]["sources"]={"TextSize":{"id":"mobile"}}
    assert review.suggestions(sample,[shot],[])==[]


def test_no_candidate_hiding_content_or_blocking_a_button():
    base=dict(layout=[{"id":"title","text":"Shop"}],device="phone",variant="normal",issues=[["test","X"]],
              errors=[],hitTest=[{"id":"go","reached":100}])
    fixed=deepcopy(base)
    fixed.update(issues=[],layout=[],hitTest=[])
    r=review.compare([base],[fixed],[],[])
    assert len(r["regressions"])==2 and not r["better"]


def test_reconstruct_to_canvas_assets_and_frozen_revision(api,tmp_path):
    source=tmp_path/"blank.png"
    Image.new("RGB",(320,240),"#405070").save(source)
    file=str(api.path.parent/"proof.swissui")
    api("reconstruct",images=[str(source)],ocr=False,dryRun=False,rest=True,dest=file)
    plan=api("to_canvas",file=file)
    assert not plan["assetsReady"] and not (api.path.parent/"assets").exists()
    args=dict(file=file,revision=plan["revision"],prepareAssets=True)
    api("to_canvas",sourceRevision="stale",**args,fail=True)
    ready=api("to_canvas",sourceRevision=plan["sourceRevision"],**args)
    assert ready["assetsReady"] and ready["assets"]==1 and api("canvas",animate=False,**ready["canvas"])["written"]
    api("to_canvas",file=file,fail=True)


def test_browser_hit_test_and_graph(api):
    create(api,(100,50))
    ops=[{"op":"state","id":"open","value":{"type":"boolean","source":"local","default":False}},
         {"op":"action","value":{"id":"toggle","kind":"toggleState","variable":"open"}},
         {"op":"link","id":"button","actions":["toggle"]},
         {"op":"create","type":"frame","id":"shield","parent":"main-gui","position":[34,112],
          "size":[50,50],"z":8,"fill":None}]
    assert api("canvas",ops=ops,animate=False)["ok"]
    r=api("explore",devices=["400x280-touch"],maxStates=3)
    hit=r["shots"][0]["hitTest"][0]
    graph=r["shots"][0]["exploration"]
    assert hit["ratio"]==.5 and hit["blocker"]=="shield"
    assert graph["clicks"]==2 and r["complete"] and graph["edges"][0]["input"]=="touch"
    assert api("canvas",ops=[{"op":"edit","id":"shield","size":[100,50]}],animate=False)["ok"]
    blocked=api("explore",devices=["400x280"])
    assert not blocked["ok"] and blocked["shots"][0]["exploration"]["problems"]==[
        {"steps":["button"],"kind":"blocked","blocker":"shield"}]


def test_reveal_nested_menu_is_unsaved(api):
    setup=[{"op":"menu","id":"main-gui","enabled":True},
           {"op":"state","id":"menu","value":{"source":"local","type":"string","default":"home"}},
           {"op":"state","id":"shown","value":{"source":"local","type":"boolean","default":False}},
           {"op":"create","id":"page","parent":"main-gui","type":"frame","size":[300,200],
            "properties":{"Visible":{"$state":"menu","map":{"cases":[{"when":"settings","value":True}],"default":False}}}},
           {"op":"create","id":"left","parent":"page","type":"frame","size":[50,80],"visible":False},
           {"op":"create","id":"right","parent":"page","type":"frame","size":[50,80],"position":[70,0]},
           {"op":"create","id":"nested","parent":"left","type":"text","size":[50,50],"text":"A",
            "properties":{"Visible":{"$state":"shown"}}}]
    assert api("canvas",ops=setup,animate=False)["ok"]
    old=api.path.read_bytes()
    view=api("inspect",revealId="nested")["view"]
    assert view["values"]["menu"]=="settings" and view["values"]["shown"] is True
    assert view["staticOverrides"]==["left"]
    r=api("measure",devices=["400x280"],revealId="nested",between=["left","right"],ids=["nested"])
    assert r["view"]==view and r["images"][0]["targetVisible"]
    assert r["images"][0]["between"]["gapX"]==20
    assert api.path.read_bytes()==old
    api("inspect",revealId="unknown",fail=True)


def test_no_incompatible_view_override():
    def node(key,which):
        return {"id":key,"properties":{"Visible":{"$state":"v","map":{
            "cases":[{"when":which,"value":True}],"default":False}}}}
    d={"root":{**node("a","A"),"children":[node("b","B")]},
       "state":{"variables":{"v":{"type":"string","default":"A"}}}}
    with pytest.raises(core.RuiError,match="gemeinsamer"):
        c.canvas_reveal.project(d,"b")
