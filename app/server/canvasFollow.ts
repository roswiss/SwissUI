import fs from "node:fs/promises";
import path from "node:path";
import {randomUUID} from "node:crypto";
import {setTimeout as delay} from "node:timers/promises";

const tabs=new Map<string,number>();
let lastBeat=0;
let pending=Promise.resolve();
async function write(dir:string,file:string,value:unknown){
  const tmp=path.join(dir,randomUUID()+".tmp");
  await fs.writeFile(tmp,JSON.stringify(value),{flag:"wx"});
  try{
    for(let retry=0;;retry++){
      try{return await fs.rename(tmp,path.join(dir,file));}
      catch(error){
        // Windows can briefly keep the old file open while a viewer is reading.
        if(retry>=5||!["EPERM","EBUSY","EACCES"].includes((error as NodeJS.ErrnoException).code??""))throw error;
        await delay(8*2**retry);
      }
    }
  }catch(error){
    await fs.unlink(tmp).catch(()=>{});
    throw error;
  }
}

// Only available behind canvasRequest's local origin and request-header checks.
export async function watchCanvas(repo:string,docs:ReadonlyMap<string,unknown>,body:Record<string,unknown>,port:number){
  const {tab, enabled, leave, setup}=body;
  if(typeof tab!=="string"||!/^[-a-f0-9]{36}$/.test(tab)||typeof enabled!=="boolean")throw Error("Sitzung fehlt");
  const out=path.join(repo,"out"),dir=path.join(out,"canvas-follow");
  for(const d of [out,dir]){
    try{await fs.mkdir(d);}catch{/* Check before use. */}
    if(await fs.realpath(d)!==d)throw Error("Ungültiger Sitzungsordner");
  }
  const time=Date.now();
  for(const [key,at] of tabs)if(time-at>6000)tabs.delete(key);
  if(!leave&&enabled)tabs.set(tab,time);
  else tabs.delete(tab);
  if(setup||leave||time-lastBeat>1100){
    lastBeat=time;
    const open=tabs.size>0;
    // Concurrent tab mounts must not race to replace the same two files.
    const publish=pending.then(async()=>{
      if(setup&&!leave)await write(dir,"settings.json",{enabled,port});
      await write(dir,"viewer.json",{at:time/1000,open});
    });
    pending=publish.catch(()=>{});
    await publish;
  }
  if(!enabled||leave)return {};
  try{
    const file=path.join(dir,"target.json");
    const stat=await fs.lstat(file);
    if(!stat.isFile()||stat.size>4096||time-stat.mtimeMs>20000)return {};
    const target=JSON.parse(await fs.readFile(file,"utf8"));
    if(typeof target.id!=="string"||!docs.has(target.id)||!target.id.startsWith(path.join(repo,"documents")+path.sep)
       ||typeof target.pageId!=="string"||!/^[a-zA-Z][\w-]{0,79}$/.test(target.pageId)
       ||typeof target.key!=="string"||!/^[a-f0-9]{32}$/.test(target.key)
       ||typeof target.thread!=="string"||!Number.isFinite(target.at)||Math.abs(time-target.at*1000)>20000)return {};
    return {target};
  }catch{return {};}
}
