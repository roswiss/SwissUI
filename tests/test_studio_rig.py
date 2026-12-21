"""Offline rig, texture, validation and MCP roundtrip tests using the original Pixel test model."""
import base64
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import sys
import pytest
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"ai"))
import canvas_model
import canvas_fx
import rui_canvas
import rui_core
import rui_mcp

FIXTURE=Path(__file__).parent/"fixtures/pixel"
GLTF=(FIXTURE/"Pixel.gltf").read_bytes()
BIN=("Pixel.bin",(FIXTURE/"Pixel.bin").read_bytes())
SOLAR=("Solar.png",(FIXTURE/"Solar.png").read_bytes())
POLAR=("Polar.png",(FIXTURE/"Polar.png").read_bytes())


@pytest.fixture(scope="module")
def robot():
    return canvas_model.convert("Pixel.gltf",GLTF,files=[BIN,SOLAR])


def test_rig_joint_motion_and_texture(robot):
    value,info=robot
    mesh=value["mesh"]
    rig=mesh["rig"]
    assert info["bones"]==5 and info["textures"]==["Solar.png"]
    assert [clip["name"] for clip in rig["clips"]]==["Winken","Schweben"]
    assert len(mesh["uv"])==len(mesh["points"])==len(rig["weights"])==442
    assert any(len(w)==4 for w in rig["weights"])
    assert base64.b64decode(mesh["texture"]["rgba"])==Image.open(BytesIO(SOLAR[1])).convert("RGBA").tobytes()
    wave=rig["clips"][0]["frames"]
    offset=12*rig["bones"].index("Wave")
    assert wave[0]==wave[-1] and wave[0][offset]==1
    assert wave[len(wave)//4][offset]==pytest.approx(-.46947,abs=1e-4)
    assert rig["clips"][1]["frames"][0]!=rig["clips"][1]["frames"][30]


@pytest.mark.parametrize("fmt",["JPEG","WEBP"])
def test_texture_formats_and_compaction(fmt):
    data=BytesIO()
    Image.open(BytesIO(POLAR[1])).convert("RGB").save(data,format=fmt)
    name="paint."+fmt.lower()
    result,info=canvas_model.convert("Pixel.gltf",GLTF,600,files=[BIN,(name,data.getvalue())],
                                     texture=name,animation="Schweben")
    mesh=result["mesh"]
    assert result["clip"]==1 and info["textures"]==[name]
    assert info["simplified"] and info["faces"]<=600
    assert len(mesh["points"])==len(mesh["uv"])==len(mesh["rig"]["weights"])


@pytest.mark.parametrize("key",["badWeight","badBone","badPalette","badTexture","badUV","badClip","badSeek"])
def test_invalid_media(robot,key):
    value=deepcopy(robot[0])
    m=value["mesh"]
    if key=="badWeight":m["rig"]["weights"][0][1]=.4
    if key=="badBone":m["rig"]["weights"][0][0]=6
    if key=="badPalette":m["rig"]["clips"][0]["frames"][0][0]=float("inf")
    if key=="badTexture":m["texture"]["rgba"]="junk"
    if key=="badUV":m["uv"].pop()
    if key=="badClip":value["clip"]=2
    if key=="badSeek":value["startMs"]=2001
    with pytest.raises(rui_core.RuiError):canvas_fx.validate("model",value)


def test_file_boundaries():
    _,info=canvas_model.convert("Pixel.gltf",GLTF,files=[BIN])
    assert info["textures"]==[] and info["missingTextures"]==["Solar.png"]
    for files in [[],[BIN,("../Solar.png",SOLAR[1])],[BIN,SOLAR,SOLAR],[BIN,("Solar.png",b"bad image")]]:
        with pytest.raises(rui_core.RuiError):
            canvas_model.convert("Pixel.gltf",GLTF,files=files)
    with pytest.raises(rui_core.RuiError):
        canvas_model.convert("Pixel.gltf",GLTF,files=[BIN],animation="bad clip")


def test_obj_with_two_external_materials():
    raw=b"""mtllib rig.mtl
v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
vt 0 0
vt 1 0
vt 1 1
vt 0 1
usemtl A
f 1/1 2/2 3/3
usemtl B
f 1/1 3/3 4/4
"""
    files=[("rig.mtl",b"newmtl A\nmap_Kd Solar.png\nnewmtl B\nmap_Kd Polar.png\n"),SOLAR,POLAR]
    result,info=canvas_model.convert("file.obj",raw,files=files)
    assert info["textures"]==["Solar.png","Polar.png"]
    uv=result["mesh"]["uv"]
    assert all(x<.5 for x,y in uv[:3]) and all(x>.5 for x,y in uv[3:])


def test_rig_mcp(tmp_path,monkeypatch):
    monkeypatch.setattr(rui_core,"approved_projects",lambda:[str(tmp_path)])
    monkeypatch.setattr(rui_core,"OUT_DIR",str(tmp_path/"out"))
    monkeypatch.setattr(rui_core,"live",lambda *a,**k:None)
    path=tmp_path/"rig.json"
    doc=json.loads((ROOT/"ai/templates/canvas.json").read_bytes())
    rui_canvas.apply(doc,dict(op="create",id="rig",parent="main-gui",type="frame",size=[200,200]))
    raw=json.dumps(doc).encode()
    path.write_bytes(raw)
    for name,data in [("Pixel.gltf",GLTF),BIN,POLAR]:
        (tmp_path/name).write_bytes(data)
    session=rui_mcp.Session()
    def call(name,**args):
        msg=session.handle({"jsonrpc":"2.0","id":18,"method":"tools/call","params":{
            "name":"rui_"+name,"arguments":{"path":str(path),**args}}})["result"]
        text=msg["content"][0]["text"]
        assert not msg["isError"],text[:250]
        return json.loads(text)
    args=dict(file=str(tmp_path/"Pixel.gltf"),id="rig",files=[str(tmp_path/"Pixel.bin")],
              animation="Schweben",texture=str(tmp_path/"Polar.png"),animate=False)
    check=call("model_import",**args)
    assert not check["written"] and path.read_bytes()==raw
    rev=call("model_import",**args,revision=rui_canvas.digest(raw),dryRun=False)["revision"]
    settings=call("inspect",ids=["rig"],activity=False)["layers"][0]["fx"]["model"]
    assert settings["clip"]==1 and settings["meshInfo"]["textures"]==["Polar.png"] and "mesh" not in settings
    assert call("fx",id="rig",kind="model",value=dict(clip=0,playing=False,startMs=500,speed=1.5,loop=False),
                dryRun=False,revision=rev,animate=False)["written"]
    result=json.loads(path.read_bytes())["extensions"]["swissui.canvas"]["fx"]["rig"]["model"]
    assert result["startMs"]==500 and result["clip"]==0 and not result["playing"] and result["mesh"]["rig"]["bones"]
