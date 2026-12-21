/* In-memory stage, no files rendered or project documents written. */
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { createRequire } = require("node:module");
const { pathToFileURL } = require("node:url");
const { launch, loadPlaywright } = require("../ai/render.js");
const app = path.resolve(__dirname, "../app");
const box = (x,y,w,h) => ({Position:{$type:"UDim2",value:[0,x,0,y]},Size:{$type:"UDim2",value:[0,w,0,h]}});
const doc = {root:{className:"ScreenGui",id:"root",children:[
  {className:"Frame",id:"panel",name:"Panel",properties:box(40,55,400,200),children:[
    {className:"Frame",id:"child",name:"Child",properties:box(50,80,30,40)}]}
]}, extensions:{"swissui.canvas":{guides:{root:{rulers:true}}}}};
let browser, js, css;
before(async()=>{
  const requireApp=createRequire(path.join(app,"package.json"));
  const {build}=await import(pathToFileURL(requireApp.resolve("vite")).href);
  const entry=path.join(app,"guides-entry.jsx");
  const bundle=await build({root:app,configFile:false,logLevel:"silent",define:{"process.env.NODE_ENV":JSON.stringify("production")},
    plugins:[{name:"guides-entry",resolveId(id){if(id===entry)return entry;},
      load(id){if(id.replaceAll("\\","/")===entry.replaceAll("\\","/"))return `
       import React,{useMemo,useState} from "react";
       import {createRoot} from "react-dom/client";
       import {Stage} from "./src/canvas/Stage.tsx";
       import Inspector from "./src/canvas/Inspector.tsx";
       import {tree} from "./src/canvas/model.ts";
       import * as guide from "./src/canvas/guideLayout.ts";
       import "./src/canvas/canvas.css";
       const noop=()=>{};
       window.ops=[];
       window.guide=guide;
       function UI(){
         const [doc,update]=useState(window.initial),[playing,play]=useState(false),[ids,select]=useState(["panel"]);
         const [boxes,setBoxes]=useState(new Map()),[view,setView]=useState({x:0,y:0,z:1});
         const frames=useMemo(()=>tree(doc),[doc]);
         const commit=ops=>{
           window.ops.push(...ops);
           const copy=structuredClone(doc),data=copy.extensions["swissui.canvas"].guides;
           for(const {op,id,...fields} of ops)if(op==="guides")data[id]={...data[id],...fields};
           update(copy);
         };
         Object.assign(window,{play,select,view,setView,doc,boxes,update});
         const props={doc,frames,boxes,setBoxes,ids,select,view,setView,focus:{count:1,key:""},raw:doc,root:"root",
           width:600,height:360,w:600,h:360,session:{brushes:[]},motion:{},peers:[],track:noop,tool:"select",setTool:noop,
           commit,preview:noop,edit:true,snap:true,playing,activate:noop,setHover:noop,hover:"",warn(t){throw Error(t)}};
         return React.createElement(React.Fragment,null,
           React.createElement("div",{className:"cv-work"},React.createElement(Stage,props)),
           React.createElement("div",{style:{width:244},className:"cv-right"},React.createElement(Inspector,props)));
       }
       createRoot(document.querySelector(".cv-main")).render(React.createElement(UI));
      `;}}],
    build:{write:false,lib:{entry,formats:["iife"],name:"Guides"}}});
  const {output}=Array.isArray(bundle)?bundle[0]:bundle;
  js=output.find(f=>f.type==="chunk").code;
  css=output.filter(f=>f.type==="asset"&&f.fileName.endsWith(".css")).map(f=>f.source).join("\n");
  browser=await launch(loadPlaywright().chromium);
});
after(async()=>{await browser?.close();});
async function scene(t){
  const page=await browser.newPage({viewport:{width:1250,height:850}});
  t.after(()=>page.close());
  page.setDefaultTimeout(3500);
  const errors=[];
  page.on("pageerror",e=>errors.push(e.message));
  t.after(()=>assert.deepEqual(errors,[]));
  await page.setContent('<style>*{box-sizing:border-box}body{margin:0}html,body{height:100%}.rui{position:absolute;display:flex}</style><div class="cv-app"><div class="cv-main"></div></div>');
  await page.addStyleTag({content:css});
  await page.addScriptTag({path:path.resolve(__dirname,"../renderer/renderer.js")});
  await page.evaluate(d=>window.initial=d,doc);
  await page.addScriptTag({content:js});
  await page.waitForFunction(()=>window.boxes?.has("child"));
  await page.evaluate(()=>window.setView({x:70,y:58,z:2}));
  await page.waitForFunction(()=>window.view.z===2);
  return page;
}
async function drag(page,x,y,x2,y2){
  await page.mouse.move(x,y);
  await page.mouse.down();
  await page.mouse.move(x2,y2,{steps:6});
  await page.mouse.up();
}
const last=page=>page.evaluate(()=>window.ops.at(-1));
test("Rulers, local snapping, numeric position, drag back, Escape and hidden preview",async t=>{
  const page=await scene(t);
  const x=150,y=168;
  await drag(page,10,y+70,x+102,y+70);
  assert.equal((await last(page)).id,"panel");
  assert.equal((await last(page)).lines[0].at,50);
  await drag(page,x+140,9,x+140,y+87);
  assert.deepEqual((await last(page)).lines.map(l=>[l.axis,l.at]),[["x",50],["y",43.5]]);
  await page.locator(".cv-guide-controls summary").click();
  const field=page.getByLabel("Linie 1 · X",{exact:true});
  await field.fill("71.5");await field.press("Enter");
  assert.equal((await last(page)).lines[0].at,71.5);
  await drag(page,x+143,y+70,x+240,y+70);
  assert.equal((await last(page)).lines[0].at,120);
  await drag(page,x+240,y+70,8,y+70);
  assert.deepEqual((await last(page)).lines.map(l=>l.axis),["y"]);
  await page.mouse.move(8,y+130);await page.mouse.down();await page.mouse.move(250,y+130);
  await page.keyboard.press("Escape");await page.mouse.up();
  assert.equal(await page.locator(".cv-permanent-guide").count(),1);
  assert.equal(await page.locator(".cv-host [data-guide-axis]").count(),0);
  await page.evaluate(()=>window.play(true));
  await page.waitForSelector(".cv-host.playing",{state:"attached"});
  assert.equal(await page.locator(".cv-guide-layer,.cv-guide-ruler").count(),0);
});
test("Overlapping grid, columns and rows in the narrow inspector, toggle and remove",async t=>{
  const page=await scene(t);
  await page.locator(".cv-guide-controls summary").click();
  for(const kind of ["grid","columns","rows"]){
    await page.getByLabel("Rastertyp").selectOption(kind);
    await page.getByText("+ Raster",{exact:true}).click();
  }
  assert.equal(await page.locator(".cv-grid-bands,.cv-grid-mesh").count(),3);
  await page.getByTitle("Sichtbarkeit · Spalten 2").click();
  assert.equal(await page.locator(".cv-grid-bands").count(),1);
  await page.getByTitle("Entfernen · Reihen 3").click();
  assert.equal((await last(page)).grids.length,2);
  await page.getByText("+ Horizontal",{exact:true}).click();
  assert.equal((await last(page)).lines[0].at,100);
  assert.equal(await page.locator(".cv-guide-controls").evaluate(el=>el.scrollWidth<=el.clientWidth),true);
  await page.getByText("Raster und Linien anzeigen").click();
  assert.equal(await page.locator(".cv-guide-layer").count(),0);
});
test("Moving and resizing snap to guides without snapping to the selected layer itself",async t=>{
  const page=await scene(t);
  await page.locator(".cv-guide-controls summary").click();
  await page.getByText("+ Vertikal",{exact:true}).click();
  await drag(page,280,368,518,368);
  assert.equal((await last(page)).op,"move");
  assert.equal((await last(page)).dx,120);
  await drag(page,310,368,547,368);
  assert.deepEqual((await last(page)).size,[0,150,0,40]);
  await page.keyboard.down("Alt");
  await drag(page,280,368,518,368);
  assert.equal((await last(page)).dx,119);
  await page.keyboard.up("Alt");
});
test("A second touch switches ruler drag to pinch without persisting an accidental line",async t=>{
  const page=await scene(t);
  const session=await page.context().newCDPSession(page);
  const touch=(type,...touchPoints)=>session.send("Input.dispatchTouchEvent",{type,touchPoints});
  await touch("touchStart",{id:0,x:10,y:300});
  await touch("touchMove",{id:0,x:240,y:300});
  await page.waitForSelector(".cv-guide-badge");
  await touch("touchStart",{id:0,x:240,y:300},{id:1,x:390,y:300});
  await touch("touchMove",{id:0,x:200,y:300},{id:1,x:430,y:300});
  await touch("touchEnd");
  await page.waitForFunction(()=>window.view.z>2);
  assert.equal(await page.locator(".cv-guide-badge,.cv-permanent-guide").count(),0);
  assert.equal(await page.evaluate(()=>window.ops.length),0);
});
test("Incoming live changes during a drag preserve the new guide set",async t=>{
  const page=await scene(t);
  await page.mouse.move(10,300);await page.mouse.down();await page.mouse.move(230,300);
  await page.waitForSelector(".cv-guide-badge");
  await page.evaluate(()=>{
    const d=structuredClone(window.doc);
    d.extensions["swissui.canvas"].guides.panel={lines:[window.guide.newLine("y",60)]};
    window.update(d);
  });
  await page.waitForSelector(".cv-permanent-guide[data-guide-axis=y]");
  await page.mouse.up();
  assert.equal(await page.evaluate(()=>window.ops.length),0);
  assert.equal(await page.locator(".cv-permanent-guide").count(),1);
});
test("Scale-aware track geometry, hidden overlays, rotation and nested exclusions",async t=>{
  const page=await scene(t);
  const data=await page.evaluate(()=>{
    const {newGrid,newLine,guideTargets,stationary,localPoint}=window.guide;
    const p={id:"panel",box:{x:10,y:80,w:640,h:160},scale:2,angle:0,
      settings:{grids:[{...newGrid("columns"),count:3,margin:10,gutter:30}],lines:[newLine("y",15)]}};
    const targets=(axis,fields={})=>guideTargets([{...p,...fields}],axis,{x:188,y:110,w:60,h:30},1);
    return {x:targets("x"),y:targets("y"),hidden:targets("x",{settings:{...p.settings,visible:false}}),
      rotated:targets("x",{angle:15}),point:localPoint({...p,angle:90},{x:330,y:200}),
      nested:stationary([p],new Map([["panel",{node:{id:"panel"},parent:{id:"root"}}],["root",{node:{id:"root"}}]]),["root"])};
  });
  assert.ok(data.x.includes(190)&&data.x.includes(250));
  assert.deepEqual(data.y,[110]);assert.deepEqual(data.hidden,[]);assert.deepEqual(data.rotated,[]);
  assert.deepEqual(data.point,{x:180,y:40});assert.deepEqual(data.nested,[]);
});
