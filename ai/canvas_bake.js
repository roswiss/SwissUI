// Local, transparent render pass. Input contains only isolated, validated layer
// documents. No full scene, external URLs or caller-controlled output paths.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const {loadPlaywright, launch} = require("./render.js");

async function main() {
  const {jobs, scale} = JSON.parse(fs.readFileSync(0, "utf8"));
  if (!Array.isArray(jobs) || jobs.length > 64 || !(scale >= 1 && scale <= 4)) throw Error("Ungültiger Renderauftrag");
  const browser = await launch(loadPlaywright().chromium);
  const output = [];
  try {
    const page = await browser.newPage({deviceScaleFactor: scale, viewport: {width: 32, height: 32}});
    await page.route("**/*", route => route.abort());
    await page.setContent(`<style>html,body{margin:0;background:transparent;overflow:hidden}
      #viewport{position:relative;overflow:hidden}
      .rui{position:absolute;box-sizing:border-box;display:flex}</style><div id="viewport"></div>`);
    await page.addScriptTag({path:path.join(__dirname, "../renderer/renderer.js")});
    for (const {doc, width, height} of jobs) {
      if (![width,height].every(n => Number.isInteger(n) && n > 0 && n * scale <= 4096)) throw Error("Ungültige Bildgrösse");
      try {
        await page.setViewportSize({width, height});
        await page.evaluate(async ({doc,width,height}) => {
          const host = document.getElementById("viewport");
          Object.assign(host.style, {width:width+"px", height:height+"px"});
          const result = window.RobloxUIRenderer.render(doc, host,
            {width, height, manualInput:true, play:false, useFontMetrics:false});
          const element = host.querySelector('[data-rui-id="surface"]');
          const b = element?.getBoundingClientRect();
          if (!b || b.width !== width || b.height !== height || b.x || b.y) throw Error("Einzelfläche passt nicht in den Bildausschnitt");
          if (result.log.some(msg => /Bild-Asset|ImageRect|ScaleType|TileSize/.test(msg))) throw Error("Unvollständige Bildquelle");
          const preload = doc.assets.map(a => {
            const img = new Image();
            img.src = a.source.preview;
            return img;
          });
          await Promise.all([...preload,...document.images].map(i => i.decode()));
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }, {doc,width,height});
        const png = await page.screenshot({type:"png",omitBackground:true,animations:"disabled",timeout:5000});
        output.push({png:png.toString("base64")});
      } catch (e) {
        output.push({error:String(e.message).slice(0,200)});
      }
    }
  } finally {
    await browser.close();
  }
  process.stdout.write(JSON.stringify(output));
}
main().catch(e => { console.error(e.message); process.exitCode = 1; });
