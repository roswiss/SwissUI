// node --test e2e/canvas-stack.test.cjs — Chromium, no screenshots or saved documents.
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const { createRequire } = require("node:module");
const { pathToFileURL } = require("node:url");
const { launch, loadPlaywright } = require("../ai/render.js");
const app = path.resolve(__dirname, "../app");
const asset = fs.readFileSync(path.resolve(__dirname, "../assets/frames/glow-soft@128.png"));
const renderer = path.resolve(__dirname, "../renderer/renderer.js");
let browser, page;
const box = (x,y,w,h) => ({ Position: { $type: "UDim2", value:[0,x,0,y] }, Size:{ $type:"UDim2", value:[0,w,0,h] } });
const base = { root:{ id:"root", className:"ScreenGui", children:[
  { id:"panel", className:"Frame", properties:{ ...box(32,40,200,100), BackgroundColor3:{$type:"Color3",value:"#446688"} },
    children:[{id:"r",className:"UICorner", properties:{CornerRadius:{$type:"UDim",value:[0,8]}}},
      {id:"child",className:"TextButton",properties:{...box(10,15,60,36),Text:"Klick"}}] },
  {id:"other",className:"Frame",properties:box(300,50,60,50)}]},
  assets:[{id:"glow",kind:"image",source:{file:"assets/frames/glow-soft@128.png"}}] };
const gradient = { type:"diamond", angle:12, stops:[{at:0,color:"#ffffff"},{at:1,color:"#005522",opacity:0}] };

before(async () => {
  browser = await launch(loadPlaywright().chromium);
  page = await browser.newPage();
  page.setDefaultTimeout(4000);
  await page.route("http://localhost:45439/**", route => route.request().url().includes("/rui/asset")
    ? route.fulfill({contentType:"image/png",body:asset})
    : route.fulfill({contentType:"text/html",body:'<style>body{margin:0}.rui{position:absolute;box-sizing:border-box;display:flex}</style><div id="viewport"></div>'}));
  await page.goto("http://localhost:45439/");
  await page.addScriptTag({path:renderer});
});
after(async () => { await browser?.close(); });

test("ScreenGui and grouped children paint from background to foreground with stable ties",async()=>{
  const order=await page.evaluate(doc=>{
    const [panel,other]=doc.root.children;
    panel.properties.ZIndex=8;
    other.properties.ZIndex=2;
    const one=panel.children[1];
    one.properties.ZIndex=3;
    panel.children.push({...one,id:"equal"},{...one,id:"lower",properties:{...one.properties,ZIndex:1}});
    const host=document.querySelector("#viewport");
    window.RobloxUIRenderer.render(doc,host,{width:640,height:480});
    return [...host.querySelectorAll("[data-rui-id]")].map(el=>el.dataset.ruiId);
  },base);
  assert.deepEqual(order,["other","panel","lower","child","equal"]);
});

async function render(stack, child = {}) {
  return page.evaluate(async ({doc,stack,child}) => {
    doc.extensions = {"swissui.canvas": {stacks:{panel:stack,child}}};
    const out = window.RobloxUIRenderer.render(doc,document.querySelector("#viewport"),{
      width:640,height:480,assetBase:"/rui/asset?file=",manualInput:true});
    await Promise.all([...document.images].map(i => i.decode()));
    const el = document.querySelector('[data-rui-id="panel"]'), nested = document.querySelector('[data-rui-id="child"]');
    const group = el.closest("[data-paint-group]");
    const rect = nested.getBoundingClientRect();
    return {
      log:out.log, native:el.style.backgroundColor, child:[rect.x,rect.y,rect.width,rect.height],
      member:group?.contains(nested), other:group?.contains(document.querySelector('[data-rui-id="other"]')),
      radius:getComputedStyle(el).borderRadius, images:[...document.images].map(i=>i.naturalWidth),
      layers:[...el.querySelectorAll('[data-layer="stack-fill"]')].map(layer => {
        const s=getComputedStyle(layer);
        return [s.opacity,s.mixBlendMode,s.backgroundColor,s.backgroundImage,s.backgroundSize,s.backgroundRepeat,s.pointerEvents];
      }),
      blend:group?.style.mixBlendMode, opacity:group?.style.opacity, filter:group?.style.filter,
      mask:group?.style.maskImage, composite:group?.style.maskComposite, mode:group?.style.maskMode,
      shadows:el.style.boxShadow, inset:el.querySelector('[data-layer="stack-inset"]')?.style.boxShadow,
      backdrop:el.style.backdropFilter,
      text:nested.querySelector(".txt")?.style.position,
    };
  },{doc:base,stack,child});
}

test("Atlas crops and icon tints preserve the source aspect ratio and alpha",async()=>{
 const report=await page.evaluate(doc=>{
   const parent=doc.root.children[0];
   const asset=doc.assets[0];
   asset.size={$type:"Vector2",value:[128,128]};
   parent.className="ImageLabel";
   parent.children=[];
   const props=parent.properties;
   props.Image={$type:"Content",asset:asset.id};
   props.ImageRectOffset={$type:"Vector2",value:[32,16]};
   props.ImageRectSize={$type:"Vector2",value:[64,64]};
   props.ImageColor3={$type:"Color3",value:"#FF8000"};
   props.ImageTransparency=.25;
   const host=document.querySelector("#viewport");
   return ["Crop","Fit","Stretch"].map(value=>{
     props.ScaleType={$type:"Enum",enum:"ScaleType",value};
     window.RobloxUIRenderer.render(doc,host,{width:640,height:480,assetBase:"/rui/asset?file=",manualInput:true});
     const image=host.querySelector(".img");
     return [image.style.backgroundPosition,image.style.backgroundSize,image.style.clipPath,
       image.style.opacity,[...image.querySelectorAll("[slope]")].map(n=>Number(n.getAttribute("slope")))];
   });
 },base);
 const colors=[1,128/255,0];
 assert.deepEqual(report,[
   ["-100px -100px","400px 400px","","0.75",colors],
   ["0px -25px","200px 200px","inset(0px 50px)","0.75",colors],
   ["-100px -25px","400px 200px","","0.75",colors],
 ]);
});

test("Stack order, native base, blending and the existing image asset", async () => {
  const out = await render({fills:[
    {type:"solid",color:"#ff0088",opacity:.4,blend:"multiply"},
    {type:"solid",color:"#ff0000",visible:false},{type:"gradient",gradient,blend:"screen"},
    {type:"image",asset:"glow",fit:"tile",tileSize:[24,32]}]});
  assert.equal(out.native,"rgb(68, 102, 136)");
  assert.equal(out.radius,"8px");
  assert.equal(out.layers.length,3);
  assert.deepEqual(out.layers[0].slice(0,3),["0.4","multiply","rgb(255, 0, 136)"]);
  assert.equal(out.layers[1][1],"screen");
  assert.match(out.layers[1][3],/data:image\/svg\+xml/);
  assert.deepEqual(out.layers[2].slice(4),["24px 32px","repeat","none"]);
  assert.deepEqual(out.images,[128]);
});

test("Group effects and nested masks preserve child hit geometry and isolate siblings", async () => {
  const out = await render({blend:"overlay",opacity:.75,mask:{type:"ellipse"},effects:[
    {type:"shadow",x:3},{type:"shadow",x:-4},{type:"innerShadow",y:-3},{type:"blur",radius:2},
    {type:"backdropBlur",radius:8},{type:"contrast",amount:1.35},{type:"saturate",amount:0,visible:false}
  ]},{mask:{type:"rectangle",radius:8},fills:[{type:"solid",color:"#008844"}]});
  assert.deepEqual(out.child,[42,55,60,36]);
  assert.ok(out.member && !out.other);
  assert.equal(out.opacity,"0.75");
  assert.equal(out.blend,"overlay");
  assert.equal(out.filter,"blur(2px) contrast(1.35)");
  assert.equal(out.backdrop,"blur(8px)");
  assert.match(out.shadows,/-4px.*3px/);
  assert.match(out.inset,/inset/);
  assert.match(out.mask,/ellipse/);
  assert.equal(out.text,"relative");
});

test("Rounded Canvas frames clip full-size children at all four corners and preserve the outer shadow", async () => {
  const doc = structuredClone(base);
  const frame = doc.root.children[0];
  frame.properties.ClipsDescendants = true;
  frame.children[0].properties.CornerRadius.value[1] = 24;
  frame.children[1].properties = box(0,0,200,100);
  doc.extensions = {"swissui.canvas": {stacks:{panel:{effects:[{type:"shadow",blur:12}]}}}};
  const result = await page.evaluate(doc => {
    window.RobloxUIRenderer.render(doc,document.querySelector("#viewport"),{width:640,height:480,manualInput:true});
    const panel = document.querySelector('[data-rui-id="panel"]');
    const clip = document.querySelector('[data-canvas-clip="panel"]');
    const hit = (x,y) => document.elementFromPoint(x,y)?.closest("[data-rui-id]")?.dataset.ruiId;
    return { radius:clip.style.borderRadius, outside:!clip.contains(panel) && !!panel.style.boxShadow,
      corners:[[33,41],[231,41],[33,139],[231,139]].map(([x,y])=>hit(x,y)), center:hit(100,80) };
  },doc);
  assert.equal(result.radius,"24px");
  assert.equal(result.outside,true);
  assert.ok(result.corners.every(id=>!id));
  assert.equal(result.center,"child");
});

test("Shape, alpha, luminance and inverted masks use the same renderer", async () => {
  for(const [mask,re] of [[{type:"rectangle",radius:20},/rect/],
    [{type:"polygon",points:[[0,0],[.5,1],[1,0]]},/polygon/],
    [{type:"gradient",gradient:{...gradient,type:"linear"}},/linear-gradient\(102deg/],
    [{type:"image",asset:"glow",fit:"contain",mode:"luminance"},/glow-soft/]]) {
    const out = await render({mask:{...mask,invert:true}});
    assert.match(out.mask,re);
    assert.equal(out.composite,"exclude");
    assert.equal(out.mode,mask.mode==="luminance"?"alpha, luminance":"alpha, alpha");
  }
  const hidden = await render({mask:{type:"ellipse",visible:false}});
  assert.equal(hidden.mask,undefined);
});

test("Untrusted values cannot inject CSS images into stack styles", async () => {
  const out = await render({fills:[{type:"solid",color:'url("https://invalid.example")',blend:"inherit"},
    {type:"image",asset:"https://invalid.example"}],mask:{type:"image",asset:"missing"}});
  assert.equal(out.layers[0][1],"normal");
  assert.equal(out.layers[0][3],"none");
  assert.equal(out.layers[1][3],"none");
  assert.equal(out.mask,"");
  assert.ok(out.log.some(line=>line.includes("Maskenquelle")));
});

test("React inspector edits, reorders and removes layers in the 244 px panel", async () => {
  const requireApp = createRequire(path.join(app,"package.json"));
  const { build } = await import(pathToFileURL(requireApp.resolve("vite")).href);
  const entry = path.join(app,"paint-stack-test.jsx");
  const bundle = await build({ root:app, configFile:false, logLevel:"silent", define:{"process.env.NODE_ENV":JSON.stringify("production")},
    plugins:[{name:"in-memory-entry",resolveId(id){ if(id===entry)return entry; },
      load(id){ if(id.replaceAll("\\","/")===entry.replaceAll("\\","/")) return `
        import React from 'react';
        import {createRoot} from 'react-dom/client';
        import PaintStack from './src/canvas/PaintStack.tsx';
        import {simulate} from './src/canvas/model.ts';
        import './src/canvas/canvas.css';
        const root = createRoot(document.getElementById("panel"));
        window.commands=[];
        window.draw=doc => root.render(React.createElement(PaintStack,{doc,node:doc.root.children[0],
          commit(ops){window.commands.push(...ops);window.draw(simulate(doc,ops))}}));
      `; }}],
    build:{write:false,minify:false,lib:{entry,formats:["iife"],name:"StackTest"}} });
  const {output} = Array.isArray(bundle)?bundle[0]:bundle;
  const ui = await browser.newPage();
  ui.setDefaultTimeout(3500);
  const errors = [];
  ui.on("pageerror",e=>errors.push(e.message));
  try {
    await ui.setContent('<div class="cv-app"><div class="cv-main"><div class="cv-inspector" id="panel" style="flex:none;width:244px"></div></div></div>');
    for(const asset of output.filter(f=>f.type==="asset" && f.fileName.endsWith(".css"))) await ui.addStyleTag({content:asset.source});
    await ui.addScriptTag({path:renderer});
    await ui.addScriptTag({content:output.find(f=>f.type==="chunk").code});
    assert.deepEqual(errors,[]);
    await ui.evaluate(doc=>window.draw(doc),base);
    await ui.locator(".sui-stack summary").click();
    const control = label => ui.getByLabel(label,{exact:true});
    const last = () => ui.evaluate(()=>window.commands.at(-1));
    await control("Füllungen · Hinzufügen").click();
    await control("Mischmodus der Füllung").selectOption("multiply");
    assert.equal((await last()).fills[0].blend,"multiply");
    await control("Füllungen · Typ").selectOption("gradient");
    await control("Füllungen · Hinzufügen").click();
    await control("Füllart").selectOption("radial");
    assert.equal((await last()).fills[1].gradient.type,"radial");
    const fits = () => ui.evaluate(()=>{const p=document.querySelector("#panel");return p.scrollWidth<=p.clientWidth;});
    assert.ok(await fits(),"Gradient controls should fit in the inspector");
    await control("Verlauf 2 nach unten").click();
    assert.equal((await last()).fills[0].type,"gradient");
    await control("Füllungen · Typ").selectOption("image");
    await control("Füllungen · Hinzufügen").click();
    await control("Bildmodus").selectOption("tile");
    assert.equal((await last()).fills[2].asset,"glow");
    await control("Maskentyp").selectOption("gradient");
    assert.equal(await control("Füllart").locator('option[value="solid"]').count(),0);
    await control("Maskenkanal").selectOption("luminance");
    assert.equal((await last()).mask.mode,"luminance");
    await control("Maskentyp").selectOption("polygon");
    await ui.getByText("Punkt hinzufügen").click();
    assert.equal((await last()).mask.points.length,5);
    await control("Effekte · Hinzufügen").click();
    await control("Schatten 1 duplizieren").click();
    await control("Schatten 1 entfernen").click();
    assert.equal((await last()).effects.length,1);
    assert.ok(await fits());
    assert.deepEqual(errors,[]);
    assert.ok(await ui.evaluate(()=>window.commands.every(op=>op.op==="paintStack" && op.id==="panel")));
  } finally { await ui.close(); }
});
