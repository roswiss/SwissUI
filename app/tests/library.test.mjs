import test from "node:test";
import assert from "node:assert/strict";
import { collect, instantiate } from "../src/reference/library.ts";
import { cut, smartMask } from "../src/reference/pixels.ts";
import { slice } from "../src/reference/model.ts";
import { roblox } from "../src/reference/roblox.ts";
import { inspectLayout,arrange } from "../src/reference/layout.ts";
import { presets } from "../src/reference/model.ts";

const full={x:0,y:0,w:100,h:100};
const p={width:100,height:100,data:new Uint8ClampedArray(40000)};
for(let y=0;y<100;y++) for(let x=0;x<100;x++)p.data.set([50+x,20,60,255],4*(y*100+x));

test("Verlauf freistellen, halbtransparenten Schatten und Kern erhalten",()=>{
  const data=p.data.slice();
  for(let y=30;y<70;y++)for(let x=30;x<70;x++)data.set([255,230,40,255],4*(y*100+x));
  data.set([61,14,42,255],4*(50*100+29));
  const source={...p,data};
  const pixels=cut(source,full,smartMask(source,full));
  assert.equal(pixels[3],0);
  assert.equal(pixels.at(-1),0);
  assert.equal(pixels[4*5050+3],255);
  assert.ok(pixels[4*5029+3]>0 && pixels[4*5029+3]<255);
});

test("Bibliothek erhält Motiv und Eltern auf einer anderen Vorlage",()=>{
  const root={...slice(p,full),kind:"panel"};
  const child={...slice(p,{x:10,y:10,w:40,h:50}),parent:root.id};
  const component=collect(p,[root,child],root);
  const dest={width:50,height:80,data:new Uint8ClampedArray(50*80*4)};
  const [copy,icon]=instantiate(dest,component,0,0);
  assert.notEqual(copy.id,root.id);
  assert.equal(icon.parent,copy.id);
  assert.equal(icon.w,20);
  assert.equal(icon.replacement.data[0],60);
  assert.throws(()=>collect(p,[root,{...child,locked:true}],root),/Platzhalter/);
});

test("Kontrast an beiden Verlaufenden und Roblox-Stile",()=>{
  const root={...slice(p,full),kind:"panel",color:"#000000",gradient:{axis:"y",end:"#ffffff"},outline:{width:2,color:"#123456"}};
  const child={...slice(p,{x:10,y:10,w:60,h:30}),kind:"text",parent:root.id,ink:"#ffffff",name:"Text"};
  const design={background:"#000000",width:100,height:100,items:[root,child],adaptive:false,gap:10};
  assert.ok(inspectLayout(design,design.background).some(i=>i.message.includes("kontrast")));
  const doc=roblox(design,100,100,"assets");
  const names=doc.root.children[0].children[0].children.map(b=>b.className);
  assert.ok(names.includes("UIGradient") && names.includes("UIStroke"));
});

test("Responsive Sammlung behält alle Instanzen und vermeidet sich überlagernde Hauptelemente",()=>{
  const items=[];
  for(let i=0;i<8;i++){
    const root={...slice(p,{x:(i%4)*25,y:Math.floor(i/4)*30+25,w:22,h:22}),kind:"panel",role:"Karte"};
    items.push(root,{...slice(p,{x:root.x,y:root.y+13,w:22,h:6}),kind:"text",name:"Momo",role:"Name",parent:root.id});
  }
  items.push({...slice(p,{x:0,y:0,w:100,h:18}),kind:"panel",role:"Suchfeld"});
  const d={width:100,height:100,items,background:"#101828",gap:12,adaptive:true};
  for(const {w,h} of presets){
    const plan=arrange(d,w,h);
    assert.equal(plan.items.length,items.length);
    const roots=plan.items.filter(b=>!b.parent);
    for(const [i,b] of roots.entries()){
      assert.ok(b.x>=0 && b.y>=0 && b.x+b.w<=w && b.y+b.h<=plan.height);
      for(const a of roots.slice(0,i))
        assert.ok(a.x+a.w<=b.x || b.x+b.w<=a.x || a.y+a.h<=b.y || b.y+b.h<=a.y);
    }
  }
});
