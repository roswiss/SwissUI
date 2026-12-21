"""Offline Studio delta tests. Optional Luau execution never connects to a game or installs a plugin."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "studio-plugin"
SRC = PLUGIN / "src"
IMPORTER = ROOT / "e2e/studio/importer.luau"
main = (SRC / "Plugin.server.luau").read_text(encoding="utf-8")
delta = (SRC / "Delta.luau").read_text(encoding="utf-8")


def test_build_bundles_incremental_plugin_without_installing(tmp_path):
    spec = importlib.util.spec_from_file_location("delta_build", PLUGIN / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    doc = ET.parse(build.build(str(tmp_path / "plugin.rbxmx")))
    scripts = {i.findtext("Properties/string"): i.findtext("Properties/ProtectedString") for i in doc.iter("Item")}
    assert scripts["Delta"] == delta
    assert scripts["AIRobloxUIStudio"] == main
    runtime = (ROOT/"export/react-luau/runtime/StudioFx.luau").read_text(encoding="utf-8")
    expected = IMPORTER.read_text(encoding="utf-8").replace('"" -- @SWISSUI_FX@', '[====[' + runtime + ']====]')
    assert runtime in scripts["Importer"] and scripts["Importer"] == expected
    assert "require(script.Delta)" in main
    assert "0.2.5" in scripts["Version"]
    assert scripts["LocalImages"] == (SRC/"LocalImages.luau").read_text(encoding="utf-8")


def test_import_transport_and_guard_order():
    body = main[main.index("local function importCore"):main.index("local function importDoc")]
    assert 'Http.get("/api/doc", { id = id, versioned = "1" })' in body
    assert body.index("not clean(imp)") < body.index("Delta.plan") < body.index("Delta.apply")
    assert body.index("Delta.stage") < body.index("inst.Parent = nil")
    assert "removeImport(" not in body
    assert "removeImport(prev)" not in main
    assert "incrementalImport = true" in main and "localEditProtection = true" in main
    assert main.index("Delta.isSnapshot(imp.id)") < main.index('Http.post("/api/studio/patch"')
    assert 'targetId = imp.id' in main and 'screenIds = screenIds' in main
    assert "not clean(S.imported)" in main


def test_parse_luau_if_stylua_available():
    stylua = os.getenv("SWISSUI_STYLUA") or shutil.which("stylua")
    if stylua and Path(stylua).parent.parent.name == ".aftman":
        # The proxy expects a project-level aftman.toml. Never fetch or configure a tool here.
        versions = sorted((Path(stylua).parent.parent/"tool-storage"/"JohnnyMorganz"/"StyLua").glob("*/StyLua.exe"))
        stylua = str(versions[-1]) if versions else None
    if not stylua:
        pytest.skip("StyLua nicht lokal verfügbar")
    for source in (SRC/"Delta.luau",SRC/"Plugin.server.luau",IMPORTER,ROOT/"export/react-luau/runtime/StudioFx.luau"):
        parsed = subprocess.run([stylua,"--syntax","Luau","-"], input=source.read_bytes(),
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=12)
        assert parsed.returncode == 0, parsed.stderr.decode("utf-8",errors="replace")


JS = """
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
const {LuauState}=await import(pathToFileURL(process.env.SWISSUI_LUAU_WEB));
const vm=await LuauState.createAsync();
try {
  for (const path of process.argv.slice(1)) vm.loadstring(readFileSync(path,'utf8'),path,true);
  const run=vm.loadstring(readFileSync(0,'utf8'),'studio-delta-tests',true);
  await run();
} finally { vm.destroy(); }
"""


def _run(tmp_path, source):
    if os.environ.get("SWISSUI_LUAU_WEB"):
        cmd = ["node","--input-type=module","-e",JS,str(SRC/"Plugin.server.luau"),str(IMPORTER),
               str(SRC/"Delta.luau"),str(SRC/"Serializer.luau")]
        result = subprocess.run(cmd,input=source.encode("utf-8"),capture_output=True,timeout=25)
    elif shutil.which("luau"):
        test = tmp_path/"isolated.luau"
        test.write_text(source,encoding="utf-8")
        result = subprocess.run(["luau",str(test)],capture_output=True,timeout=25)
    else:
        pytest.skip("Optional mit luau oder SWISSUI_LUAU_WEB testen")
    assert result.returncode==0,(result.stdout+result.stderr).decode("utf-8",errors="replace")[-1600:]


def test_transaction_rollback_and_identity(tmp_path):
    _run(tmp_path,"local Delta=(function()\n"+delta+"\nend)()\n"+r"""
local fxDoc = {extensions={["swissui.canvas"]={fx={card={model={spin=2}}}}}}
local plan, reason = Delta.plan({},fxDoc,{},function() end)
assert(plan==nil and reason=="Studio FX changed")
local first={Text="before"}
local fails=setmetatable({}, {__newindex=function() error("assignment failed") end})
local changes={{inst=first,field="Text",value="after",before="before"},
               {inst=fails,field="Size",value=12,before=8}}
assert(not pcall(Delta.apply,changes,function() error("unreachable") end))
assert(first.Text=="before")
table.remove(changes)
assert(not pcall(Delta.apply,changes,function() error("snapshot failed") end))
assert(first.Text=="before")
Delta.apply(changes,function() assert(first.Text=="after") end)
assert(first.Text=="after")
assert(Delta.isSnapshot("C:\\Repo\\.rui-studio\\pages\\ABC.json"))
assert(Delta.isSnapshot(".rui-studio/pages/abc.json"))
assert(not Delta.isSnapshot("C:/Repo/documents/pages/abc.json"))
assert(not Delta.isSnapshot("C:/Repo/.rui-studio/pages-doc/a.json"))
assert(not Delta.same({Visible=false},{}))
local unknown={id="test",className="Frame",properties={Text="x"}}
local duplicate={GetAttribute=function()return "test" end,GetDescendants=function()return {} end}
assert(not pcall(Delta.plan,{root=unknown},{root=unknown},{duplicate,duplicate},function(v)return v end))
""")


# The Luau harness below executes the production Importer, Delta and plugin functions.
# Only the surrounding Studio services, transport, serializer and instance API are simulated.
HARNESS = r"""
local objects={}
local Methods={}
local meta={
    __index=function(self,key)
        if key=="Parent" then return rawget(self,"_parent") end
        return Methods[key]
    end,
    __newindex=function(self,key,value)
        if key~="Parent" then rawset(self,key,value);return end
        local prev=rawget(self,"_parent")
        if prev then table.remove(prev.children,table.find(prev.children,self)) end
        rawset(self,"_parent",value)
        if value then table.insert(value.children,self) end
    end,
}
local Instance={}
function Instance.new(cls)
    if cls=="InvalidClass" then error("Invalid class") end
    local x=setmetatable({ClassName=cls,Name=cls,children={},attrs={},tags={},Archivable=true},meta)
    table.insert(objects,x)
    return x
end
function Methods:IsA(cls)
    return self.ClassName==cls or (cls=="LayerCollector" and self.ClassName=="ScreenGui")
end
function Methods:GetChildren() return table.clone(self.children) end
function Methods:GetTags() return table.clone(self.tags) end
function Methods:GetAttributes() return table.clone(self.attrs) end
function Methods:SetAttribute(key,value) self.attrs[key]=value end
function Methods:GetAttribute(key) return self.attrs[key] end
function Methods:AddTag(v) table.insert(self.tags,v) end
function Methods:GetDescendants()
    local out={}
    for _,child in self.children do
        table.insert(out,child)
        for _,sub in child:GetDescendants() do table.insert(out,sub) end
    end
    return out
end
function Methods:GetFullName() return self.Name end
function Methods:FindFirstChild(name)
    for _,v in self.children do if v.Name==name then return v end end
    return nil
end
function Methods:IsDescendantOf(ancestor)
    local p=self.Parent
    while p do
        if p==ancestor then return true end
        p=p.Parent
    end
    return false
end
function Methods:Destroy()
    for _,child in self:GetChildren() do child:Destroy() end
    self.Parent=nil
    self.destroyed=true
end
local UDim2={new=function(...)return {...}end}
local Color3={fromHex=function(s)return s end}
local game=Instance.new("DataModel")
local StarterGui=Instance.new("StarterGui")
local ReplicatedStorage=Instance.new("ReplicatedStorage")
StarterGui.Parent=game
ReplicatedStorage.Parent=game
local Selection={items={},Get=function(self)return self.items end,Set=function(self,items)self.items=items end}
local RunService={IsRunning=function()return false end}
local ChangeHistoryService={TryBeginRecording=function()return "id" end,FinishRecording=function()end}
local Enum={FinishRecordingOperation={Commit=true,Cancel=false},ZIndexBehavior={Sibling="Sibling"}}
local Serializer={}
function Serializer.encode(v)return v end
function Serializer.properties(inst,flag)
    return {Text=inst.Text,Visible=inst.Visible,Position=inst.Position,BackgroundColor3=inst.BackgroundColor3}
end
function Serializer.snapshot(roots,sheets,rules)
    local out={}
    for _,root in roots do
        for _,n in root:GetDescendants() do
            local id=n:GetAttribute("rui_id")
            if id then out[id]=Serializer.properties(n,false) end
        end
    end
    return out
end
local Http={docs={}}
function Http.get(path,args)
    assert(path=="/api/doc")
    return Http.docs[args.id]~=nil,{document=Http.docs[args.id],revision="current"}
end
function Http.post()error("Transport was not expected") end
local S={docs={},busy=false}
local MARK="rui_doc"
local function log(msg)end
"""


def test_plugin_pipeline_without_studio(tmp_path):
    tools=main[main.index("local function docEntry"):main.index("-- ---------------------------------------------------------------- Liste")]
    _run(tmp_path,HARNESS+"\nlocal Delta=(function()\n"+delta+"\nend)()\nlocal Importer=(function()\n"
         +IMPORTER.read_text(encoding="utf-8")+"\nend)()\n"+tools+r"""
refreshList=function()end
local function doc(value)
    return {schemaVersion=2,target="roblox",meta={name="Test"},root={
        className="ScreenGui",id="root",name="Demo",children={
            {className="TextLabel",name="Label",id="label",properties={Text=value,Visible=true,
              Position={["$type"]="UDim2",value={0,4,0,8}},BackgroundColor3={["$type"]="Color3",value="#000000"}}}
        }
    }}
end
local function menu(page)
    local draft=doc({["$state"]="page",format="Seite {value}",map={
        cases={{when="home",value="100%"},{when="map",value="Karte"}},default="?"}})
    draft.root.children[1].properties.Visible={["$state"]="page",map={
        cases={{when="home",value=false}},default=true}}
    draft.state={variables={page={type="string",default=page}}}
    draft.root.children[1].conditions={MaxSize={["$type"]="Vector2",value={1450,10000}}}
    return draft
end
Http.docs.preview=menu("home")
assert(importDoc("preview"))
local screen=rootsOf("preview")[1]
local title=screen:GetChildren()[1]
assert(title.Text=="Seite 100%" and title.Visible==false and screen.ZIndexBehavior=="Sibling")
Http.docs.preview=menu("map")
local done,reason,deltaInfo=importDoc("preview")
assert(done and deltaInfo.update.mode=="delta" and deltaInfo.update.changed==2,reason)
assert(rootsOf("preview")[1]==screen and title.Text=="Seite Karte" and title.Visible==true)
removeImport("preview")
S.imported=nil
Http.docs.a=doc("A")
Http.docs.b=doc("B")
assert(not importDoc("a","Test","wrong"))
assert(#rootsOf("a")==0)
local ok,msg,info=importDoc("a","Test","current")
assert(S.imported.revision=="current")
assert(ok and info.update.mode=="initial",msg)
local root=rootsOf("a")[1]
local label=root:GetChildren()[1]
Selection.items={label}
Http.docs.a=doc("Neu")
local props=Http.docs.a.root.children[1].properties
props.Position.value[2]=88
props.BackgroundColor3.value="#FF00FF"
props.Visible=false
ok,msg,info=importDoc("a")
assert(ok and info.update.mode=="delta" and info.update.changed==4,msg)
assert(label.Text=="Neu" and label.Position[2]==88 and label.BackgroundColor3=="#FF00FF" and label.Visible==false)
assert(rootsOf("a")[1]==root and root:GetChildren()[1]==label and Selection.items[1]==label)
ok,msg,info=importDoc("a")
assert(ok and info.update.mode=="unchanged" and info.update.changed==0,msg)
label.Text="Lokale Änderung"
Http.docs.a=doc("Extern")
ok,msg,info=importDoc("a")
assert(not ok and info.update.mode=="blocked" and label.Text=="Lokale Änderung",msg)
assert(not importDoc("b"))
assert(not pushChanges().ok)
assert(rootsOf("a")[1]==root and #rootsOf("b")==0)
label.Text="Neu"
local custom=Instance.new("LocalScript")
custom.Parent=root
assert(not importDoc("b"))
custom:Destroy()
label:SetAttribute("extra",42)
assert(not importDoc("a"))
label:SetAttribute("extra",nil)
table.insert(Http.docs.a.root.children,{className="InvalidClass",id="bad"})
assert(not importDoc("a"))
assert(rootsOf("a")[1]==root and label.Parent==root and not label.destroyed and not S.busy)
Http.docs.a.root.children[2]={className="Frame",id="panel"}
ok,msg,info=importDoc("a")
assert(ok and info.update.mode=="rebuild" and info.update.reason,msg)
assert(rootsOf("a")[1]~=root and #rootsOf("a")[1]:GetChildren()==2)
assert(Selection.items[1]==rootsOf("a")[1]:GetChildren()[1])
local path="C:\\design\\.rui-studio\\pages\\abc.json"
Http.docs[path]=doc("Seite")
assert(importDoc(path))
local answer=pushChanges()
assert(not answer.ok and string.find(answer.error,"original page",1,true),answer.error)
assert(not S.busy and #rootsOf(path)==1 and #rootsOf("a")==0)
""")


def test_measure_target_and_ancestor_visibility(tmp_path):
    commands=main[main.index("local function statusInfo"):main.index("local function pollCommands")]
    tools=main[main.index("local function docEntry"):main.index("-- ---------------------------------------------------------------- Liste")]
    _run(tmp_path,HARNESS+"\nlocal Delta=(function()\n"+delta+"\nend)()\nlocal Importer=(function()\n"
         +IMPORTER.read_text(encoding="utf-8")+"\nend)()\n"+tools+r"""
refreshList=function()end
local workspace={CurrentCamera={ViewportSize={X=480,Y=844}}}
local VERSION="test"
local widget={Enabled=false}
local function aiAllowed()return true end
""" +commands+ r"""
Http.docs.a={meta={name="Test"},root={id="main",className="ScreenGui",name="Menu",
    properties={Enabled=true},children={{id="box",className="Frame",properties={Visible=false},
    children={{id="input",className="TextBox",properties={Text="Test",Visible=true}}}}}}}
local imported=runCommand({action="import",doc="a"})
assert(imported.ok and imported.update.mode=="initial")
local status=statusInfo()
assert(status.imported.id=="a" and status.capabilities.incrementalImport and not status.imported.readOnly)
local label=findByRuiId("input",rootsOf("a"))
local frame=label.Parent
local supers=Methods.IsA
function Methods:IsA(cls)
    if cls=="GuiObject" then return self.ClassName=="TextBox" or self.ClassName=="Frame" end
    return supers(self,cls)
end
function Methods:GetStyled(prop)
    if prop=="Visible" or prop=="Enabled" then return self[prop] end
    if prop=="BackgroundColor3" or prop=="TextColor3" then return {ToHex=function()return "FFFFFF" end} end
    if prop=="FontFace" then return {Family="Gotham",Weight={Name="Bold"}} end
    if prop=="CornerRadius" then return nil end
    return 12
end
for _,v in {label,frame} do
    v.AbsolutePosition={X=1,Y=2}
    v.AbsoluteSize={X=10,Y=10}
    v.TextBounds={X=5,Y=6}
end
local data=runCommand({action="measure"})
assert(data.revision=="current" and not runCommand({action="measure",expectedRevision="stale"}).ok)
assert(data.ok and data.targetId=="a" and data.playing==false and data.screenIds[1]=="main")
assert(data.viewport[1]==480 and data.viewport[2]==844)
local item=data.elements[2]
assert(item.id=="input" and item.text=="Test" and item.tbH==6)
assert(item.screen=="main" and item.visible and not item.effectiveVisible)
frame.Visible=true
assert(runCommand({action="measure"}).elements[2].effectiveVisible)
frame.Parent.Enabled=false
assert(not runCommand({action="measure"}).elements[2].effectiveVisible)
label.Text="lokal"
assert(not runCommand({action="remove"}).ok and #rootsOf("a")==1)
label.Text="Test"
frame.Visible=false
frame.Parent.Enabled=true
local path="C:\\Projekt\\.rui-studio\\pages\\abc.json"
Http.docs[path]={meta={name="Interne Seite"},root={id="internal",className="ScreenGui",name="Seite",
    children={{id="content",className="TextLabel",properties={Text="Plus"}}}}}
assert(#S.docs==0)
assert(not runCommand({action="import",doc=path,expectedRevision="stale"}).ok)
local snapshot=runCommand({action="import",doc=path,expectedRevision="current"})
assert(snapshot.ok and statusInfo().imported.id==path and statusInfo().imported.readOnly,snapshot.error)
local original=findByRuiId("content",rootsOf(path))
Http.docs[path]={meta={name="Interne Seite"},root={id="internal",className="ScreenGui",name="Seite",
    children={{id="content",className="TextLabel",properties={Text="Delta"}}}}}
local again=runCommand({action="import",doc=path})
assert(again.ok and again.update.mode=="delta" and original.Text=="Delta",again.error)
assert(original==findByRuiId("content",rootsOf(path)) and #S.docs==0)
assert(not runCommand({action="push"}).ok)
""")
