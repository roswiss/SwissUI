"""Local 3D conversion, MCP transactions and runtime packaging. No external services."""
import json
from pathlib import Path
import struct
import sys
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"ai"))
import canvas_delivery
import canvas_model
import rui_canvas
import rui_core
import rui_mcp

OBJ = b"v 0 0 0\nv 2 0 0\nv 2 2 0\nv 0 2 0\nf 1 2 3 4\n"


def triangle_glb():
    binary = struct.pack("<9f", 0,0,0, 1,0,0, 0,1,0)
    doc = {"asset":{"version":"2.0"}, "scene":0, "scenes":[{"nodes":[0,1]}],
           "nodes":[{"mesh":0}, {"mesh":0, "translation":[2,0,0]}],
           "meshes":[{"primitives":[{"attributes":{"POSITION":0}}]}],
           "buffers":[{"byteLength":36}], "bufferViews":[{"buffer":0,"byteLength":36}],
           "accessors":[{"bufferView":0,"componentType":5126,"count":3,"type":"VEC3",
                         "min":[0,0,0],"max":[1,1,0]}]}
    s=json.dumps(doc).encode()
    s+=b" "*(-len(s)%4)
    return struct.pack("<4sIII4s",b"glTF",2,28+len(s)+len(binary),len(s),b"JSON")+s+struct.pack("<I4s",36,b"BIN\0")+binary


def plane_stl(n):
    data = bytearray(80)+struct.pack("<I",2*n*n)
    for x in range(n):
        for y in range(n):
            a,b,c,d=(x,y,0),(x+1,y,0),(x+1,y+1,0),(x,y+1,0)
            for p,q,r in [(a,b,c),(a,c,d)]:
                data.extend(struct.pack("<12fH",0,0,1,*p,*q,*r,0))
    return bytes(data)


def test_embedded_glb_node_transforms():
    value, stats=canvas_model.convert("two.GLB",triangle_glb())
    assert stats["faces"]==2 and not stats["simplified"]
    assert sorted(set(p[0] for p in value["mesh"]["points"])) == [-1.5,-.5,.5,1.5]


def test_stl_weld_and_optional_fallback():
    raw=plane_stl(26)
    value,stats=canvas_model.convert("plane.stl",raw)
    mesh=value["mesh"]
    assert stats["faces"]==1352 and 0<len(mesh["fallback"]["faces"])<=1000
    assert canvas_model.convert("plane.stl",raw,220)[1]["faces"]<=220


@pytest.mark.parametrize("ext,raw,limit",[("obj",b"no points",55),("exe",OBJ,10),("stl",b"",10),
                                         ("obj",OBJ,12001),("obj",OBJ,True),("obj",OBJ,3)])
def test_bad_input(ext,raw,limit):
    with pytest.raises(rui_core.RuiError):
        canvas_model.convert("file."+ext,raw,limit)


@pytest.mark.parametrize("bad",[{"faces":[[1,2,3]]},{"colors":["red"]},{"faces":[[1,1,0]]},
                                {"points":[[0,0,float("inf")]]*3},{"fallback":{"fallback":{}}}])
def test_bad_mesh(bad):
    with pytest.raises(rui_core.RuiError):
        canvas_model.validate({"points":[[0,0,0],[0,1,0],[1,1,0]], "faces":[[0,1,2]],**bad})


def test_import_transaction_and_both_exports(tmp_path,monkeypatch):
    monkeypatch.setattr(rui_core,"approved_projects",lambda:[str(tmp_path)])
    monkeypatch.setattr(rui_core,"OUT_DIR",str(tmp_path/"out"))
    monkeypatch.setattr(rui_core,"STUDIO_DIR",str(tmp_path/"studio"))
    monkeypatch.setattr(rui_core,"live",lambda *a,**k:None)
    monkeypatch.setattr(rui_core,"studio_status",lambda:{"online":False})
    path=tmp_path/"models.json"
    doc=json.loads((ROOT/"ai/templates/canvas.json").read_bytes())
    rui_canvas.apply(doc,dict(op="create",type="frame",id="card",parent="main-gui",size=[200,160]))
    raw=canvas_delivery._json(doc)
    path.write_bytes(raw)
    model=tmp_path/"file.obj"
    model.write_bytes(OBJ)
    session=rui_mcp.Session()
    def call(name="model_import",fail=False,**args):
        r=session.handle({"jsonrpc":"2.0","id":1,"method":"tools/call","params":{
            "name":"rui_"+name,"arguments":{"path":str(path),**args}}})["result"]
        text=r["content"][0]["text"]
        assert r["isError"]==fail and "Traceback" not in text, text[:360]
        if not fail:return json.loads(text)
    args={"id":"card","file":str(model),"animate":False}
    assert not call(**args)["written"] and path.read_bytes()==raw
    call(**args,fail=True,dryRun=False)
    rev=rui_canvas.digest(raw)
    r=call(**args,revision=rev,dryRun=False)
    assert r["written"] and r["modelInfo"]["faces"]==2
    after=path.read_bytes()
    call(**args,fail=True,dryRun=False,revision=rev)
    assert path.read_bytes()==after
    model.unlink()
    fx=call("inspect",ids=["card"],activity=False)["layers"][0]["fx"]["model"]
    assert fx["meshInfo"]["faces"]==2 and "mesh" not in fx
    result=call("fx",revision=r["revision"],id="card",kind="model",value={"spin":3},dryRun=False,animate=False)
    report=canvas_delivery.deliver(dict(action="export",path=str(path),revision=result["revision"]))
    runtime=(ROOT/"export/react-luau/runtime/StudioFx.luau").read_text(encoding="utf8")
    with ZipFile(rui_core.resolve(report["file"])) as z:
        get=lambda key:z.read("react-luau/"+report["reactModule"]+"/"+key+".luau").decode()
        assert get("StudioFx")==runtime and "JSONDecode" in get("StudioFxData")
        assert runtime in z.read("instances.luau").decode()
        stored=json.loads(z.read("document.json"))["extensions"]["swissui.canvas"]["fx"]["card"]["model"]
        assert len(stored["mesh"]["faces"])==2 and stored["spin"]==3
        assert report["missing"]==[]
    assert runtime not in rui_core.instances_script(doc,"original")
