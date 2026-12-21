"""Exercise the public MCP tools and their transaction boundaries."""
import json
from pathlib import Path
import sys

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_canvas as canvas
import rui_core as core
import rui_mcp
from canvas_fx import CATALOG, validate


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "live", lambda *a, **k: None)
    path = tmp_path / "test.json"
    path.write_bytes((AI / "templates/canvas.json").read_bytes())
    session = rui_mcp.Session()

    def call(tool, fail=False, **kwargs):
        if tool != "fx" or "kind" in kwargs:
            kwargs["path"] = str(path)
        msg = session.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": "rui_" + tool, "arguments": kwargs}})["result"]
        text = msg["content"][0]["text"]
        assert msg["isError"] == fail and "Traceback" not in text, text[:400]
        return text if fail else json.loads(text)
    result = call("canvas", animate=False, ops=[
        {"op":"menu","id":"main-gui","enabled":True},
        {"op":"create","id":"layer","type":"button","parent":"main-gui","position":[64,110],
         "size":[120,26],"text":"Demo","fill":"#253559","ink":"#FFFFFF"}])
    assert result["ok"]
    return call, path, result["revision"]


def test_catalog_roundtrip_and_revision(studio):
    call, path, rev = studio
    assert set(call("fx")["effects"]) == {"material","particles","texture","model","timeline","chart","sound"}
    args = dict(id="layer",kind="material",value={"preset":"metal"})
    assert not call("fx", **args)["written"] and canvas.digest(path.read_bytes()) == rev
    call("fx", fail=True, dryRun=False, **args)
    assert call("fx", dryRun=False, revision=rev, animate=False, **args)["written"]
    call("fx", fail=True, dryRun=False, revision=rev, **args)
    updates = [{"op":"fx","id":"layer","kind":k,"value":{}} for k in CATALOG]
    result = call("canvas", ops=updates+[{"op":"duplicate","id":"layer","newId":"copy"}],animate=False)
    assert result["ok"]
    fx = canvas.canvas_meta(json.loads(path.read_bytes()),"fx")
    assert fx["layer"] == fx["copy"] and fx["copy"]["material"]["preset"] == "metal"
    assert call("canvas", ops=[{"op":"fx","id":"layer","kind":"chart","value":None},
                               {"op":"remove","id":"copy"}], animate=False)["ok"]
    data=call("inspect", ids=["layer"],activity=False)["layers"][0]
    assert "chart" not in data["fx"] and len(data["fx"])==6
    assert "copy" not in canvas.canvas_meta(json.loads(path.read_bytes()), "fx")


@pytest.mark.parametrize("kind,patch",[
    ("material",{"preset":"unknown"}), ("texture",{"spacing":0}), ("particles",{"count":501}),
    ("model",{"color":"url(file)"}), ("model",{"yaw":float("nan")}), ("timeline",{"curve":[-1,0,1,1]}),
    ("timeline",{"frames":[{"ms":0},{"ms":0}]}), ("timeline",{"frames":[{"ms":0},{"ms":3,"eval":1}]}),
    ("chart",{"values":[30,101]}), ("chart",{"type":"line","values":[1]}),
    ("chart",{"labels":["missing"]}), ("sound",{"hover":1}), ("sound",{"url":"file"})])
def test_reject_invalid_effect(kind,patch):
    with pytest.raises(core.RuiError):
        validate(kind,patch)


def test_protect_lock_and_invalid_batch(studio):
    call, path, rev = studio
    effect={"op":"fx","id":"layer","kind":"sound","value":{}}
    call("canvas",fail=True,animate=False,ops=[effect,{**effect,"kind":"model","value":{"zoom":100}}])
    assert canvas.digest(path.read_bytes())==rev
    call("canvas",animate=False,ops=[{"op":"edit","id":"layer","locked":True}])
    call("canvas",fail=True,animate=False,ops=[effect])
    assert not canvas.canvas_meta(json.loads(path.read_bytes()),"fx")


def test_critic_verifies_saved_result(studio):
    call,path,revision=studio
    args=dict(apply=True,devices=["390x844-touch"],images=False,animate=False)
    call("critic",fail=True,**args)
    report=call("critic",revision=revision,**args)
    assert report["written"] and report["initial"]>report["remaining"]==0
    assert len(report["passes"])==2 and report["passes"][0]["winner"]==0
    assert report["revision"]==canvas.digest(path.read_bytes())
    assert canvas.locate(json.loads(path.read_bytes()),"layer")[0]["properties"]["Size"]["value"] == [0,120,0,44]


def test_component_effect_overrides(studio):
    call, path, _ = studio
    def save(*ops):
        assert call("canvas",animate=False,ops=list(ops))["ok"]
    save({"op":"fx","id":"layer","kind":"material","value":{"preset":"plastic"}},
         {"op":"symbol","action":"define","id":"layer"},
         {"op":"symbol","action":"insert","master":"layer","id":"card","parent":"main-gui","position":[220,110]})
    save({"op":"fx","id":"card","kind":"material","value":{"color":"#FFD49E"}})
    save({"op":"fx","id":"layer","kind":"material","value":{"preset":"metal"}})
    fx = canvas.canvas_meta(json.loads(path.read_bytes()),"fx")
    assert fx["card"]["material"]["preset"] == "metal"
    assert fx["card"]["material"]["color"] == "#FFD49E"
    assert fx["layer"]["material"]["color"] != "#FFD49E"


def test_timed_render_deterministic(studio):
    call, path, _ = studio
    assert call("canvas",animate=False,ops=[
        {"op":"fx","id":"layer","kind":"particles","value":{"seed":71}},
        {"op":"fx","id":"layer","kind":"timeline","value":{"frames":[{"ms":0},{"ms":900,"x":85}]}}
    ])["ok"]
    def render(ms):
        shot = call("measure",devices=["390x280"],fxTimeMs=ms,images=False)["images"][0]
        assert not shot["errors"]
        return Path(core.resolve(shot["out"])).read_bytes()
    first = render(450)
    assert first == render(450) and first != render(0)
    call("measure",fail=True,fxTimeMs=-1)


def test_critic_preserves_title_and_reflows_compact_text(studio):
    call,path,_=studio
    ops=[{"op":"create","parent":"main-gui","id":key,"type":"text","text":title,
          "fontSize":font,"position":[20,y],"size":[350,h],"ink":"#FFFFFF"}
         for key,title,font,y,h in [("head","Alpenpass",27,9,13),("sub","Tageskarte",14,22,10)]]
    rev=call("canvas",animate=False,ops=ops)["revision"]
    report=call("critic",revision=rev,animate=False,apply=True,images=False,devices=["390x280"])
    assert report["initial"]>=3 and report["remaining"]==0
    document=json.loads(path.read_bytes())
    head=canvas.locate(document,"head")[0]["properties"]
    sub=canvas.locate(document,"sub")[0]["properties"]
    assert head["TextSize"]==27 and sub["TextSize"]==14
    assert sub["Position"]["value"][3]>=head["Position"]["value"][3]+head["Size"]["value"][3]+5
