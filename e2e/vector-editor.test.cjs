// node --test e2e/vector-editor.test.cjs
// Das Modul wird im Speicher gebaut. Keine Screenshots, Dateien oder laufender Dev-Server nötig.
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { createRequire } = require("node:module");
const { pathToFileURL } = require("node:url");
const { launch, loadPlaywright } = require("../ai/render.js");
const root = path.resolve(__dirname, "../app");
const app = createRequire(path.join(root, "package.json"));
const browserModule = relative => import(pathToFileURL(path.resolve(root, relative)).href);
let browser, page;

before(async () => {
  browser = await launch(loadPlaywright().chromium);
  page = await browser.newPage({ viewport: { width: 1150, height: 1050 } });
  page.setDefaultTimeout(4000);
});
after(async () => { await browser?.close(); });

test("Komposition und dynamische Maske liefern die erwartete Deckung im Canvas", async () => {
  const { renderVector } = await browserModule("src/canvas/vectorRender.mjs");
  await page.addScriptTag({ content: renderVector.toString() });
  const result = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    const alpha = layers => {
      renderVector({ width: 60, height: 30, layers }, canvas);
      const ctx = canvas.getContext("2d");
      return [10,30,50].map(x => ctx.getImageData(x, 15, 1, 1).data[3]);
    };
    const a = { type: "rect", box: [0, 0, 40, 30], fill: "#00FFFF" };
    const b = { type: "rect", box: [20, 0, 40, 30], fill: "#FF3300", stroke: {width:2,color:"#000000"} };
    const ops = ["union","subtract","intersect","exclude"].map(blend => alpha([a, {...b, blend}]));
    const masked = {...a, clipSource: 1};
    return [...ops, alpha([masked,b]), alpha([masked,{...b,box:[0,0,20,30]}]),
      alpha([{...a, clip:{type:"ellipse",box:[0,0,20,30]}}])];
  });
  assert.deepEqual(result, [
    [255,255,255], [255,0,0], [0,255,0], [255,0,255],
    [0,255,0], [255,0,0], [255,0,0],
  ]);
});

test("SVG-Bögen und Kurzbefehle stimmen mit der nativen Chromium-Pfadgeometrie überein", async () => {
  const {editScene}=await browserModule("src/canvas/vectorGeometry.mjs");
  const sample=[
    "M10 10 A48 23 35 0 1 50 33",
    "M10 10 A48 23 35 1 1 50 33",
    "M10 10 A48 23 35 0 0 50 33",
    "M10 10 A48 23 35 1 0 50 33",
    "M-14 38 a40 32 -15 0110 20 38 24 60 10-30 33",
    "M10 40 A5 3 72 0 0 110 50",
    "M12 35 Q22 -7 45 20 t20 5 c5 1 15 22 22 2 s23 20 40 0",
    "M10 10 a40 40 0 1 0 0 80 a40 40 0 1 0 0 -80z"
  ];
  const pairs=sample.map(d=>{
    const next=editScene({layers:[{type:"path",d}]},[{action:"toPath"}]);
    return [d,next.layers[0].d];
  });
  const maximum=await page.evaluate(pairs=>{
    function path(d) {
      const p=document.createElementNS("http://www.w3.org/2000/svg","path");
      p.setAttribute("d",d);
      return p;
    }
    return pairs.map(([a,b])=>{
      const original=path(a),converted=path(b);
      const l1=original.getTotalLength(),l2=converted.getTotalLength();
      let error=0;
      for(let i=0;i<=100;i++){
        const p=original.getPointAtLength(l1*i/100),q=converted.getPointAtLength(l2*i/100);
        error=Math.max(error,Math.hypot(p.x-q.x,p.y-q.y));
      }
      return error;
    });
  },pairs);
  maximum.forEach((error,i)=>assert.ok(error<.1,sample[i]+" · Abweichung "+error));
});

async function mount() {
  const { build } = await import(pathToFileURL(app.resolve("vite")).href);
  const entry = path.join(root, "src/canvas/vector-test.jsx");
  const source = `import { useState } from "react";
    import { createRoot } from "react-dom/client";
    import Vector from "./VectorEditor.tsx";
    import "../styles.css";
    import "./canvas.css";
    const node={id:"test", className:"ImageLabel"};
    window.calls=[];
    function App(){
      const [scene,set]=useState({width:200,height:100,layers:[
        {type:"path",d:"M5 10L100 50L180 80",fill:null,stroke:{width:4,color:"#123ABC",dash:[3,4]}},
        {type:"star",sides:5,box:[0,0,44,44],fill:"#0000FF"},
        {type:"polygon",sides:6,box:[100,10,60,60],fill:"#00FF00"},
        {type:"path",d:"M80 40L120 60L140 70Z",angle:90,stroke:{width:1,color:"#FFFFFF"},fill:null},
        {type:"path",d:"M50 50 A40 40 0 0 1 130 50",stroke:{width:2,color:"#8090EE"},fill:null}
      ]});
      window.scene=scene;
      const doc={root:node,extensions:{"swissui.canvas":{vectors:{test:scene}}}};
      return <div className="cv-app"><div className="cv-main"><div className="cv-inspector">
        <div style={{width:"278px"}}><fieldset>
          <Vector node={node} doc={doc} commit={ops=>{window.calls.push(ops);set(ops[0].scene)}}/>
        </fieldset></div>
      </div></div></div>;
    }
    createRoot(document.getElementById("root")).render(<App/>);`;
  const built = await build({
    root, configFile: false, logLevel: "error",
    plugins: [{name:"vector-test",resolveId(id){if(id==="vector-entry")return entry;},
      load(id){if(id===entry)return source;}}],
    build: {write:false,emptyOutDir:false,rolldownOptions:{input:"vector-entry"}},
  });
  await page.setContent('<div id="root"></div>');
  for (const out of built.output) {
    if (out.fileName.endsWith(".css")) await page.addStyleTag({content:out.source});
    if (out.type === "chunk") await page.addScriptTag({content:out.code,type:"module"});
  }
  await page.locator(".sui-vector").waitFor();
}

test("Anfasser, Verzweigung, Teilpfade, Grossansicht und wechselnde Masken im 244-px-Inspektor", async () => {
  await mount();
  const field = name => page.getByLabel(name, {exact:true});
  const click = name => page.getByRole("button", {name,exact:true}).click();
  const layers = () => page.evaluate(() => window.scene.layers);
  const calls = () => page.evaluate(() => window.calls.length);
  async function drag(name, dx, dy) {
    const box = await field(name).boundingBox();
    const canvas = await page.locator("canvas").boundingBox();
    const x = box.x + box.width / 2, y = box.y + box.height / 2;
    const before = await calls();
    await page.mouse.move(x,y);
    await page.mouse.down();
    await page.mouse.move(x + dx * canvas.width / 200, y + dy * canvas.height / 100, {steps:6});
    assert.equal(await calls(),before);
    await page.mouse.up();
    assert.equal(await calls(),before+1);
  }
  assert.equal(await page.locator(".sui-vector").evaluate(el => el.scrollWidth),278);
  await drag("Pfadpunkt 2",12,10);
  assert.equal((await layers())[0].d,"M 5 10 L 112 60 L 180 80");
  await field("Griffmodus").selectOption("mirror");
  assert.equal(await field("Segment").inputValue(),"curve");
  await drag("Ausgehender Griff",0,12);
  assert.deepEqual((await layers())[0].network.modes,[[0,1,"mirror"]]);
  await click("Abzweigung");
  await page.locator("canvas").click({position:{x:140,y:22}});
  assert.deepEqual((await layers())[0].network.joins,[[[0,1],[1,0]]]);
  await field("Teilpfad").selectOption("0");
  await click("Neuer Teilpfad");
  await page.locator("canvas").click({position:{x:65,y:15}});
  await page.locator("canvas").click({position:{x:89,y:33}});
  assert.equal(await field("Teilpfad").inputValue(),"2");
  await click("Verbinden");
  await field("Pfadpunkt 2 · Teilpfad 2").click();
  assert.equal(await field("Teilpfad").locator("option").count(),2);
  await click("Vergrössern");
  assert(await page.getByRole("dialog").isVisible());
  const bounds = await page.locator("canvas").boundingBox();
  assert(bounds.width>244);
  await click("Verkleinern");
  await field("Vektorebene").selectOption("1");
  await click("In Pfad umwandeln");
  assert.equal((await layers())[1].type,"path");
  await field("Boolesche Operation").selectOption("intersect");
  assert.equal((await layers())[1].blend,"intersect");
  await field("Maske").selectOption("2");
  assert.equal((await layers())[1].clipSource,2);
  await field("Maske").selectOption("");
  assert.equal((await layers())[1].clipSource,undefined);
  await field("Vektorebene").selectOption("3");
  await drag("Pfadpunkt 1",8,-10);
  assert.match((await layers())[3].d,/^M 70 32 /);
  await field("Vektorebene").selectOption("4");
  assert.equal((await layers())[4].d,"M50 50 A40 40 0 0 1 130 50");
  await click("Bézierkurven übernehmen");
  const converted=(await layers())[4].d;
  assert.equal(converted.match(/C/g).length,4);
  assert(!converted.includes("A"));
  await drag("Ausgehender Griff",5,3);
  assert.notEqual((await layers())[4].d,converted);
  assert.deepEqual((await layers())[0].stroke.dash,[3,4]);
  assert(await page.evaluate(() => window.calls.every(c => c.length===1 && c[0].op==="vector" && c[0].id==="test")));
});
