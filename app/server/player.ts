import fs from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { build, type Plugin } from "vite";

// Nur den festen Player kompilieren. Projektdaten werden erst im Browser
// als JSON eingefügt und bleiben lokal.
export async function playerSource() {
  const root=fileURLToPath(new URL("../",import.meta.url));
  const entry=fileURLToPath(new URL("../src/reference/Player.tsx",import.meta.url));
  const result=await build({
    root,configFile:false,publicDir:false,logLevel:"error",
    define:{"process.env.NODE_ENV":JSON.stringify("production")},
    build:{write:false,minify:true,lib:{entry,name:"SwissUIPlayer",formats:["iife"]}},
  });
  const output=Array.isArray(result)?result[0]:result;
  if (!("output" in output)) throw new Error("Player konnte nicht erstellt werden.");
  const chunk=output.output.find(item=>item.type==="chunk" && item.isEntry);
  if (!chunk || chunk.type!=="chunk") throw new Error("Player fehlt.");
  const license=await fs.readFile(new URL("../node_modules/react/LICENSE",import.meta.url),"utf8");
  return "/* React, React DOM, Scheduler\n"+license+"*/\n"+chunk.code;
}

export function playerPlugin(): Plugin {
  const id="virtual:swissui-player";
  return {
    name:"swissui-player",
    resolveId(source){if (source===id) return "\0"+id;},
    async load(source){
      if (source!=="\0"+id) return;
      for (const file of ["Player.tsx","Mockup.tsx","layout.ts"]) {
        this.addWatchFile(fileURLToPath(new URL("../src/reference/"+file,import.meta.url)));
      }
      return "export default "+JSON.stringify(await playerSource())+";";
    },
  };
}
