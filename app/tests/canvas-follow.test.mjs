import test from "node:test";
import assert from "node:assert/strict";
import {mkdtemp,realpath,writeFile,readFile,readdir,rm} from "node:fs/promises";
import path from "node:path";
import os from "node:os";
import {stageDraft, liveRows} from "../src/canvas/liveBuild.ts";
import {drawingView,followCamera,uncover} from "../src/canvas/liveScene.ts";
import {aimOf,peerPoint,previewOf} from "../src/canvas/livePreview.ts";
import {tree,paintOrder,layerPlacement} from "../src/canvas/model.ts";
import {watchCanvas} from "../server/canvasFollow.ts";

const box=(id,children=[])=>({id,name:id,className:"Frame",children});
test("Peer preview carries primitive menu state and anchors to the receiving layout",()=>{
 const data={revision:"rev",values:{current:"settings",section:"audio",amount:3,sound:true}};
 assert.deepEqual(previewOf({...data,commands:["no"]}),data);
 assert.equal(previewOf({revision:"rev",values:{bad:{}}}),undefined);
 assert.equal(previewOf({revision:"rev",values:{constructor:"x"}}),undefined);
 assert.equal(aimOf({id:"hidden",u:Infinity,v:.1}),undefined);
 const aim=aimOf({id:"up",u:.5,v:.25}),frames=new Map([["up",{x:100,y:120,w:90,h:60}]]);
 assert.deepEqual(peerPoint(aim,[500,600],frames),[145,135]);
 assert.equal(peerPoint(aim,[500,600],new Map()),undefined);
});
test("Camera reserves space for floating controls and keeps visible targets still",()=>{
 const box={x:1180,y:670,w:240,h:60},camera=followCamera({x:0,y:0,z:3},box,800,500);
 assert.ok(camera.x+(box.x+box.w)*camera.z<=753);
 assert.ok(camera.y+(box.y+box.h)*camera.z<=403);
 assert.equal(followCamera(camera,box,800,500),undefined);
});
test("Only the temporary viewing surface suppresses a covering panel and its children",()=>{
 const doc={root:{className:"ScreenGui",id:"screen",children:[box("behind"),box("work",[box("own")]),box("modal",[box("close")]),box("side")]}};
 const scene=tree(doc),elements=[...scene.keys()].map(id=>({dataset:{ruiId:id},removeAttribute(){delete this.dataset.liveObstacle}}));
 const host={querySelectorAll:selector=>selector==="[data-live-obstacle]"?elements.filter(e=>"liveObstacle" in e.dataset):elements};
 const boxes=new Map(elements.map(({dataset:{ruiId:id}})=>[id,{x:id==="side"?200:0,y:0,w:100,h:100}]));
 uncover(host,scene,["work"],boxes);
 assert.deepEqual(elements.filter(e=>"liveObstacle" in e.dataset).map(e=>e.dataset.ruiId),["modal","close"]);
 uncover(host,scene,["modal"],boxes);
 assert.equal(host.querySelectorAll("[data-live-obstacle]").length,0);
});
const input={root:{id:"main",className:"ScreenGui",children:[box("old")]}};
const create=(id,parent="main")=>({op:"create",id,parent,node:box(id)});
const brush={thread:"Lina",color:"#1234ab",key:"1",steps:[create("cover"),create("label","cover"),
  {op:"symbol",id:"album",action:"insert",role:"instance",node:box("album",[box("icon")]),parent:"cover"},
  {op:"edit",id:"icon",parent:"album",node:{...box("icon"),name:"Mond"}},
  {op:"remove",id:"old"}]};

test("Each live row matches its step without disclosing future children",()=>{
 const expected=[["main","old","cover"],["main","old","cover","label"],
   ["main","old","cover","label","album","icon"]];
 for(const [index,ids] of expected.entries()){
   const draft=stageDraft(input,[brush],[index]);
   assert.deepEqual([...tree(draft).keys()],ids);
   const [active]=liveRows({brushes:[brush],indices:[index],draft});
   assert.equal(active.id,brush.steps[index].id);
   assert.equal(active.step,index+1);
   assert.equal(active.name,"Lina");
   assert.equal(active.color,brush.color);
   if(index===2)assert.equal(active.kind,"Instanz");
 }
 assert.equal(input.root.children.length,1);
});

test("Nested instance edits and removals appear at the same time as the gesture",()=>{
 const draft=stageDraft(input,[brush],[3]);
 assert.equal(tree(draft).get("icon").node.name,"Mond");
 assert.equal(brush.steps[2].node.children[0].name,"icon");
 assert.ok(tree(stageDraft(input,[brush],[4])).has("old"));
 assert.ok(!tree(stageDraft(input,[brush],[5])).has("old"));
 assert.deepEqual(liveRows({brushes:[brush],indices:[5]}),[]);
});

test("A hidden submenu is previewed with its own route, layout rules and nested switch",()=>{
 const nav=structuredClone(input);
 nav.state={variables:{screen:{type:"string",default:"main"},show:{type:"boolean",default:false}}};
 const map=value=>({$state:"screen",map:{cases:[{when:value,value:true}],default:false}});
 nav.root.children[0].properties={Visible:map("main")};
 const steps=[create("map"),create("drawer","map"),create("play","drawer"),create("next","drawer")];
 steps[0].node.properties={Visible:map("sectors")};
 steps[1].node.properties={Visible:{$state:"show"}};
 const context={links:{main:"style"},stylesheets:[{id:"style",rules:[{id:"late-position"}]}],
   queries:{main:[{className:"StyleQuery",id:"mobile",name:"Phone"}]},assets:[{id:"ship"}]};
 const batch={...brush,context,steps};
 const snapshot=stageDraft(nav,[batch],[2]);
 assert.equal(snapshot.root.styleLink,"style");
 assert.equal(snapshot.stylesheets[0].rules[0].id,"late-position");
 assert.equal(tree(snapshot).get("mobile").node.name,"Phone");
 assert.equal(tree(snapshot).has("next"),false);
 const view=drawingView(snapshot,["play"]);
 const preview=view.project(snapshot);
 assert.equal(view.title,"map");
 assert.equal(preview.state.variables.screen.default,"sectors");
 assert.equal(preview.state.variables.show.default,true);
 assert.equal(snapshot.state.variables.screen.default,"main");
 assert.equal(nav.state.variables.show.default,false);
 assert.equal(nav.root.styleLink,undefined);
 assert.equal(drawingView(snapshot,["old"]).project(snapshot).state.variables.screen.default,"main");
});

test("Equal-depth siblings use the final tie order from their first visible frame",()=>{
 const b={...brush,orders:{main:["below","old","above"]},steps:[create("above"),create("below")]};
 const ids=i=>stageDraft(input,[b],[i]).root.children.map(t=>t.id);
 assert.deepEqual(ids(0),["old","above"]);
 assert.deepEqual(ids(1),["below","old","above"]);
 assert.deepEqual(ids(2),ids(1));
 const changed=stageDraft(input,[{...b,steps:[create("above"),{...create("old"),op:"order",index:1}]}],[1]);
 assert.deepEqual(changed.root.children.map(t=>t.id),["above","old"]);
});

test("Layer arrows cross Z levels without changing siblings, rules or modifiers",()=>{
 const [front,mid,back]=["front","mid","back"].map(id=>box(id));
 front.properties={ZIndex:9};back.properties={ZIndex:1};
 const parent=box("root",[front,{className:"UICorner",id:"corner"},back,mid]);
 const boxes=new Map([["mid",{sources:{ZIndex:{value:5}}}]]);
 assert.deepEqual(paintOrder(parent.children,boxes),[back,mid,front]);
 assert.deepEqual(layerPlacement(mid,parent,front,true,boxes),[{op:"order",id:"mid",index:1},{op:"edit",id:"mid",z:9}]);
 assert.deepEqual(layerPlacement(front,parent,mid,false,boxes),[{op:"order",id:"front",index:2},{op:"edit",id:"front",z:5}]);
 assert.deepEqual(parent.children.map(n=>n.id),["front","corner","back","mid"]);
});

test("Two actors advance independently, including new screens",()=>{
 const second={key:"2",thread:"Nora",steps:[{op:"create",id:"alt",node:{id:"alt",className:"ScreenGui"}},create("new","alt")]};
 const brushes=[brush,second],indices=[1,0];
 const draft=stageDraft(input,brushes,indices);
 assert.deepEqual([...tree(draft).keys()],["main","old","cover","label","alt"]);
 assert.deepEqual(liveRows({brushes,indices}).map(r=>r.id),["label","alt"]);
 assert.ok(tree(stageDraft(input,brushes,[1,1])).has("new"));
});

test("The local viewer only receives known fresh documents and honours Live off",async t=>{
 const repo=await realpath(await mkdtemp(path.join(os.tmpdir(),"swissui-watch-")));
 t.after(()=>rm(repo,{recursive:true,force:true}));
 const dir=path.join(repo,"out","canvas-follow");
 const request={tab:"11111111-2222-3333-4444-555555555555",enabled:true,setup:true};
 const id=path.join(repo,"documents","test.json"),docs=new Map([[id,{}]]);
 const target={at:Date.now()/1000,key:"a".repeat(32),pageId:"main",id,thread:"Test"};
 const notify=()=>watchCanvas(repo,docs,request,5173);
 assert.deepEqual(await notify(),{});
 for(const [k,v] of [["id",path.join(repo,"documents","unknown.json")],["pageId",".."],["at",target.at-60]]){
   await writeFile(path.join(dir,"target.json"),JSON.stringify({...target,[k]:v}));
   assert.deepEqual(await notify(),{});
 }
 await writeFile(path.join(dir,"target.json"),JSON.stringify(target));
 assert.deepEqual(await notify(),{target});
 request.enabled=false;
 assert.deepEqual(await notify(),{});
 assert.equal(JSON.parse(await readFile(path.join(dir,"settings.json"))).enabled,false);
});

test("Concurrent viewer setup publishes complete files without stale temporary writes",async t=>{
 const repo=await realpath(await mkdtemp(path.join(os.tmpdir(),"swissui-tabs-")));
 t.after(()=>rm(repo,{recursive:true,force:true}));
 const dir=path.join(repo,"out","canvas-follow");
 const body={tab:"11111111-2222-3333-4444-555555555555",enabled:true,setup:true};
 await Promise.all(Array.from({length:16},()=>watchCanvas(repo,new Map(),body,5173)));
 assert.deepEqual((await readdir(dir)).sort(),["settings.json","viewer.json"]);
 assert.deepEqual(JSON.parse(await readFile(path.join(dir,"settings.json"))),{enabled:true,port:5173});
 assert.equal(JSON.parse(await readFile(path.join(dir,"viewer.json"))).open,true);
});
