// Lokale, isolierte Browserseite. Das Projekt wird ausschliesslich als Blob gelesen.
import fs from "node:fs";
import path from "node:path";
import {fileURLToPath, pathToFileURL} from "node:url";
import {createRequire} from "node:module";
import browserAPI from "./render.js";

const here=path.dirname(fileURLToPath(import.meta.url));
const local=createRequire(path.join(here,"../app/package.json"));
const {rolldown}=await import(pathToFileURL(local.resolve("rolldown")).href);
const [source,tmp]=process.argv.slice(2);
const build=await rolldown({input:path.join(here,"bildstudio_canvas.browser.js"),platform:"browser"});
const {output}=await build.generate({format:"iife"});
await build.close();
const browser=await browserAPI.launch(browserAPI.loadPlaywright().chromium);
try {
  const p=await browser.newPage();
  let counter=0;
  await p.exposeFunction("storePNG",encoded=>{
    const file=String(counter++)+".png";
    fs.writeFileSync(path.join(tmp,file),Buffer.from(encoded,"base64"),{flag:"wx"});
    return file;
  });
  const base="http://swissui.invalid/";
  await p.route("**/*",route=>{
    const url=route.request().url();
    if(url===base) return route.fulfill({contentType:"text/html",body:"<!doctype html><meta charset=utf-8>"});
    if(url===base+"project") return route.fulfill({path:source,contentType:"application/octet-stream"});
    return route.abort();
  });
  await p.goto(base);
  await p.addScriptTag({content:output[0].code});
  process.stdout.write(JSON.stringify(await p.evaluate(()=>window.prepareNative())));
} finally {
  await browser.close();
}
