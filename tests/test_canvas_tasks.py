"""MCP-level tests with isolated documents, local queue, subprocesses and clock."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import rui_canvas as canvas
import rui_core as core
import rui_mcp
import canvas_tasks as tasks


def layer(key, parent="main-gui", kind="frame", **extra):
    return {"op":"create","id":key,"parent":parent,"type":kind,"size":[160,70],"position":[4,8],**extra}


def update(key, **extra):
    return dict(op="edit",id=key,**extra)


@pytest.fixture
def mcp(tmp_path,monkeypatch):
    p = tmp_path / "design.json"
    p.write_bytes((AI/"templates"/"canvas.json").read_bytes())
    monkeypatch.setattr(core,"approved_projects",lambda:[str(tmp_path)])
    monkeypatch.setattr(core,"OUT_DIR",str(tmp_path/"out"))
    monkeypatch.setattr(core,"live",lambda *a,**kw:None)
    session = rui_mcp.Session()
    def invoke(action=None, *, tool="rui_tasks", reject=False, **args):
        raw = p.read_bytes()
        if action:
            args["action"] = action
        result = session.handle({"id":1,"jsonrpc":"2.0","method":"tools/call","params":{
            "name":tool,"arguments":dict(path=str(p),**args)}})["result"]
        msg = result["content"][0]["text"]
        assert result["isError"] is reject, msg[:500]
        assert "Traceback" not in msg
        if tool=="rui_tasks" or reject or args.get("dryRun"):
            assert p.read_bytes()==raw
        if reject:
            return msg
        answer = json.loads(msg)
        assert answer.get("ok",True),answer
        return answer

    invoke.p = p
    invoke.file = canvas.snapshots(p)/"tasks.json"
    invoke.draw = lambda *ops,**args: invoke(tool="rui_canvas", animate=False, ops=list(ops),**args)
    invoke.queue = lambda **args: invoke("list",**args)["tasks"]
    invoke.setup = lambda: invoke.draw(layer("box"),layer("label","box","text",text="Start"),layer("other"))
    def take(**scope):
        invoke("create",taskId="test",title="Arbeit",**({"scope":scope} if scope else {}))
        return dict(taskId="test",lease=invoke("claim",session="Lokal",taskId="test")["lease"])
    invoke.take = take
    return invoke


def test_registered_queue_dependencies_and_private_lease(mcp):
    assert [t["name"] for t in rui_mcp.TOOLS].count("rui_tasks")==1
    assert mcp.queue()==[]
    first = mcp("create",title="Layout",brief="Links ausrichten")["task"]["taskId"]
    mcp("create",taskId="verify",title="Prüfen",dependsOn=[first])
    assert mcp.queue()[1]["status"]=="blocked" and mcp.queue()[1]["waitingFor"]==[first]
    mcp("claim",session="B",taskId="verify",reject=True)
    answer = mcp("claim",session="Arbeit A")
    assert answer["task"]["taskId"]==first
    lease = answer["lease"]
    assert lease not in mcp.file.read_text(encoding="utf-8")
    assert "_hash" not in str(mcp.queue()) and lease not in str(mcp.queue())
    assert mcp("claim",session="B")["task"] is None
    mcp("claim",session="Arbeit A",taskId=first,reject=True)
    for action in ("finish","cancel","heartbeat"):
        mcp(action,taskId=first,lease="0"*64,reject=True)
    mcp("finish",taskId=first,lease=lease,note="Bereit")
    assert mcp.queue()[0]["note"]=="Bereit"
    assert mcp("claim",session="B")["task"]["taskId"]=="verify"
    mcp("finish",taskId=first,lease=lease,reject=True)


def test_expiry_heartbeat_reassignment_and_old_key(mcp,monkeypatch):
    now = [1_000_000]
    monkeypatch.setattr(tasks,"_now",lambda:now[0])
    mcp("create",taskId="job",title="Aufgabe")
    first = mcp("claim",session="A",ttlSeconds=30)
    now[0] += 29_000
    beat = mcp("heartbeat",taskId="job",lease=first["lease"],ttlSeconds=60)
    assert beat["task"]["expiresAt"]==now[0]+60_000 and "lease" not in beat
    now[0] += 59_999
    assert mcp("claim",session="B")["task"] is None
    now[0] += 1
    assert mcp.queue()[0]["status"]=="queued"
    mcp("heartbeat",taskId="job",lease=first["lease"],reject=True)
    mcp("cancel",taskId="job",lease=first["lease"],reject=True)
    second = mcp("claim",session="A",taskId="job")
    assert second["lease"] != first["lease"]
    assert second["task"]["attempts"]==2
    mcp.draw(layer("x"),taskId="job",lease=first["lease"],reject=True)
    mcp.draw(layer("x"),taskId="job",lease=second["lease"])


def test_cancel_propagates_only_to_dependents(mcp):
    owner = mcp.take()
    for key,dep in (("a","test"),("b","a"),("c","test")):
        mcp("create",taskId=key,title=key,dependsOn=[dep])
    mcp("create",taskId="independent",title="Zweite Aufgabe")
    assert mcp("cancel",note="Stopp",**owner)["cancelled"]==["test","a","b","c"]
    assert all(t["status"]=="cancelled" for t in mcp.queue()[:-1])
    mcp.draw(layer("x"),reject=True,**owner)
    mcp("create",taskId="d",title="d",dependsOn=["b"],reject=True)
    mcp("cancel",taskId="independent")
    assert mcp("claim",session="A")["task"] is None


def test_scope_effective_fields_and_atomic_rejection(mcp):
    mcp.setup()
    auth = mcp.take(ids=["box"],fields=["Text","TextSize"])
    mcp.draw(update("label",text="Hallo",fontSize=20),dryRun=True,**auth)
    mcp.draw(update("label",properties={"Text":"Neu"}),**auth)
    for op in (update("other",text="Y"),update("label",fill="#EEEEEE"),
               update("label",properties={"TextColor3":{"$type":"Color3","value":"#EEEEEE"}}),
               update("label",events={}),update("label",name="Andere Ebene"),
               dict(op="move",id="label",dx=4),layer("extra","box"),dict(op="remove",id="label"),
               dict(op="sheet",value={"id":"new","name":"Extra","role":"tokens"})):
        mcp.draw(update("label",text="Nicht schreiben"),op,reject=True,**auth)
    mcp.draw(update("label",text="Ignorieren"),update("label",properties={"Visible":False}),
             update("label",properties={"Visible":None}),reject=True,**auth)
    mcp.draw(update("label",text="Kein Zugriff"),taskId="test",reject=True)
    mcp.draw(update("label",text="Kein Zugriff"),lease=auth["lease"],reject=True)
    mcp.draw(update("label",text="Kein Zugriff"),taskId="test",lease="0"*64,reject=True)
    assert mcp(tool="rui_inspect",ids=["label"])["layers"][0]["properties"]["Text"]=="Neu"


def test_structural_scope_reparent_and_new_children(mcp):
    mcp.setup()
    auth = mcp.take(ids=["box"])
    mcp.draw(layer("child","box"),layer("subchild","child"),update("subchild",fill="#113355"),**auth)
    mcp.draw(dict(op="duplicate",id="child",newId="copied"),**auth)
    mcp.draw(dict(op="remove",id="copied"),**auth)
    for op in (dict(op="reparent",id="child",parent="other"),
               dict(op="reparent",id="other",parent="box"),
               dict(op="remove",id="box"),layer("foreign","other"),
               dict(op="duplicate",id="other",newId="copied",parent="box"),
               dict(op="page",action="create",id="extra",name="Test"),
               dict(op="collection",action="create",collection="all"),
               update("child",locked=True)):
        mcp.draw(op,reject=True,**auth)
    mcp.draw(dict(op="remove",id="box"))
    mcp.draw(update("other",name="X"),reject=True,**auth)


def test_master_update_cannot_change_unassigned_instance(mcp):
    mcp.setup()
    mcp.draw(dict(op="symbol",action="define",id="box"),
             dict(op="symbol",action="insert",id="copy",master="box",parent="other"))
    auth=mcp.take(ids=["box"],fields=["Text"])
    error=mcp.draw(update("label",text="Geändert"),dryRun=True,reject=True,**auth)
    assert "copy-label" in error
    mcp.draw(update("label",text="Geändert"),reject=True,**auth)
    copy = mcp("create",title="Instanz",scope={"ids":["copy"],"fields":["Text"]})["task"]
    lease = mcp("claim",session="B",taskId=copy["taskId"])["lease"]
    mcp.draw(update("copy-label",text="Eigen"),taskId=copy["taskId"],lease=lease)
    mcp.draw(update("label",text="Jetzt lokal begrenzt"),**auth)
    assert mcp(tool="rui_inspect",ids=["copy-label"])["layers"][0]["properties"]["Text"]=="Eigen"


def test_document_and_page_isolation(mcp,tmp_path):
    mcp.setup()
    mcp.draw(dict(op="page",action="duplicate",id="copy",name="Zweite Seite"))
    auth=mcp.take()
    assert mcp.queue(pageId="copy")==[]
    mcp("create",title="Prüfung",pageId="copy",dependsOn=["test"],reject=True)
    mcp.draw(update("label",text="X"),pageId="copy",reject=True,**auth)
    mcp.draw(dict(op="page",action="rename",id="copy",name="X"),reject=True,**auth)
    p=tmp_path/"copy.json"
    p.write_bytes(mcp.p.read_bytes())
    with pytest.raises(core.RuiError):
        canvas.transaction(dict(path=str(p),ops=[update("label",text="X")],**auth))
    mcp.draw(update("label",text="Lokal"),**auth)


def test_cancel_between_validation_and_atomic_commit(mcp,monkeypatch):
    auth=mcp.take()
    original=core.validate_document
    def cancel(*args,**kwargs):
        result=original(*args,**kwargs)
        mcp("cancel",**auth)
        return result
    monkeypatch.setattr(core,"validate_document",cancel)
    mcp.draw(layer("x"),reject=True,**auth)
    assert mcp.queue()[0]["status"]=="cancelled"


def test_invalid_input_and_malformed_queue_do_not_overwrite(mcp):
    for kwargs in (dict(taskId="../bad"),dict(dependsOn=["no"]),dict(scope={}),
                   dict(scope={"ids":[]}),dict(scope={"fields":["*"]}),dict(scope={"ids":["missing"]}),
                   dict(scope={"ids":["main-gui"],"field":["Text"]}),dict(scope={"fields":[[]]})):
        mcp("create",title="Test",reject=True,**kwargs)
    mcp("create",title="Demo")
    mcp("claim",session="",reject=True)
    mcp("claim",session="X",ttlSeconds=True,reject=True)
    mcp("claim",session="X",ttlSeconds=999999,reject=True)
    assert mcp.queue()[0]["status"]=="queued"
    mcp.file.write_text("kaputt",encoding="utf-8")
    mcp("create",title="Y",reject=True)
    assert mcp.file.read_text(encoding="utf-8")=="kaputt"


def test_two_processes_can_only_claim_once(mcp):
    mcp("create",taskId="race",title="Ein Auftrag")
    script = """
import sys, json, os
sys.path.insert(0,sys.argv[1])
import rui_core as core
import canvas_tasks as tasks
folder=os.path.dirname(sys.argv[2])
core.approved_projects=lambda:[folder]
core.OUT_DIR=os.path.join(folder,'out')
print('ready',flush=True)
sys.stdin.readline()
answer=tasks.dispatch('rui_tasks',{'path':sys.argv[2],'action':'claim','session':sys.argv[3]})
print(json.dumps(answer))
"""
    def start(name):
        return subprocess.Popen([sys.executable,"-B","-c",script,str(AI),str(mcp.p),name],
                                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    with start("A") as a, start("B") as b:
        for proc in (a,b):
            assert proc.stdout.readline().strip()=="ready"
        for proc in (a,b):
            proc.stdin.write("\n")
            proc.stdin.flush()
        results=[]
        for proc in (a,b):
            out,err=proc.communicate(timeout=20)
            assert proc.returncode==0,err
            results.append(json.loads(out))
    assert sum("lease" in r for r in results)==1
    assert sum(r["task"] is None for r in results)==1
    assert mcp.queue()[0]["attempts"]==1


def test_skips_orphaned_subtree_without_starving_ready_jobs(mcp):
    mcp.setup()
    mcp("create",taskId="first",title="Layout",scope={"ids":["box"]})
    mcp("create",taskId="other",title="Bereit",scope={"ids":["other"]})
    mcp.draw(dict(op="remove",id="box"))
    assert mcp.queue()[0]["status"]=="blocked"
    assert mcp.queue()[0]["missingIds"]==["box"]
    mcp("claim",session="A",taskId="first",reject=True)
    assert mcp("claim",session="B")["task"]["taskId"]=="other"


def test_fields_without_roots_cover_page_but_keep_structural_and_global_changes_out(mcp):
    mcp.setup()
    auth=mcp.take(fields=["Position","Size","TextTransparency"])
    mcp.draw(dict(op="move",id="other",dx=6),dict(op="resize",id="box",size=[300,120]),
             update("label",opacity=.5),**auth)
    mcp.draw(update("box",opacity=1),reject=True,**auth)
    mcp.draw(dict(op="group",id="all",ids=["box","other"]),reject=True,**auth)
    mcp.draw(dict(op="state",value={"variables":{}}),reject=True,**auth)


def test_user_lock_and_queue_are_independent(mcp):
    mcp.setup()
    auth=mcp.take(ids=["box"])
    mcp.draw(update("box",locked=True))
    mcp.draw(update("box",locked=False),update("label",text="Falsch"),reject=True,**auth)
    mcp.draw(update("label",text="Falsch"),reject=True,**auth)
    assert mcp(tool="rui_inspect",ids=["label"])["layers"][0]["lockedBy"]=="box"
    mcp.draw(update("box",locked=False))
    mcp.draw(update("label",text="Richtig"),**auth)
