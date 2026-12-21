"""Direct page delivery. No test contacts Studio or installs a plugin."""
import json
from pathlib import Path
import sys
from zipfile import ZipFile

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import canvas_delivery as api
import canvas_workbook as book
import rui_canvas as canvas
import rui_core as core


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "STUDIO_DIR", str(tmp_path / "bridge"))
    doc = json.loads((AI / "templates/canvas.json").read_bytes())
    book.manage(doc, {"action":"create","id":"panel","name":"Zweite Seite"})
    sub = book.page(doc,"panel")
    canvas.apply(sub, {"op":"create","type":"frame","id":"card","parent":"main-gui","size":[64,40]})
    path = tmp_path / "design.json"
    path.write_bytes(api._json(doc))
    return {"path":str(path),"pageId":"panel","action":"check","revision":canvas.digest(path.read_bytes())}


@pytest.fixture
def plugin(monkeypatch):
    status = {"placeName":"Test","aiAllowed":True,"placeId":0,"playing":False,
              "capabilities":{"incrementalImport":True,"localEditProtection":True,"pageSnapshots":True,"versionedImport":True}}
    monkeypatch.setattr(core, "studio_status", lambda: {"online":True,"plugin":status})
    calls = []
    def mock(action, path=None, *, expected_revision):
        calls.append((action,path))
        if action=="import":
            assert canvas.digest(Path(path).read_bytes())==expected_revision
            status["imported"]={"id":path,"revision":expected_revision}
            return {"ok":True,"update":{"mode":"initial"}}
        return {"ok":True,"targetId":status["imported"]["id"],"revision":expected_revision,"playing":False}
    monkeypatch.setattr(core,"studio",mock)
    return status, calls


def test_direct_package_on_second_page(page):
    path=Path(page["path"])
    original=path.read_bytes()
    check=api.deliver(page)
    assert not check["canImport"] and not check["studio"]["online"]
    report=api.deliver({**page,"action":"export"})
    with ZipFile(core.resolve(report["file"])) as z:
        assert z.testzip() is None
        assert "react-luau/"+report["reactModule"]+"/init.luau" in z.namelist()
        assert b'"id":"card"' in z.read("instances.luau")
        data=json.loads(z.read("document.json"))
        assert data["meta"]["name"]=="Zweite Seite"
        assert data["root"]["properties"]["ZIndexBehavior"]["value"]=="Sibling"
        assert "studio" not in json.loads(z.read("report.json"))
        assert book.BOOK not in data.get("extensions",{})
    assert original==path.read_bytes()


def test_web_and_mcp_export_image_bytes_in_same_archive(page,tmp_path,monkeypatch):
    from base64 import b64decode
    from io import BytesIO
    # Keep the normal renderer and exporter rooted in the repo. Isolate image reads.
    image=tmp_path/"first.png"
    image.write_bytes(b"fixture")
    monkeypatch.setattr(api,"_safe_image",lambda file:image)
    path=Path(page["path"])
    project=json.loads(path.read_bytes())
    doc=book.page(project,"panel")
    doc["assets"]=[{"id":"asset","kind":"image","source":{"file":"assets/test.png"}}]
    node=doc["root"]["children"][0]
    node["className"]="ImageLabel"
    node["properties"]["Image"]={"$type":"Content","asset":"asset"}
    path.write_bytes(api._json(project))
    args={**page,"revision":canvas.digest(path.read_bytes()),"action":"export"}
    web=api.deliver(args,web=True)
    mcp=api.deliver(args)
    with ZipFile(BytesIO(b64decode(web["zip"]))) as a, ZipFile(core.resolve(mcp["file"])) as b:
        assert a.read("assets/test.png")==b.read("assets/test.png")==image.read_bytes()
        assert a.read("instances.luau")==web["bundle"]["script"].encode()==b.read("instances.luau")
        assert a.read("document.json")==b.read("document.json")


@pytest.mark.parametrize("operation",["check","export","import","compare"])
def test_stale_and_unknown_page_rejected(page,plugin,operation):
    with pytest.raises(core.RuiError,match="Revision"):
        api.deliver({**page,"action":operation,"revision":"stale"})
    with pytest.raises(core.RuiError,match="Seite"):
        api.deliver({**page,"pageId":"unknown","action":operation})
    assert not plugin[1]


def test_same_page_has_stable_id_and_stale_snapshot_cannot_compare(page,plugin):
    path=Path(page["path"])
    args={**page,"action":"import"}
    assert api.deliver(args)["result"]["ok"]
    target=Path(plugin[1][0][1])
    assert target.parent==Path(core.STUDIO_DIR)/"pages"
    assert api.deliver(page)["canCompare"]
    changed=json.loads(path.read_bytes())
    book.page(changed,"panel")["root"]["children"][0]["name"]="Verändert"
    path.write_bytes(api._json(changed))
    args["revision"]=canvas.digest(path.read_bytes())
    with pytest.raises(core.RuiError,match="veraltet"):
        api.deliver({**args,"action":"compare"})
    api.deliver(args)
    assert plugin[1]==[("import",str(target))]*2
    assert "Verändert" in target.read_text("utf-8")


def test_wrong_target_and_unusable_measurements(page,plugin):
    with pytest.raises(core.RuiError,match="nicht in Studio"):
        api.deliver({**page,"action":"compare"})
    api.deliver({**page,"action":"import"})
    comparison=api.deliver({**page,"action":"compare"})["comparison"]
    assert comparison["status"]=="unavailable" and not comparison["ok"]


@pytest.mark.parametrize("changes",[{"playing":True},{"placeId":7},{"aiAllowed":False},{"capabilities":{}}])
def test_import_guards(page,plugin,changes):
    plugin[0].update(changes)
    assert not api.deliver(page)["canImport"]
    with pytest.raises(core.RuiError):
        api.deliver({**page,"action":"import"})
    assert not plugin[1] and not Path(core.STUDIO_DIR).exists()


def test_single_page_without_changes_sends_original_path(page,plugin):
    path=Path(page["path"])
    path.write_bytes((AI/"templates/canvas.json").read_bytes())
    result=api.deliver({**page,"pageId":"main","revision":canvas.digest(path.read_bytes()),"action":"import"})
    assert not result["snapshot"]
    assert plugin[1]==[("import",str(path))]


def test_file_only_images_require_real_mapping_shape(page,plugin):
    path=Path(page["path"])
    doc=json.loads(path.read_bytes())
    sub=book.page(doc,"panel")
    node=sub["root"]["children"][0]
    node["className"]="ImageLabel"
    node["properties"]["Image"]={"$type":"Content","asset":"icon"}
    sub["assets"]=[{"id":"icon","kind":"image","source":{"file":"assets/no-image.png"}}]
    path.write_bytes(api._json(doc))
    args={**page,"revision":canvas.digest(path.read_bytes())}
    assert api.deliver(args)["missing"]==["icon"]
    args["action"]="import"
    for mapping in ({},{"no-icon":"1"},{"icon":"https://example.org"},{"icon":"0"}):
        with pytest.raises(core.RuiError):
            api.deliver({**args,"assetMap":mapping})
    assert not plugin[1]
    result=api.deliver({**args,"assetMap":{"icon":"123"}},web=True)
    snapshot=json.loads(Path(plugin[1][0][1]).read_bytes())
    assert snapshot["assets"][0]["source"]=={"uri":"rbxassetid://123"}
    assert "file" in result["preview"]["assets"][0]["source"]
    assert json.loads(path.read_bytes())==doc


@pytest.mark.parametrize("file",["../private.png","/tmp/private.png","assets/data.txt"])
def test_unapproved_package_paths(file):
    with pytest.raises(core.RuiError):
        api._safe_image(file)


def test_verify_on_import_preserves_success_when_measurement_fails(page,plugin,monkeypatch):
    original=core.studio
    def stub(action,*args,**kwargs):
        if action=="measure":
            raise core.RuiError("Messung fehlgeschlagen")
        return original(action,*args,**kwargs)
    monkeypatch.setattr(core,"studio",stub)
    result=api.deliver({**page,"action":"import","verify":True},web=True)
    assert result["result"]["ok"]
    assert result["comparison"]["status"]=="unavailable"
    assert result["comparison"]["reason"]=="Messung fehlgeschlagen"


def test_only_approved_lock_matches_by_actual_content(tmp_path,monkeypatch):
    monkeypatch.setattr(core,"ROOT",str(tmp_path))
    image=tmp_path/"local.png"
    image.write_bytes(b"local-content")
    doc={"assets":[{"id":"icon","source":{"file":"local.png"}}],"Image":{"$type":"Content","asset":"icon"}}
    lock={canvas.digest(image.read_bytes()):{"uri":"rbxassetid://123","moderation":"Approved"}}
    assert api._assets(json.loads(json.dumps(doc)),{},lock)[0]["uri"]=="rbxassetid://123"
    image.write_bytes(b"changed")
    assert not api._assets(doc,{},lock)[0]["uri"]
    image.write_bytes(b"local-content")
    lock[canvas.digest(image.read_bytes())]["moderation"]="Rejected"
    assert not api._assets(doc,{},lock)[0]["uri"]


def test_plugin_cannot_compare_old_source_revision(page,plugin):
    api.deliver({**page,"action":"import"})
    plugin[0]["imported"]["revision"]="stale"
    assert not api.deliver(page)["canCompare"]
    with pytest.raises(core.RuiError,match="veraltet"):
        api.deliver({**page,"action":"compare"})
    assert len(plugin[1])==1


def test_state_preview_only_takes_declared_local_options():
    doc={"state":{"variables":{"page":{"default":"home","source":"local"},
                               "active":{"default":False},"external":{"source":"external","default":1}}},
         "actions":[{"kind":"setState","variable":"page","value":"map"},
                    {"kind":"toggleState","variable":"active"},
                    {"kind":"setState","variable":"external","value":2}]}
    assert api._preview_state(doc,{})=={"page":["home","map"],"active":[False,True]}
    for selection in ({"active":1},{"page":"other"},{"external":2},{"unused":True},[]):
        with pytest.raises(core.RuiError):
            api._preview_state(doc,selection)
    api._preview_state(doc,{"active":True,"page":"map"})
    assert doc["state"]["variables"]["page"]["default"]=="map"
    assert doc["state"]["variables"]["active"]["default"] is True


def test_no_temporary_values_in_export(page,plugin):
    with pytest.raises(core.RuiError,match="Vorschauwerte"):
        api.deliver({**page,"action":"export","previewState":{"name":"x"}})
    with pytest.raises(core.RuiError,match="Sitzung"):
        api.deliver({**page,"action":"import","session":"different"})
    assert not plugin[1]


def test_local_images_are_isolated_and_pinned(page,plugin,monkeypatch,tmp_path):
    from PIL import Image
    image=tmp_path/"icon.png"
    Image.new("RGBA",(1300,650),(90,42,99,70)).save(image)
    monkeypatch.setattr(api,"_safe_image",lambda file:image)
    path=Path(page["path"])
    project=json.loads(path.read_bytes())
    doc=book.page(project,"panel")
    doc["assets"]=[{"id":"asset","kind":"image","source":{"file":"assets/test.png"}}]
    node=doc["root"]["children"][0]
    node["className"]="ImageLabel"
    node["properties"]["Image"]={"$type":"Content","asset":"asset"}
    raw=api._json(project)
    path.write_bytes(raw)
    args={**page,"revision":canvas.digest(raw),"localPreview":True}
    assert not api.deliver(args)["canImport"]
    plugin[0]["capabilities"]["localImages"]=True
    plugin[0]["session"]="local-test"
    status=api.deliver(args)
    assert status["canImport"] and status["missing"]==["asset"] and status["warnings"]
    info=status["localImages"]["asset"]
    assert (info["width"],info["height"])==(1024,512)
    pixels=Path(core.STUDIO_DIR)/"pixels"/(info["hash"]+".rgba")
    assert not pixels.exists()
    original=core.studio
    def pinned(*a,session,**kw):
        assert session=="local-test"
        return original(*a,**kw)
    monkeypatch.setattr(core,"studio",pinned)
    with pytest.raises(core.RuiError,match="localPreview"):
        api.deliver({**args,"action":"export"})
    api.deliver({**args,"action":"import","session":"local-test"})
    assert path.read_bytes()==raw and canvas.digest(pixels.read_bytes())==info["hash"]
    assert len(pixels.read_bytes())==1024*512*4 and pixels.read_bytes()[3]==70
    tmp=json.loads(Path(plugin[1][0][1]).read_bytes())
    assert tmp["extensions"]["swissui.localPreview"]==status["localImages"]
    assert api.deliver(args)["canCompare"]
    Image.new("RGBA",(1,1),"blue").save(image)
    assert not api.deliver(args)["canCompare"]
