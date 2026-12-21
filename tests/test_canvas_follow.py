"""Automatic MCP handoff. No OS browser or external service is started by the tests."""
import json
from pathlib import Path
import time
import pytest

from test_canvas_fig import core, rui_mcp
import canvas_follow as follow


@pytest.fixture
def watch(tmp_path,monkeypatch):
    monkeypatch.setattr(core, "approved_projects", lambda:[str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path/"out"))
    monkeypatch.setattr(core, "DOCS_DIR", str(tmp_path/"documents"))
    monkeypatch.setattr(core, "live", lambda *a,**kwargs:None)
    folder=follow.folder()
    folder.mkdir(parents=True)
    (folder/"settings.json").write_text('{"enabled":true,"port":5173}')
    calls=[]
    monkeypatch.setattr(follow,"running",lambda port:port==5173)
    monkeypatch.setattr(follow.webbrowser,"open_new_tab",lambda url: calls.append(url) or True)
    return folder,calls


def test_open_closed_browser_once_and_follow_latest_design(watch):
    base,calls=watch
    mcp=rui_mcp.Session()
    for name in ("First UI","Second UI"):
        mcp.call("rui_new",dict(name=name,template="canvas"))
    assert calls==["http://127.0.0.1:5173/#canvas/first-ui"]
    dest=follow.read(base/"target.json")
    assert Path(dest["id"]).name=="second-ui.json" and dest["pageId"]=="main"


def test_active_viewer_in_other_document_switches_page_without_new_tab(watch):
    base,calls=watch
    (base/"viewer.json").write_text(json.dumps(dict(at=time.time(),open=True)))
    obj=rui_mcp.Session().call("rui_new",dict(name="Focus",template="canvas"))[0]
    assert follow.handoff(obj["path"],"Red","second")
    target=follow.read(base/"target.json")
    assert target["pageId"]=="second" and target["thread"]=="Red"
    assert follow.handoff(obj["path"],"Blue","second")
    assert follow.read(base/"target.json")["key"]==target["key"]
    assert not calls


@pytest.mark.parametrize("settings",['{}','{"enabled":false,"port":5173}','not json','{"enabled":true,"port":"1234"}',
                                     '{"enabled":true,"port":80}','{"enabled":true,"port":70000}'])
def test_disabled_or_invalid_settings_cannot_launch(watch,settings):
    base,calls=watch
    (base/"settings.json").write_text(settings)
    rui_mcp.Session().call("rui_new",dict(name="Inactive",template="canvas"))
    assert not calls and not (base/"target.json").exists()


def test_only_own_designs_and_safe_pages(watch):
    base,calls=watch
    doc=core.new("Safe","canvas")["path"]
    assert not follow.handoff(doc, "Mira", "../one",new=True)
    assert not follow.handoff(Path(core.TEMPLATES_DIR)/"canvas.json", "Mira",new=True)
    assert not follow.handoff(doc,"Mira")
    assert not calls and not (base/"target.json").exists()


def test_start_server_without_shell_then_open_local_editor(watch,monkeypatch,tmp_path):
    import types
    _,calls=watch
    monkeypatch.setattr(core,"ROOT",str(tmp_path))
    vite=tmp_path/"app/node_modules/vite/bin/vite.js"
    vite.parent.mkdir(parents=True)
    vite.touch()
    procs=[]
    monkeypatch.setattr(follow,"running",lambda port:bool(procs))
    monkeypatch.setattr(follow.shutil,"which",lambda cmd:"node")
    monkeypatch.setattr(follow.subprocess,"Popen",lambda args,**opts:procs.append((args,opts)) or types.SimpleNamespace(poll=lambda:None))
    assert follow.launch(5173,"new")
    args,opts=procs[0]
    assert args==["node",str(vite),"--host","127.0.0.1","--port","5173","--strictPort"]
    assert not opts.get("shell") and calls==["http://127.0.0.1:5173/#canvas/new"]
