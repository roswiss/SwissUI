"""Activity belongs to actual MCP commits, never to browser edits or previews."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai"))
import canvas_activity as activity  # noqa: E402
import rui_canvas as canvas  # noqa: E402
import rui_core as core  # noqa: E402
import rui_mcp  # noqa: E402

spec = importlib.util.spec_from_file_location("activity_bridge", ROOT / "app/server/canvas.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


@pytest.fixture
def edit(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, "ROOT", tmp_path)
    monkeypatch.setattr(core, "approved_projects", lambda:[str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "live", lambda *args,**kwargs:None)
    new = bridge.handle({"action":"new","name":"Test"})
    session = rui_mcp.Session()
    session.handle({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"clientInfo":{"name":"Studio Test"}}})

    def call(*ops, tool="rui_canvas", **fields):
        args = {"path":new["id"], **fields}
        if ops:
            args["ops"] = list(ops)
        return session.call(tool, args)[0]

    call.web = lambda action="open", **kwargs:bridge.handle({"action":action,"id":new["id"],**kwargs})
    call.path = Path(new["id"])
    call.log = canvas.snapshots(call.path) / "activity.json"
    call.initial = new["revision"]
    return call


def frame(key, parent="main-gui", **kwargs):
    return {"op":"create","id":key,"parent":parent,"type":"frame","size":[20,30],**kwargs}


def test_activity_filters_session_metadata_and_orders_generated_layers(edit):
    assert edit.web()["activity"] == []
    start = int(time.time()*1000)
    first = edit(frame("box", radius=6),
                 frame("title", "box", type="text", name="Confidential caption", text="Private message"),
                 {"op":"edit","id":"title","text":"Sensitive content"})
    second = edit({"op":"duplicate","id":"box","newId":"sample"}, thread="Workstream",
                  agent="  Farben\n Team  ", cursorColor="#aA22FE")
    third = edit({"op":"edit","id":"title","text":"Changed"}, thread="Typesetting", cursorColor="blue")
    rows = edit.web(knownRevision=edit.initial)["activity"]
    assert rows == edit.web()["activity"] == edit(tool="rui_inspect")["activity"]
    assert "activity" not in edit(tool="rui_inspect", activity=False)
    assert [r["ids"] for r in rows] == [["box","title"],["sample","sample-title"],["title"]]
    assert [r["thread"] for r in rows] == ["Studio Test","Farben Team","Typesetting"]
    assert [r["pageId"] for r in rows] == ["main"]*3
    assert [r.get("cursorColor") for r in rows] == [None,"#aA22FE",None]
    assert [r["previous"] for r in rows] == [edit.initial,first["revision"],second["revision"]]
    assert [r["revision"] for r in rows] == [first["revision"],second["revision"],third["revision"]]
    assert start <= rows[0]["time"] <= rows[-1]["time"] <= int(time.time()*1000)
    stored = edit.log.read_text(encoding="utf8")
    assert not any(term in stored for term in ("Confidential","Private","Sensitive","Changed","Workstream"))
    assert all(set(r) <= {"ids","thread","time","previous","revision","pageId","cursorColor"} for r in rows)


def test_web_dry_run_errors_noop_and_restore_do_not_emit_activity(edit):
    assert not edit(frame("box"), dryRun=True, agent="Preview")["written"]
    invalid = edit(frame("box",properties={"FakeProperty":1}))
    assert not invalid["written"]
    with pytest.raises(core.RuiError):
        edit({"op":"remove","id":"unknown"})
    assert not edit.log.exists()
    manual = edit.web("save", revision=edit.initial, agent="Pretend", thread="Pretend", ops=[frame("manual")])
    assert manual["written"] if "written" in manual else manual["revision"] != edit.initial
    assert manual["activity"] == [] and not edit.log.exists()
    committed = edit(frame("box"), thread="Real")
    assert not edit({"op":"resize","id":"box","size":[20,30]},thread="Noop")["written"]
    with pytest.raises(core.RuiError):
        edit(frame("conflict"), revision=edit.initial)
    response = edit.web("restore", revision=committed["revision"], version=manual["revision"])
    assert [e["thread"] for e in response["activity"]] == ["Real"]
    assert response["activity"] == edit.web()["activity"]


def test_page_and_import_context_reaches_nested_transactions(edit, tmp_path):
    edit({"op":"page","action":"create","name":"Internal page name","id":"other"})
    frame_node = {"id":"7:3","type":"FRAME","name":"Confidential",
                  "absoluteBoundingBox":{"x":2,"y":7,"width":100,"height":32}}
    direct = edit(tool="rui_figma_import", parent="main-gui", pageId="other", node=frame_node, thread="A")
    source = tmp_path / "sample.json"
    source.write_text(json.dumps(frame_node))
    assert edit(tool="rui_fig_file", file=str(source))["ok"]  # Catalogue only.
    nested = edit(tool="rui_fig_file", file=str(source), parent="main-gui", thread="B",
                  agent="Parser", cursorColor="#ABCDEF")
    rows = edit.web()["activity"]
    assert [e["pageId"] for e in rows] == ["other","other","main"]
    assert rows[1]["thread"] == "A" and rows[1]["ids"] == [direct["mapping"]["7:3"]]
    assert rows[2]["thread"] == "Parser" and rows[2]["ids"] == [nested["mapping"]["7:3"]]
    assert rows[2]["cursorColor"] == "#ABCDEF"
    assert "Confidential" not in edit.log.read_text(encoding="utf8")
    assert "Internal page name" not in edit.log.read_text(encoding="utf8")


def test_bad_or_unavailable_log_cannot_break_commits(edit, monkeypatch):
    edit(frame("a"))
    edit.log.write_bytes(b"{broken")
    assert edit.web()["activity"] == []
    accepted = edit(frame("b"))
    assert [r["ids"] for r in activity.read(edit.path)] == [["b"]]
    raw = edit.log.read_bytes()
    original = canvas.atomic

    def reject_optional_file(path, data):
        if Path(path) == edit.log:
            raise OSError("Unavailable log")
        original(path,data)

    monkeypatch.setattr(canvas,"atomic",reject_optional_file)
    saved = edit(frame("c"), revision=accepted["revision"])
    assert saved["written"] and saved["revision"] == canvas.digest(edit.path.read_bytes())
    assert edit.log.read_bytes() == raw
    edit.log.write_bytes(b" "*(activity.MAX_BYTES+1))
    assert edit.web()["activity"] == []


def test_max_entries_and_bytes_keep_most_recent_commits(edit, monkeypatch):
    monkeypatch.setattr(activity,"MAX_EVENTS",3)
    for i in range(5):
        edit(frame(f"box-{i}"))
    assert [r["ids"] for r in activity.read(edit.path)] == [["box-2"],["box-3"],["box-4"]]
    monkeypatch.setattr(activity,"MAX_BYTES",600)
    edit(frame("box-5"))
    edit(frame("box-6"))
    assert edit.log.stat().st_size <= 600
    assert [r["ids"] for r in activity.read(edit.path)] == [["box-5"],["box-6"]]


def test_two_processes_publish_activity_in_document_commit_order(edit, tmp_path):
    # Hold the first writer between replacing the document and recording the event.
    # A second process reads the new revision and must not overtake that event.
    worker = """
import json, sys, time
from pathlib import Path
sys.path.insert(0,'ai')
import canvas_activity as activity, rui_core as core, rui_mcp
base,path,role=sys.argv[1:]
core.approved_projects=lambda:[base]
core.OUT_DIR=str(Path(base)/'out')
core.live=lambda *a,**k:None
marker=Path(base)/'first-written'
if role=='first':
    publish=activity.record
    def slow(*args):
        marker.touch()
        time.sleep(.6)
        publish(*args)
    activity.record=slow
else:
    for _ in range(500):
        if marker.exists(): break
        time.sleep(.01)
    else: raise RuntimeError('First writer never committed')
op={'op':'create','type':'frame','parent':'main-gui','id':role}
result=rui_mcp.Session().call('rui_canvas',{'path':path,'thread':role,'ops':[op]})[0]
print(json.dumps(result))
"""
    processes = [subprocess.Popen([sys.executable,"-B","-c",worker,str(tmp_path),str(edit.path),role],
                                  cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for role in ("first","second")]
    results = [proc.communicate(timeout=20) for proc in processes]
    assert all(proc.returncode == 0 for proc in processes), results
    commits = [json.loads(out) for out,_ in results]
    assert all(result["written"] for result in commits)
    rows = edit.web()["activity"]
    assert [r["thread"] for r in rows] == ["first","second"]
    assert rows[0]["revision"] == rows[1]["previous"] == commits[0]["revision"]
    assert rows[1]["revision"] == commits[1]["revision"]
