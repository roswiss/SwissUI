import test from "node:test";
import assert from "node:assert/strict";
import { batchProject, linkScreens, scanScreen, targetFor } from "../src/reference/linkScreens.ts";
import { combine } from "../src/reference/menus.ts";
import { page, restKey } from "../src/reference/layout.ts";
import { unpackProject, writeProject } from "../src/reference/project.ts";
import { roblox } from "../src/reference/roblox.ts";
import { saveReference } from "../server/reference.ts";
import { mkdtemp, mkdir, rm, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

function image(n=0,width=320,height=440) {
  const data=new Uint8ClampedArray(width*height*4);
  for(let i=0;i<data.length;i+=4) {data[i]=n*10+9;data[i+1]=22;data[i+2]=55;data[i+3]=255;}
  return {data,width,height,url:"blob:screenshot",name:"Screenshot "+(n+1)+".png"};
}

function screen(n,title,labels,w=320,h=440) {
  const source=image(n,w,h);
  const words=[{x:45,y:32,w:160,h:26,line:0,text:title}];
  const regions=[];
  labels.forEach((text,i)=>{
    const b={x:30,y:110+60*i,w:w-60,h:48,kind:"action",role:"Taste",parent:null,tentative:false};
    words.push({x:50,y:b.y+14,w:Math.min(160,b.w-35),h:18,line:i+1,text});
    regions.push(b);
  });
  return scanScreen(source,{words,regions},n);
}

test("Startseite und sechs Klickziele aus neutral benannten, vertauschten Screenshots",()=>{
  const batch=linkScreens([screen(0,"Sternkristall",["Zurück","Zum Hauptmenü"]),
    screen(1,"Inventar",["Kristall ansehen","Zurück"]),screen(2,"Abenteuer",["Inventar öffnen","Direkt zum Kristall"])]);
  assert.equal(batch.start,2);
  const p=batchProject(batch);
  assert.deepEqual(p.sheets.map(s=>s.items.map(b=>b.link)),[["menu-2","menu-1"],["back","main"],["menu-1","back"]]);
  assert.deepEqual(p.sheets[0].items.map(b=>[b.w,b.h]),[[260,48],[260,48]]);
});

test("Ähnliche und doppelte Ziele erst nach manueller Wahl verknüpfen",()=>{
  const batch=linkScreens([screen(0,"Home",["Shop","Einstellunge"]),screen(1,"Shop",["Back"]),
    screen(2,"Shop",["Back"]),screen(3,"Einstellungen",["Zurück"])]);
  const [shop,settings]=batch.screens[0].buttons;
  assert.equal(shop.options.length,2);
  assert.equal(shop.value,"skip");
  assert.equal(settings.options[0].target,"3");
  assert.equal(settings.value,"skip");
  shop.value="2";
  assert.equal(targetFor(batch,0,shop),"menu-3");
  assert.equal(batchProject(batch).sheets[0].items.length,1);
});

test("Englische Tasten, deutscher Titel und Eigenaktionen ohne Menüwechsel",()=>{
  const batch=linkScreens([screen(0,"Hauptmenü",["Settings","Buy","Open inventory"]),
    screen(1,"Einstellungen",["Back"]),screen(2,"Buy",["Home"]),screen(3,"Inventar",["Zurück"])]);
  assert.deepEqual(batchProject(batch).sheets[0].items.map(b=>b.link),["menu-2",undefined,"menu-4"]);
});

test("Mehrere Auflösungen bleiben in Projektdatei, Hintergrund und Roblox-Dokument getrennt",async()=>{
  const batch=linkScreens([screen(0,"Startseite",["Shop"]),screen(1,"Shop",["Back"],680,300)]);
  const p=batchProject(batch);
  const copy=await unpackProject(await writeProject(p));
  assert.deepEqual(copy.sheets[1].source.data,p.sheets[1].source.data);
  const {design,sources}=combine(copy);
  assert.equal(sources.get("main").height,440);
  assert.equal(sources.get("menu-2").width,680);
  assert.equal(page(design,"menu-2").width,680);
  assert.ok(page(design,"menu-2").rest);
  const doc=roblox(design,390,844,"assets");
  assert.deepEqual(doc.assets.filter(a=>a.id.startsWith("img-rest")).map(a=>a.source.file),
    ["assets/rest.png","assets/rest-menu-2.png"]);
  assert.ok(!JSON.stringify(design).includes("blob:"));
  const repo=await mkdtemp(join(tmpdir(),"screens-test-"));
  try{
    await mkdir(join(repo,"documents"));
    function header(w,h){
      const buf=Buffer.alloc(33);
      buf.write("89504e470d0a1a0a0000000d49484452",0,"hex");
      buf.writeUInt32BE(w,16);buf.writeUInt32BE(h,20);return buf.toString("base64");
    }
    const images={};
    for(const [id,src] of sources) images[restKey(id)]=header(src.width,src.height);
    for(const b of design.items) images[b.id]=header(b.w,b.h);
    const args={design,images,width:390,height:844};
    const file=await saveReference(repo,args);
    assert.equal(JSON.parse(await readFile(file,"utf8")).assets.length,4);
    images["rest-menu-2"]=images.rest;
    await assert.rejects(saveReference(repo,args));
    design.menus[1].frame.width=999999;
    assert.throws(()=>roblox(design,390,844,"assets"));
  } finally { await rm(repo,{recursive:true,force:true}); }
});

test("Gemeinsames Motiv auf Symboltaste und Zielseite liefert ohne OCR einen Vorschlag",()=>{
  function iconScreen(i,x,y,size){
    const p=image(i);
    for(let j=0;j<size;j++)for(let k=0;k<size;k++){
      const color=k>size*.48?[222,50,72,255]:[40,210,165,255];
      p.data.set(color,((y+j)*p.width+x+k)*4);
    }
    return scanScreen(p,{words:[],regions:[{kind:"image",role:"Icon",x,y,w:size,h:size,parent:null,tentative:false}]},i);
  }
  const a=iconScreen(0,30,270,48),b=iconScreen(1,124,25,72);
  const single=linkScreens([a,b]);
  assert.equal(single.screens[0].buttons[0].value,"1");
  const duplicate=linkScreens([a,b,iconScreen(2,124,25,72)]);
  assert.equal(duplicate.screens[0].buttons[0].value,"skip");
});

test("Fehlende OCR erlaubt Korrekturen. Leere Seiten bleiben als eigenes Bild erhalten",()=>{
  const source=image(1);
  source.name="02-Shop.png";
  const target=scanScreen(source,{warning:"OCR fehlt"},1);
  const batch=linkScreens([screen(0,"Lobby",["Store"]),target]);
  assert.equal(target.title,"Shop");
  const p=batchProject(batch);
  assert.equal(p.sheets[0].items[0].link,"menu-2");
  assert.equal(p.sheets[1].items.length,0);
  assert.ok(page(combine(p).design,"menu-2").rest);
});
