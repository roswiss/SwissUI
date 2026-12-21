import {createHash} from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";

const hash=(value:string)=>createHash("sha256").update(value).digest("hex");
const refreshed=new Map<string,number>();
async function touch(file:string){
  const now=new Date();
  try{await fs.writeFile(file,"",{flag:"wx"});}
  catch{
    if((await fs.lstat(file)).isFile()&&await fs.realpath(file)===file)await fs.utimes(file,now,now);
  }
}

// Called only via the origin-checked local presence endpoint. Never accept paths from the client.
export async function drawings(repo:string,id:string,request:Record<string,unknown>){
  if(!request.follow||typeof request.pageId!=="string"||!/^[a-zA-Z][\w-]{0,79}$/.test(request.pageId))return;
  const dir=path.join(repo,"out","history",hash(id).slice(0,24),"draw-"+hash(request.pageId).slice(0,16));
  const now=Date.now();
  if(now-(refreshed.get(dir)??0)>800){
    if(await fs.realpath(id)!==id)return;
    let current=repo;
    for(const part of path.relative(repo,dir).split(path.sep)){
      current=path.join(current,part);
      try{await fs.mkdir(current);}catch{/* existing directory */}
      if(await fs.realpath(current)!==current)return;
    }
    await touch(path.join(dir,"watch"));
    for(const [key,t] of refreshed)if(now-t>5000)refreshed.delete(key);
    refreshed.set(dir,now);
  }
  if(await fs.realpath(dir)!==dir)return;
  const drafts=[],active:string[]=[];
  const known=Array.isArray(request.seen)?request.seen:[];
  const finished=Array.isArray(request.finished)?request.finished:[];
  for(const file of (await fs.readdir(dir)).filter(f=>/^[a-f0-9]{32}\.json$/.test(f))){
    if(active.length>=12)break;
    const key=file.slice(0,-5),full=path.join(dir,file);
    try{
      const stat=await fs.lstat(full);
      if(!stat.isFile()||now-stat.mtimeMs>115000||stat.size>8*1024*1024)continue;
      if(known.includes(key)){
        const flag=path.join(dir,key+(finished.includes(key)?".done":".seen"));
        if(!await fs.stat(flag).catch(()=>false))await touch(flag);
      }else{
        const data=JSON.parse(await fs.readFile(full,"utf8"));
        if(data.key!==key||!Array.isArray(data.steps)||typeof data.thread!=="string")continue;
        drafts.push(data);
      }
      active.push(key);
    }catch{/* the MCP transaction may have just finished */}
  }
  return {active,drafts};
}
