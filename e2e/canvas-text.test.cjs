const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { createRequire } = require("node:module");
const { pathToFileURL } = require("node:url");
const { launch, loadPlaywright } = require("../ai/render.js");
let browser, page;

before(async () => {
  browser = await launch(loadPlaywright().chromium);
  page = await browser.newPage();
  page.setDefaultTimeout(3000);
  await page.setContent('<style>.rui{position:absolute;display:flex}.txt{display:grid}</style><div id="viewport"></div><div id="editor"></div>');
  await page.addScriptTag({path:path.resolve(__dirname,"../renderer/renderer.js")});
});
after(async () => { await browser?.close(); });

function render(text, rich = true) {
  return page.evaluate(({text,rich}) => {
    const label={id:"title",className:"TextLabel",properties:{RichText:rich,Text:text,TextSize:14,
      Size:{$type:"UDim2",value:[0,0,0,0]},AutomaticSize:{$type:"Enum",enum:"AutomaticSize",value:"XY"}}};
    const doc={root:{id:"root",className:"ScreenGui",children:[label]}};
    const host=document.querySelector("#viewport");
    const result=window.RobloxUIRenderer.render(doc,host,{width:720,height:360});
    const part=host.querySelector(".txt span span");
    return {content:host.textContent,entry:result.layout[0],log:result.log,unsafe:!!host.querySelector("img,script,font,iframe"),
      style:part && [part.style.fontWeight,part.style.fontStyle,part.style.fontSize,part.style.color]};
  },{text,rich});
}

test("Native formatted runs render visibly and AutomaticSize measures glyphs instead of tags", async () => {
  const markup='<b><i><font color="#FF2200" size="32">Hallo</font></i></b> &amp; &lt;br&gt;';
  const result=await render(markup);
  assert.deepEqual(result.style,["700","italic","32px","rgb(255, 34, 0)"]);
  assert.equal(result.content,"Hallo & <br>");
  assert.equal(result.entry.plainText,result.content);
  assert.ok(result.entry.h>=32 && result.entry.w<(await render(markup,false)).entry.w);
  assert.equal(result.unsafe,false);
});

test("Unsupported tags remain inert and escaped tags stay literal", async () => {
  for(const text of ['<img src="http://invalid.example/" onerror="alert(1)">','<font size="9" foo="x">test</font>','<b>X</i>']) {
    const result=await render(text);
    assert.equal(result.content,text);
    assert.equal(result.unsafe,false);
    assert.ok(result.log.some(s=>s.includes("RichText")));
  }
  const safe=await render("<u>&lt;img&gt;</u><br/>&amp;lt;");
  assert.equal(safe.content,"<img>\n&lt;");
  assert.equal(safe.unsafe,false);
});

test("Inspector converts a UTF-16 selection after an emoji to Unicode code points",async()=>{
  const app=path.resolve(__dirname,"../app");
  const {build}=await import(pathToFileURL(createRequire(path.join(app,"package.json")).resolve("vite")).href);
  const entry=path.join(app,"rich-test.jsx");
  const bundle=await build({root:app,configFile:false,logLevel:"silent",define:{"process.env.NODE_ENV":JSON.stringify("production")},
    plugins:[{name:"inline",resolveId(id){if(id===entry)return entry;},load(id){
      if(id.endsWith("rich-test.jsx"))return `
        import React from "react";
        import {createRoot} from "react-dom/client";
        import RichText from "./src/canvas/RichText.tsx";
        const node={className:"TextLabel",id:"label",properties:{Text:"🚀 <b>Hallo</b>",RichText:true}};
        createRoot(document.getElementById("editor")).render(React.createElement(RichText,{node,commit:ops=>window.ops=ops}));
      `;}}],build:{write:false,lib:{entry,formats:["iife"],name:"Editor"}}});
  const output=(Array.isArray(bundle)?bundle[0]:bundle).output;
  await page.addScriptTag({content:output.find(c=>c.type==="chunk").code});
  const editor=page.getByLabel("Textinhalt");
  assert.equal(await editor.inputValue(),"🚀 Hallo");
  await page.locator("#viewport").evaluate(el=>el.hidden=true);
  await editor.press("End");
  await editor.press("Control+Shift+ArrowLeft");
  await page.getByRole("button",{name:"Kursiv"}).click();
  assert.deepEqual(await page.evaluate(()=>window.ops),[{op:"richText",id:"label",ranges:[{start:2,end:7,italic:true}]}]);
});
