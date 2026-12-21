"""Exercise the signed-in Studio path against a local fake. No Roblox requests."""
from contextlib import nullcontext
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.request import urlopen
from zipfile import ZipFile

from PIL import Image
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai"))
import canvas_delivery
import rui_core as core
import rui_assets
import studio_assets as api


PAGE = "1" * 24


@pytest.fixture
def studio(tmp_path, monkeypatch):
    image = tmp_path/"sample.png"
    Image.new("RGBA", (3, 2), (10, 20, 30, 100)).save(image)
    state = {"owner":"17","requests":[], "loaded":True, "session":"a"}
    monkeypatch.setattr(core, "STUDIO_DIR", str(tmp_path/"bridge"))
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "studio_status", lambda: {"online":True,"plugin":{
        "session":state["session"],"placeName":"Test","placeId":0,"playing":False,"aiAllowed":True}})

    def call(name, **params):
        if name == "list_roblox_studios":
            return json.dumps({"studios":[{"id":"other","placeId":50,"mode":"Edit","name":"Test"},
                                          {"id":"ok","name":"Test","mode":"Edit"}]})
        assert params["studio_id"] == "ok"
        if name == "execute_luau":
            if params["code"] == api.ACCOUNT:
                return state["owner"]
            return json.dumps({"ok":True,"kind":1,"creator":"User","owner":state.get("actual","17"),
                               "status":"Success" if state["loaded"] else "Failure"})
        assert name == "upload_image"
        url, = params["imagePaths"]
        assert url.startswith("http://127.0.0.1:")
        with urlopen(url,timeout=2) as response:
            state["requests"].append(response.read())
        if state.get("timeout"):
            raise core.RuiError("timeout")
        return json.dumps({url:"rbxassetid://702"})

    monkeypatch.setattr(api, "connection", lambda: nullcontext(call))

    def run(plan=None, confirm=True, duplicate=False, session="a", digest=None, more=None):
        data = dict(id="one",file="sample.png",exists=True,uri="",sha256=digest or sha256(image.read_bytes()).hexdigest())
        items = [data]
        if duplicate:
            items.append({**data,"id":"alias"})
        if more:
            items.append(more)
        return api.process(dict(action="assetPlan" if plan is None else "upload", session=session,
                                plan=plan,confirmUpload=confirm), "rev",PAGE,items,lambda f:tmp_path/f)
    return state, image, run


def test_plan_commit_reuse_duplicate_and_file_change(studio):
    state, image, run = studio
    plan = run(duplicate=True)
    assert plan["new"]==["one"] and not state["requests"]
    first = run(plan["plan"],duplicate=True)
    assert first["uploaded"]==["one"] and state["requests"]==[image.read_bytes()]
    assert api.saved(PAGE) == {sha256(image.read_bytes()).hexdigest():"rbxassetid://702"}
    assert not api.saved("2"*24)
    plan = run()
    assert plan["new"]==[] and plan["known"]==["one"]
    assert run(plan["plan"])["reused"]==["one"] and len(state["requests"])==1
    Image.new("RGB",(2,3),"red").save(image)
    assert run()["new"]==["one"]
    with pytest.raises(core.RuiError):
        run(plan["plan"])
    assert len(state["requests"])==1


@pytest.mark.parametrize("case",["consent","session","owner","invalid","timing","busy"])
def test_fails_before_upload(studio, case):
    state,image,run=studio
    kwargs={}
    extra=None
    if case=="invalid":
        p=image.parent/"bad.png"
        p.write_bytes(b"bad")
        extra=dict(id="two",file=p.name,exists=True,uri="",sha256=sha256(p.read_bytes()).hexdigest())
    token=run(more=extra)["plan"]
    if case=="owner":
        state["owner"]="18"
    if case=="session":
        kwargs["session"]="b"
    if case=="consent":
        kwargs["confirm"]=False
    if case=="timing":
        kwargs["digest"]=sha256(image.read_bytes()).hexdigest()
        image.write_bytes(b"changed")
    with api.writer("17") if case=="busy" else nullcontext():
        with pytest.raises(core.RuiError):
            run(token,more=extra,**kwargs)
    assert not state["requests"]


@pytest.mark.parametrize("case",["owner","pending","timeout"])
def test_no_blind_retry_or_untrusted_id(studio,case):
    state,image,run=studio
    if case=="owner":
        state["actual"]="18"
    if case=="pending":
        state["loaded"]=False
    if case=="timeout":
        state["timeout"]=True
        with pytest.raises(core.RuiError,match="timeout"):
            run(run()["plan"])
    else:
        assert run(run()["plan"])["pending"]==["one"]
    assert not api.saved(PAGE)
    assert run()["new"]==[]
    state["loaded"]=True
    report=run(run()["plan"])
    assert bool(api.saved(PAGE)) == (case=="pending")
    assert state["requests"] == [image.read_bytes()] and not report["uploaded"]


def test_only_reuse_approved_for_current_owner(studio):
    state,image,run=studio
    digest=sha256(image.read_bytes()).hexdigest()
    row={"creator":"user 18","uri":"rbxassetid://111","moderation":"Approved"}
    root=str(image.parent)
    rui_assets.save_lock(root,{"version":1,"assets":{digest:row}})
    assert run()["new"]==["one"]
    row["creator"]="user 17"
    rui_assets.save_lock(root,{"version":1,"assets":{digest:row}})
    plan=run()
    assert not plan["new"]
    assert run(plan["plan"])["reused"]==["one"]
    assert not state["requests"] and api.saved(PAGE)[digest]=="rbxassetid://111"


def test_canvas_motion_export(tmp_path,monkeypatch):
    monkeypatch.setattr(core,"STUDIO_DIR",str(tmp_path/"bridge"))
    monkeypatch.setattr(core,"OUT_DIR",str(tmp_path/"out"))
    monkeypatch.setattr(core,"approved_projects",lambda:[str(tmp_path)])
    monkeypatch.setattr(core,"studio_status",lambda:{"online":False})
    doc=Path(core.ROOT)/"documents"/"nova-main-menu.json"
    if not doc.is_file():
        pytest.skip("Local NOVA design unavailable")
    result=canvas_delivery.deliver(dict(action="export",path=str(doc),revision=sha256(doc.read_bytes()).hexdigest()))
    with ZipFile(core.resolve(result["file"])) as z:
        app=z.read("react-luau/NovaMainMenu/App.luau").decode()
        assert app.count("React.Event.Activated")==16
        assert app.count("runCanvasMotion(motionSource")==13
        assert app.count('runCanvasMotion(motionSource, "slideRight", 230')==2
        assert app.count('runCanvasMotion(motionSource, "scale", 230')==3
        assert b"TweenService" in z.read("react-luau/NovaMainMenu/CanvasMotion.luau")
        notes=z.read("LIESMICH.txt").decode()
        assert "ui.mount(" in notes and "fehlen Roblox-IDs" in notes
    mapped=canvas_delivery.deliver(dict(action="export",path=str(doc),revision=result["revision"],
                                        assetMap={r["id"]:"702" for r in result["assets"]}))
    with ZipFile(core.resolve(mapped["file"])) as z:
        assert not mapped["missing"]
        assert "Alle Bild-IDs sind eingetragen" in z.read("LIESMICH.txt").decode()
