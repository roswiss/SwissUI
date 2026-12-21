// Der Geometriebefehl benötigt keinen Browser und erzeugt keine Grafikdateien.
const fs=require("node:fs");
(async()=>{
  const data=JSON.parse(fs.readFileSync(0,"utf8"));
  if(process.argv[2]==="edit"){
    const {editScene}=await import("../app/src/canvas/vectorGeometry.mjs");
    process.stdout.write(JSON.stringify(editScene(data.scene,data.edits)));
    return;
  }
  const {loadPlaywright,launch}=require("./render.js");
  const {renderVector}=await import("../app/src/canvas/vectorRender.mjs");
  const browser=await launch(loadPlaywright().chromium);
  try{
    const page=await browser.newPage();
    process.stdout.write(await page.evaluate(renderVector,data));
  }finally{await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1});
