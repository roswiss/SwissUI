import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import { importScene, toScene, infer, templates, benchmark, structuralScore } from "../src/reference/scene.ts";
import { arrange, validateTree } from "../src/reference/layout.ts";
import { presets, slice } from "../src/reference/model.ts";
import { compareViews, tokens, prompt, repair } from "../src/reference/brief.ts";
import { roblox } from "../src/reference/roblox.ts";

const p={width:400,height:200,data:new Uint8ClampedArray(400*200*4).fill(255)};
const panel={x:20,y:50,w:180,h:60};
const design=items=>({width:400,height:200,background:"#ffffff",gap:12,adaptive:true,items});
const scene={version:1,image:{width:800,height:400},nodes:[
  {id:"title",kind:"text",parent:"btn-buy",text:"Buy",z:2,box:[180,140,100,40]},
  {id:"buttons",kind:"group",parent:null,layout:"list-horizontal",z:1,box:[0,0,800,400]},
  {id:"btn-buy",kind:"panel",parent:"buttons",z:1,box:[40,100,360,120]},
  {id:"brand",kind:"slot",slot_kind:"icon",parent:"btn-buy",protected:true,description:"Markenzeichen",z:1,box:[60,110,80,80]}
]};

test("Szenenimport skaliert und erhält Eltern, Reihenfolge, Gruppe und Schutzstatus",()=>{
  const items=importScene(p,scene);
  assert.deepEqual(items.map(v=>v.kind),["action","panel","text"]);
  assert.equal(items[0].w,180);
  assert.equal(items[2].parent,items[0].id);
  assert.equal(items[1].locked,true);
  const again=importScene(p,toScene(p,items));
  assert.deepEqual(again.map(v=>[v.ref,v.kind,v.section,v.pattern,v.locked]),items.map(v=>[v.ref,v.kind,v.section,v.pattern,v.locked]));
  const desc=prompt(design(items),{...items[1],description:"Blaue Blüte"});
  assert.match(desc,/Blaue Blüte/);
  assert.doesNotMatch(desc,/Markenzeichen/);
  assert.equal(roblox(design(items),390,844,"assets").assets.length,0);
});

test("Zyklen, falsche Seitenverhältnisse und doppelte IDs werden abgewiesen",()=>{
  const broken=structuredClone(scene);
  broken.nodes[1].parent="btn-buy";
  assert.throws(()=>importScene(p,broken),/zyklisch/);
  assert.throws(()=>importScene(p,{...scene,image:{width:400,height:400}}),/Seitenverhältnis/);
  assert.throws(()=>importScene(p,{...scene,nodes:[...scene.nodes,scene.nodes[0]]}),/Doppelte/);
  assert.throws(()=>validateTree([{id:"a",parent:"b"},{id:"b",parent:"a"}]),/Eltern/);
});

test("OCR entfernt Aufnahmetexte, verbindet Wörter und ordnet die Aktion zu",()=>{
  const items=infer(p,[
    {text:"Vollbildmodus",x:5,y:1,w:95,h:10,line:0},
    {text:"Buy",x:75,y:62,w:40,h:25,line:1},
    {text:"Meine",x:30,y:150,w:40,h:18,line:2},
    {text:"Liste",x:75,y:150,w:38,h:18,line:2}
  ],[panel]);
  assert.equal(items.length,3);
  assert.equal(items[0].kind,"action");
  assert.equal(items[1].parent,items[0].id);
  assert.equal(items[2].name,"Meine Liste");
  const exported=toScene(p,items);
  assert.equal(importScene(p,exported)[0].kind,"action");
  assert.equal(exported.nodes[1].parent,exported.nodes[0].id);
});

test("Bild- und Texttasten bleiben nach erneutem Szenenimport interaktiv",()=>{
  const items=["label","button"].map(kind=>({...slice(p,panel),kind}));
  assert.deepEqual(importScene(p,toScene(p,items)).map(b=>b.kind),["label","button"]);
});

test("Gruppen und Designwerte trennen identisch grosse Elemente nach Funktion",()=>{
  const items=templates(["Karte","Karte","Suchfeld"].map(role=>({...slice(p,panel),kind:"panel",role})));
  assert.deepEqual(items.map(b=>b.group),[1,1,0]);
  const stats=tokens(design(items));
  assert.equal(stats.components[0].instances.length,2);
  assert.equal(stats.surfaces[0].count,3);
});

test("Warnungen sinken bei schlechtem Kontrast, sichere Motive bleiben unverändert",()=>{
  const items=[{...slice(p,panel),name:"Weiter",kind:"label",ink:"#ffffff"}];
  const result=repair(design(items),items);
  assert.ok(result.best<result.before);
  assert.equal(result.items[0].ink,"#000000");
  const safe=repair(design(result.items),result.items);
  assert.equal(safe.items,result.items);
});

test("Vergleich ignoriert mehrdeutige Treffer auf beiden Seiten",()=>{
  const a={...slice(p,panel),name:"Gold"},b={...a,id:"other"};
  assert.equal(compareViews([a,b],[b]).length,0);
  assert.equal(compareViews([a],[a,b]).length,0);
  assert.equal(compareViews([a],[b]).length,1);
  assert.deepEqual(benchmark([panel,panel],[panel]),{hits:1,expected:1,proposed:2});
});

test("Strukturmessung trennt Textfehler und fehlende Eltern von der Geometrie",()=>{
  const expected=importScene(p,scene);
  const items=importScene(p,scene);
  items[2].name="Falsch";
  items[2].parent=undefined;
  const score=structuralScore(items,expected);
  assert.equal(score.geometry.hits,3);
  assert.equal(score.texts.hits,0);
  assert.deepEqual(score.parents,{hits:1,expected:2});
  assert.equal(score.editable,2);
});

test("Responsive Kinder bleiben innerhalb ihrer Taste",()=>{
  const d=design(importScene(p,scene));
  for (const {w,h} of presets) {
    const [parent,...children]=arrange(d,w,h).items;
    for (const b of children) {
      assert.ok(b.x>=parent.x && b.y>=parent.y);
      assert.ok(b.x+b.w<=parent.x+parent.w && b.y+b.h<=parent.y+parent.h);
    }
  }
});

function element(){return {style:{setProperty(){}},dataset:{},classList:{add(){}},appendChild(){},setAttribute(){},addEventListener(){},querySelector(){return null},getContext(){return {measureText(s){return {width:s.length*9}}}}}}
const context={window:{},document:{createElement:element},CSS:{escape:s=>s},console}
vm.runInNewContext(fs.readFileSync(new URL("../../renderer/renderer.js",import.meta.url),'utf8'),context)

test("Roblox-Layout wählt auf fünf Geräten je eine Regel und hält die Tastengrösse",()=>{
  const items=Array.from({length:16},(_,i)=>({...slice(p,{x:i%4*100,y:Math.floor(i/4)*50,w:86,h:47}),kind:"button"}));
  const doc=roblox(design(items),390,844,"assets");
  for(const {w:width,h:height} of presets){
    const {layout,activeQueries}=context.window.RobloxUIRenderer.render(doc,element(),{width,height});
    const buttons=layout.filter(b=>b.class.endsWith("Button"));
    assert.equal(buttons.length,16);
    assert.ok(buttons.every(b=>Math.min(b.h,b.w)>=44));
    assert.equal(Object.keys(activeQueries).length,1);
  }
});
