import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, mkdir, readFile, rm } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { saveReference } from "../server/reference.ts";
import { addControl, combine, linkChange, routes, submenu, withoutMenu } from "../src/reference/menus.ts";
import { arrange, historyLimit, home, navigate, page, validateMenus } from "../src/reference/layout.ts";
import { writeProject, unpackProject } from "../src/reference/project.ts";
import { roblox } from "../src/reference/roblox.ts";
import { offlineHTML } from "../src/reference/offline.ts";

function fixture() {
  const source={name:"Vorlage.png",url:"blob:local",width:320,height:360,data:new Uint8ClampedArray(320*360*4)};
  source.data.set([12,34,56,0,12,34,55,122]);
  const inv=addControl(source,[],"Inventar","menu-1");
  const shortcut=addControl(source,[inv],"Detail","menu-2");
  const detail=addControl(source,[],"Details","menu-2");
  const back=addControl(source,[detail],"Zurück","back");
  const again=addControl(source,[],"Nochmal","menu-1");
  const previous=addControl(source,[again],"Zurück","back");
  const start=addControl(source,[again,previous],"Start","main");
  const sheets=[{...home,items:[inv,shortcut]},{id:"menu-1",name:"Inventar",items:[detail,back]},
    {id:"menu-2",name:"Detail",items:[again,previous,start]}];
  return {source,sheets,current:"main",adaptive:true,rest:false,colors:["#111111"],background:"#111111",gap:12,device:0};
}

test("Menü anlegen, Link gemeinsam entfernen und kürzesten gültigen Weg finden",()=>{
  const p=fixture();
  const current=p.sheets[0].items[0];
  const next=submenu(p.source,p,current,"Aufgaben");
  assert.equal(next.current,"menu-3");
  assert.equal(next.sheets[0].items[0].link,"menu-3");
  assert.equal(next.sheets.at(-1).items.at(-1).link,"back");
  assert.deepEqual(routes(next.sheets).get("menu-1"),["main","menu-2","menu-1"]);
  const after=withoutMenu(next,"menu-2");
  assert.equal(routes(after.sheets).has("menu-1"),false);
  assert.equal(after.sheets[0].items[1].link,undefined);
  assert.equal(after.sheets[1].items[0].link,undefined);
  assert.equal(current.link,"menu-1");
  assert.throws(()=>withoutMenu(next,"main"));
  for(const [kind,want] of [["image","button"],["text","label"],["panel","action"]]) {
    assert.equal(linkChange({...current,kind},"menu-2").kind,want);
  }
});

test("Jede Seite enthält nur eigene Elemente. Hintergrund gehört zur Startseite",()=>{
  const {design}=combine({...fixture(),rest:true,adaptive:false});
  assert.equal(page(design,"main").items.length,2);
  assert.equal(page(design,"menu-2").items.length,3);
  assert.equal(page(design,"menu-1").rest,false);
  assert.equal(page(design,"main").rest,true);
  assert.ok(!JSON.stringify(design).includes("blob:local"));
});

test("Offline-Spieltest behält Menütexte mit Markup als Daten und bettet die Bilder ein",async()=>{
  const {design}=combine(fixture());
  design.items[0].name="</script><img src=x> & <Aktion>";
  const images={"part-1":"data:image/png;base64,AA=="};
  const blob=offlineHTML(design,images,"const view = 1;","body{margin:0}");
  const html=await blob.text();
  assert.equal((html.match(/<\/script>/gi)??[]).length,2);
  assert.ok(!html.includes("<img src=x>"));
  const json=html.match(/id="data">([^<]+)<\/script>/)[1];
  assert.deepEqual(JSON.parse(json),{design:JSON.parse(JSON.stringify(design)),images});
});

test("Roblox erhält die Endfarben eines Verlaufs mit dunkler Grundfarbe",()=>{
  const {design}=combine(fixture());
  design.items[0]={...design.items[0],kind:"panel",link:undefined,color:"#3d367f",gradient:{axis:"y",end:"#211e45"}};
  const doc=roblox(design,390,844,"assets");
  const node=doc.root.children[0].children[0];
  const channels=hex=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16));
  const base=channels(node.properties.BackgroundColor3.value);
  const keys=node.children.find(b=>b.className==="UIGradient").properties.Color.keypoints;
  const actual=keys.map(key=>channels(key.color).map((n,i)=>Math.round(n*base[i]/255)));
  assert.deepEqual(actual,[channels("#3d367f"),channels("#211e45")]);
});

test("Roblox-Activated und Web-Navigation stimmen bei Verzweigungen und Zyklen überein",()=>{
  for (const adaptive of [true,false]) {
    const {design}=combine({...fixture(),adaptive});
    const doc=roblox(design,390,844,"assets");
    const frames=doc.root.children.filter(c=>c.className==="ScrollingFrame");
    assert.equal(frames.length,3);
    assert.equal(new Set(frames.map(f=>f.tags[0])).size,3);
    const state=Object.fromEntries(Object.entries(doc.state.variables).map(([k,v])=>[k,v.default]));
    const actions=new Map(doc.actions.map(a=>[a.id,a]));
    const shown=()=>frames.filter(f=>{
      const v=f.properties.Visible;
      return v.map.cases.find(c=>c.when===state[v.$state])?.value ?? v.map.default;
    });
    let route=["main"];
    function tap(link) {
      assert.equal(shown().length,1);
      const item=design.items.find(b=>b.menu===route.at(-1) && b.link===link);
      const button=shown()[0].children.find(b=>b.id===item.id);
      const batched={...state};
      for (const id of button.events.Activated) {
        const {variable,value}=actions.get(id);
        state[variable]=value.$state ? state[value.$state] : value;
        assert.equal(state[variable],value.$state ? batched[value.$state] : value);
      }
      route=navigate(route,link);
      assert.equal(state.activeMenu,route.at(-1));
      assert.equal(shown()[0].id,"content-"+route.at(-1));
    }
    for (const target of ["menu-1","menu-2","back","back","menu-2","back","menu-1","menu-2","main"]) tap(target);
    for (let i=0;i<historyLimit*2;i++) tap(i%2?"menu-2":"menu-1");
    assert.equal(route.length,historyLimit+1);
    for (let i=0;i<historyLimit;i++) tap("back");
    assert.deepEqual(route,["main"]);
    if (adaptive) {
      const rules=doc.stylesheets[0].rules;
      assert.equal(new Set(rules.map(r=>r.id)).size,rules.length);
      const sizes=doc.root.children.filter(c=>c.className==="StyleQuery").map(c=>c.name);
      assert.deepEqual(sizes,[256,320,390,520,640,768,844,1024,1440].map(w=>"Width"+w));
    }
  }
});

test("Breite Menüs zeigen bei 390 px Höhe alle Ziele neben dem Motiv",()=>{
  const d=page(combine(fixture()).design,"main");
  const card={...d.items[0],kind:"panel",link:undefined,id:"part-901",w:300,h:270};
  const child={...card,id:"part-902",parent:card.id,kind:"image",w:100,h:100};
  d.items.unshift(card,child);
  for(const w of [640,768,844,1024,1440]) {
    const layout=arrange(d,w,390);
    const left=layout.items.find(b=>b.id===card.id);
    assert.equal(layout.height,390);
    for (const b of layout.items.filter(b=>b.link)) {
      assert.ok(b.x>=left.x+left.w+8 && b.x+b.w<=w && b.y>=0 && b.y+b.h<=390);
    }
  }
});

test("Ungültige Links, doppelte Menüs und Eltern auf anderen Seiten zurückweisen",()=>{
  const {design}=combine(fixture());
  for (const edit of [d=>d.items[0].link="missing",d=>d.items[0].link="main",d=>d.items[0].link="back",
    d=>d.items[0].kind="panel",d=>d.items[0].parent=d.items.at(-1).id,d=>d.menus.push(home),
    d=>d.menus[1].id="../other",d=>d.menus[0].name=""]) {
    const d=structuredClone(design);
    edit(d);
    assert.throws(()=>validateMenus(d));
    assert.throws(()=>roblox(d,320,560,"assets"));
  }
});

test("Projekt erhält verborgene RGB-Werte, Alpha, Pinsel, Menüs, Gerät und Ersatzgrafik",async()=>{
  const p=fixture();
  p.current="menu-2";
  const b=p.sheets[2].items[0];
  b.kind="button";
  b.mask={...b.mask,strokes:[{restore:false,size:8,points:[[1,2],[3,5]]}]};
  b.replacement={width:1,height:1,data:new Uint8ClampedArray([123,45,65,7])};
  const file=await writeProject(p);
  const restored=await unpackProject(file);
  assert.deepEqual(restored.source.data,p.source.data);
  assert.equal(restored.source.url,"");
  assert.deepEqual(restored.sheets,p.sheets);
  assert.equal(restored.current,p.current);
  assert.deepEqual(combine(restored).design,combine(p).design);
  assert.notEqual(addControl(p.source,[],"Neu").id,b.id);
  await assert.rejects(unpackProject(file.slice(0,-7)));
  await assert.rejects(unpackProject(new Blob(["kaputt"])));
  b.id="../bad";
  await assert.rejects(writeProject(p));
});

test("Im Studio gespeicherte Menüs enthalten Zustand und Klicks, fehlerhafte Links scheitern",async()=>{
  const repo=await mkdtemp(join(tmpdir(),"menu-test-"));
  try {
    await mkdir(join(repo,"documents"));
    const {design}=combine(fixture());
    const body={design,width:390,height:844,images:{}};
    const file=await saveReference(repo,body);
    const doc=JSON.parse(await readFile(file,"utf8"));
    assert.equal(doc.state.variables.activeMenu.default,"main");
    assert.ok(doc.root.children[0].children[0].events.Activated.length);
    design.items[0].link="menu-99";
    await assert.rejects(saveReference(repo,body));
  } finally { await rm(repo,{recursive:true,force:true}); }
});
