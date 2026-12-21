"""Local tests only. Publishing calls use an isolated Studio stub."""
import base64
from contextlib import nullcontext
from io import BytesIO
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import pytest
from PIL import Image

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_canvas as canvas
import rui_core as core
import canvas_animation as anim
import canvas_fx
import canvas_model


def model():
    rest = anim.IDENTITY[:]
    pivot = rest[:]
    pivot[3] = 1
    rotate = [0, -1, 0, 1, 1, 0, 0, -1, 0, 0, 1, 0]
    clip = {"name":"Wave","duration":2000,"frames":[rest+rest, rest+rotate]}
    mesh = {"points":[[0,0,0],[1,0,0],[0,1,0]],"faces":[[0,1,2]],
            "uv":[[0,0],[1,0],[0,1]],
            "rig":{"bones":["Core","Hand"],"bind":[rest,pivot],"parents":[0,1],
                   "weights":[[1,1],[2,1],[2,1]],"clips":[clip]}}
    return {"model":"custom","mesh":mesh}


def test_orm_and_rgb():
    raw = BytesIO()
    Image.new("RGB",(3,2),(17,31,240)).save(raw,"PNG")
    images = {"t.OrM.png":raw.getvalue(),"custom.png":raw.getvalue()}
    roles = canvas_model.pbr_files(images,{"normal":"custom.png"},None)
    mesh = model()["mesh"]
    canvas_model.pack_pbr(mesh, images, roles)
    canvas_model.validate(mesh)
    for key, val in (("ao",17),("roughness",31),("metalness",240)):
        assert base64.b64decode(mesh["pbr"][key]["rgba"])==bytes([val,val,val,255])*6
    assert base64.b64decode(mesh["pbr"]["normal"]["rgba"])[:4]==bytes([17,31,240,255])
    del mesh["uv"]
    with pytest.raises(core.RuiError):
        canvas_model.validate(mesh)


@pytest.mark.parametrize("files", [["a_orm.png","x_ao.png"],["t_normal.png","x_nrm.png"],
                                   ["x_orm.png","a_metal.png"],["a_rough.png","b_orm.png"]])
def test_duplicate_maps(files):
    with pytest.raises(core.RuiError):
        canvas_model.pbr_files(files,{},None)


def test_export_pose_hierarchy():
    seq = anim.sequence(model(),0,"Winken & Test")
    assert seq["offsets"][1][:3]==[1,0,0]
    assert seq["frames"][1][1]==[0,0,0, 0,-1,0, 1,0,0, 0,0,1]
    root = ET.fromstring(anim.xml(seq))
    poses = root.findall("./Item/Item")
    assert len(poses)==2
    assert poses[1].find("Properties/float").text=="2.0"
    assert poses[1].find("Item/Item/Item/Properties/string").text=="Hand"
    assert anim.literal({"name":"]=]"}).startswith("[==[")


@pytest.mark.parametrize("corruption", ["cycle","scaled","duplicate","missing","index"])
def test_invalid_clip(corruption):
    m = model()
    rig = m["mesh"]["rig"]
    if corruption=="cycle": rig["parents"]=[2,1]
    if corruption=="scaled": rig["clips"][0]["frames"][0][0]=2
    if corruption=="duplicate": rig["bones"]=["a","a"]
    if corruption=="missing":
        del rig["bind"],rig["parents"]
        canvas_model.validate(m["mesh"])  # Older saved projects still load.
    with pytest.raises(core.RuiError):
        anim.sequence(m,1 if corruption=="index" else 0,"Name")


def test_binding():
    m = model()
    m["animationId"]="rbxassetid://123"
    assert canvas_fx.validate("model",m)["animationId"]==m["animationId"]
    for uri in ("https://bad","rbxassetid://0","rbxassetid://1?x=1",32):
        with pytest.raises(core.RuiError):
            canvas_fx.validate("model",{**m,"animationId":uri})


@pytest.fixture
def session(tmp_path,monkeypatch):
    monkeypatch.setattr(core,"approved_projects",lambda:[str(tmp_path)])
    monkeypatch.setattr(core,"STUDIO_DIR",str(tmp_path/"studio"))
    monkeypatch.setattr(core,"OUT_DIR",str(tmp_path/"out"))
    doc = json.loads((AI/"templates/canvas.json").read_bytes())
    canvas.set_canvas_meta(doc,"fx","robot",{"model":model()})
    path = tmp_path/"test.json"
    path.write_text(json.dumps(doc),encoding="utf8")
    args = {"path":str(path),"id":"robot","revision":canvas.digest(path.read_bytes())}
    calls = []
    def execute(name,**kwargs):
        assert name=="execute_luau"
        calls.append(kwargs["code"])
        if "RegisterKeyframeSequence" in calls[-1]: return "a"*32
        return json.dumps({"ok":True,"id":"123"})
    monkeypatch.setattr(core,"studio_status",lambda:{"plugin":{"session":"test"}})
    monkeypatch.setattr(anim.studio,"target",lambda *_:("test","1234"))
    monkeypatch.setattr(anim.studio,"connection",lambda:nullcontext(execute))
    return args,calls


def test_export_preview_and_reuse(session):
    args,calls=session
    web=anim.run(args,web=True)
    assert base64.b64decode(web["rbxmx"]).startswith(b"<?xml")
    assert not calls
    assert anim.run(dict(args,action="preview"))["temporary"]
    plan=anim.run(dict(args,action="plan"))
    request=dict(args,action="upload",plan=plan["plan"],confirmUpload=True)
    for bad in ({"plan":"x"},{"confirmUpload":False},{"revision":"old"},{"name":"Changed"}):
        with pytest.raises(core.RuiError):
            anim.run({**request,**bad})
    assert len(calls)==1
    result=anim.run(request)
    assert result["animationId"]=="rbxassetid://123" and not result["reused"]
    assert "Enum.AssetType.Animation" in calls[-1]
    assert anim.run(request)["reused"] and len(calls)==2


def test_no_repeat_on_interruption(session,monkeypatch):
    args,calls=session
    def broken(*a,**kw):
        calls.append(1)
        raise core.RuiError("connection")
    monkeypatch.setattr(anim.studio,"connection",lambda:nullcontext(broken))
    plan=anim.run(dict(args,action="plan"))
    request=dict(args,action="upload",plan=plan["plan"],confirmUpload=True)
    for message in ("connection","unklar"):
        with pytest.raises(core.RuiError,match=message):
            anim.run(request)
    assert calls==[1]


def test_animation_asset():
    uri="rbxassetid://123"
    asset=ET.fromstring(anim.animation_xml("Winken",uri))
    assert asset.find("./Item").get("class")=="Animation"
    assert asset.findtext("./Item/Properties/Content/url")==uri
    with pytest.raises(core.RuiError):
        anim.animation_xml("Wave","active://local")


def test_replace_remove_without_reimport(monkeypatch):
    doc = {"root":{"className":"Frame","id":"robot"}}
    m = model()
    m["animationId"]="rbxassetid://123"
    canvas.set_canvas_meta(doc,"fx","robot",{"model":m})
    raw=BytesIO()
    Image.new("RGB",(2,2),(29,32,37)).save(raw,"PNG")
    for role in ("orm","normal"):
        for remove in (False,True):
            maps=canvas_model.map_patch(role) if remove else canvas_model.map_patch(role,"any.png",raw.getvalue())
            canvas_fx.apply(doc,{"id":"robot","kind":"model","value":{"materialMaps":maps}})
            updated=canvas.canvas_meta(doc,"fx")["robot"]["model"]
            assert updated["animationId"]==m["animationId"]
            assert updated["mesh"]["rig"]==m["mesh"]["rig"]
            assert ("pbr" in updated["mesh"])!=remove
    canvas_fx.apply(doc,{"id":"robot","kind":"model","value":{"mesh":model()["mesh"]}})
    assert not canvas.canvas_meta(doc,"fx")["robot"]["model"]["animationId"]


def test_uncertain_upload(session,monkeypatch):
    args,calls=session
    def uncertain(*a,**kw):
        calls.append(1)
        return '{"ok":false,"uncertain":true,"error":"timeout"}'
    monkeypatch.setattr(anim.studio,"connection",lambda:nullcontext(uncertain))
    plan=anim.run(dict(args,action="plan"))
    request=dict(args,action="upload",plan=plan["plan"],confirmUpload=True)
    for message in ("Unklare","unklar"):
        with pytest.raises(core.RuiError,match=message):
            anim.run(request)
    assert calls==[1]
