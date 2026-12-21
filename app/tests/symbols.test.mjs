import test from "node:test";
import assert from "node:assert/strict";
import { describe, findSymbols, symbolSimilarity } from "../src/reference/symbols.ts";
import { scanScreen, linkScreens, batchProject } from "../src/reference/linkScreens.ts";
import { combine } from "../src/reference/menus.ts";
import { iou } from "../src/reference/scene.ts";

function surface(w=480,h=350) {
  const data=new Uint8ClampedArray(w*h*4);
  for(let k=0;k<data.length;k+=4)data.set([25,26,58,255],k);
  return {name:"Screenshot.png",url:"",data,width:w,height:h};
}

function draw(p,b,pixel) {
  for(let j=0;j<b.h;j++) for(let i=0;i<b.w;i++){
    const color=pixel((i+.5)/b.w-.5,(j+.5)/b.h-.5);
    if(color)p.data.set([...color,255],((j+b.y)*p.width+i+b.x)*4);
  }
}

function pictogram(p,b,mode,selected=false) {
  draw(p,b,(x,y)=>{
    const d=Math.max(Math.abs(x),Math.abs(y));
    if(d>.43) return selected ? [30,255,178] : [95,83,154];
    const u=Math.abs(x),v=Math.abs(y);
    const on=mode===0?Math.hypot(u,v)<.19:mode===1?u+v<.26:mode===2?
      Math.abs(u-v)<.045 && u<.23: u<.21 && (v<.036 || Math.abs(v-.16)<.035);
    return on ? [253,247,203] : [47,38,82];
  });
}

test("Gleicher Rahmen genügt nicht. Der Kern unterscheidet Kreuz und Menü auch bei anderer Grösse",()=>{
  const p=surface(),a={x:20,y:90,w:44,h:44},b={x:170,y:20,w:68,h:68},c={x:265,y:20,w:68,h:68};
  pictogram(p,a,2);pictogram(p,b,3);pictogram(p,c,2);
  const source=describe(p,a);
  assert.ok(symbolSimilarity(source,describe(p,b))<.7);
  assert.ok(symbolSimilarity(source,describe(p,c))>.89);
});

test("Schliessen ohne OCR innerhalb eines Dialogs erfasst die ganze Taste",()=>{
  const p=surface(560,420),button={x:367,y:103,w:44,h:44};
  draw(p,button,(x,y)=>Math.abs(Math.abs(x)-Math.abs(y))<.075 && Math.max(Math.abs(x),Math.abs(y))<.25?
    [248,247,251]:[96,89,136]);
  const found=findSymbols(p,[],[]).closes;
  assert.equal(found.length,1);
  assert.ok(iou(found[0],button)>.8);
  const batch=linkScreens([scanScreen(surface(),{},0),scanScreen(p,{},1)]);
  assert.equal(batch.screens[1].buttons.filter(b=>b.value==="back").length,1);
});

test("Ein Plus in einer runden Taste darf kein Schliessen auslösen",()=>{
  const p=surface(490,340),button={x:360,y:77,w:56,h:56};
  draw(p,button,(x,y)=>Math.hypot(x,y)>.5?null:Math.min(Math.abs(x),Math.abs(y))<.048 &&
    Math.max(Math.abs(x),Math.abs(y))<.17?[252,252,252]:[63,63,86]);
  assert.deepEqual(findSymbols(p,[],[]).closes,[]);
});

function tabs(horizontal,selection=[2,0,3,1]){
  const boxes=[0,1,2,3].map(n=>({x:horizontal?55+n*86:36,y:horizontal?265:32+n*74,w:56,h:56}));
  const screens=selection.map((active,index)=>{
    const p=surface();
    for(const [n,box] of boxes.entries())pictogram(p,box,n,n===active);
    return scanScreen(p,{words:[],regions:boxes.map(b=>({...b,role:"Icon",kind:"image",parent:null,tentative:false}))},index);
  });
  return {boxes,batch:linkScreens(screens),selection};
}

for (const horizontal of [false,true]) test("Aktive Markierung bestimmt zwölf Wege "+(horizontal?"horizontal":"vertikal"),()=>{
  const {boxes,batch,selection}=tabs(horizontal);
  for (const [i,screen] of batch.screens.entries()){
    for(const [j,box] of boxes.entries()){
      const button=screen.buttons.find(b=>iou(b,box)>.55);
      assert.ok(button);
      assert.equal(button.value,selection[i]===j?"skip":String(selection.indexOf(j)));
      if(selection[i]!==j)assert.ok(iou(button.options[0].match,box)>.55);
    }
  }
  assert.equal(combine(batchProject(batch)).design.items.filter(b=>b.link).length,12);
});

test("Eine unveränderte Symbolleiste ist kein Nachweis für das Ziel",()=>{
  const {batch}=tabs(false,[1,1,1,1]);
  assert.ok(batch.screens.every(s=>s.buttons.every(b=>b.value==="skip")));
});

test("Ein Ziel mit demselben Motiv ist eindeutig, zwei identische Ziele bleiben offen",()=>{
  const a={x:64,y:236,w:44,h:44},b={x:184,y:30,w:68,h:68};
  const make=(box,index)=>{
    const p=surface();
    pictogram(p,box,3);
    return scanScreen(p,{regions:[{...box,kind:"image"}]},index);
  };
  const screens=[make(a,0),make(b,1),make(b,2)];
  const pick=batch=>batch.screens[0].buttons.find(button=>iou(button,a)>.65);
  assert.equal(pick(linkScreens(screens.slice(0,2))).value,"1");
  const ambiguous=pick(linkScreens(screens));
  assert.equal(ambiguous.options.length,2);
  assert.equal(ambiguous.value,"skip");
});

test("Doppelt gelesene Überschrift erzeugt keinen Link zur anderen Seite",()=>{
  const words=[{x:130,y:25,w:103,h:22,text:"Sammlung",line:0},
    {x:132,y:27,w:100,h:21,text:"Sammlung",line:3}];
  const batch=linkScreens([0,1].map(i=>scanScreen(surface(),{words},i)));
  assert.ok(batch.screens.every(s=>s.buttons.length===0));
});
