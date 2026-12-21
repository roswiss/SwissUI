import { useEffect, useRef, useState } from "react";
import type { RuiDoc } from "../lib/rui";
import type { Op } from "./model";

export type Activity={thread:string;cursorColor?:string;gesture?:string;ids:string[];pageId:string;revision:string;previous:string;time:number};
export interface Workspace {
 activity?: Activity[];
 id:string;path:string;revision:string;editable:boolean;
 pageId:string;pages:{id:string;name:string}[];projectName:string;
 document:RuiDoc;resolved:RuiDoc;warnings?:string[];previous?:string;
}
type Answer = Workspace & {ok:boolean;unchanged?:boolean;error?:string;errors?:string[];asset?:{id:string};dataUrl?:string};
export async function canvasApi(action:string,fields:Record<string,unknown>={}):Promise<Answer>{
 const res=await fetch("/api/canvas",{method:"POST",headers:{"Content-Type":"application/json","X-SwissUI":"canvas"},
   body:JSON.stringify({...fields,action})});
 const data=await res.json() as Answer;
 if(!res.ok||!data.ok)throw new Error(data.errors?.slice(0,3).join(" · ")||data.error||"Aktion fehlgeschlagen");
 return data;
}
export function useWorkspace(initial:string,onOpen:(id:string)=>void){
 const [workspace,setWorkspace]=useState<Workspace>();
 const current=useRef<Workspace|undefined>(undefined);
 const [pending,setPending]=useState(0),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const [ops,setOps]=useState<Op[]>([]);
 const [failed,setFailed]=useState<Op[]>([]);
 const [undo,setUndo]=useState<string[]>([]),[redo,setRedo]=useState<string[]>([]);
 const [conflict,setConflict]=useState(false);
 const work=useRef(Promise.resolve()),generation=useRef(0),count=useRef(0);
 const token=useRef(0),mounted=useRef(false);
 const active=useRef(false);
 function show(d:Workspace){current.current=d;setWorkspace(d);}
 function fresh(d:Workspace){
   show(d); setUndo([]);setRedo([]);setOps([]);setConflict(false);
 }
 async function open(id?:string,action="open",name?:string,pageId?:string){
   if(count.current)return;
   const ticket=++token.current;
   setError(""); setNotice("");setPending(1);active.current=true;
   try{
     const d=await canvasApi(action,{id,name,pageId:pageId??(id===current.current?.id?current.current?.pageId:undefined)});
     if(!mounted.current||ticket!==token.current)return;
     if(current.current?.id===d.id&&current.current.revision===d.revision&&!conflict)show(d);
     else fresh(d);
     setFailed([]);onOpen(d.id);
   }catch(e){if(ticket===token.current)setError((e as Error).message);}
   finally{if(ticket===token.current){setPending(0);active.current=false;}}
 }
 useEffect(()=>{
   mounted.current=true;
   if(initial)void open(initial);
   return ()=>{mounted.current=false;token.current++;};
 },[]); // The editor owns its active document until the user explicitly changes it.

 // Changes from an external MCP process never replace a gesture in progress.
 useEffect(()=>{
   if(!workspace||pending||ops.length||conflict)return;
   let cancelled=false,reading=false;
   const poll=async()=>{
     const d=current.current;
     if(cancelled||reading||!d||active.current||count.current||document.hidden)return;
     reading=true;
     try{
       const next=await canvasApi("open",{id:d.id,pageId:d.pageId,knownRevision:d.revision});
       if(cancelled||next.unchanged||d!==current.current||active.current||count.current)return;
       const focused=document.activeElement;
       if((focused instanceof HTMLInputElement||focused instanceof HTMLTextAreaElement)&&!focused.closest(".cv-book,.cv-search,.sui-agents")){
         // Keep the draft. Its eventual save can still merge against a disjoint edit.
         return;
       }
       fresh(next);setNotice("Externe Änderung geladen");
     }catch(e){if(!cancelled)setError((e as Error).message);}
     finally{reading=false;}
   };
   const timer=setInterval(poll,1700);
   window.addEventListener("focus",poll);
   window.addEventListener("swissui-commit",poll);
   return ()=>{cancelled=true;clearInterval(timer);window.removeEventListener("focus",poll);window.removeEventListener("swissui-commit",poll);};
 },[workspace,pending,ops,conflict]);

 useEffect(()=>{
   function warn(e:BeforeUnloadEvent){if(count.current){e.preventDefault();e.returnValue=true;}}
   window.addEventListener("beforeunload",warn);
   return ()=>window.removeEventListener("beforeunload",warn);
 },[]);

 function commit(batch:Op[],done?:(result:Workspace)=>void){
   if(!batch.length)return;
   if(!current.current?.editable||active.current||conflict){
     setError(conflict?"Die Datei wurde extern geändert. Vor dem nächsten Speichern neu laden.":"Zuerst eine eigene Kopie anlegen.");
     setFailed(batch);setOps([]);return;
   }
   const gen=generation.current;
   const id=current.current.id;
   setError("");setNotice("");setOps(batch);setPending(++count.current);
   work.current=work.current.then(async()=>{
     if(gen!==generation.current||id!==current.current?.id){
       setFailed(old=>[...old,...batch]);return;
     }
     const d=current.current;
     const saved=await canvasApi("save",{id,pageId:d.pageId,revision:d.revision,ops:batch,merge:true});
     if(!mounted.current)return;
     show(saved);
     if(saved.revision!==d.revision){
       if(saved.previous&&saved.previous!==d.revision){
         setUndo([saved.previous]);setNotice("Parallele Änderungen zusammengeführt");
       }else setUndo(prev=>[...prev.slice(-98),d.revision]);
       setRedo([]);
     }
     done?.(saved);
   }).catch(e=>{
     generation.current++;setFailed(batch);setError(e.message);
     if(/revision|version|konflikt|zwischenzeitlich|geändert/i.test(e.message))setConflict(true);
   }).finally(()=>{
     setPending(--count.current);
     setOps(o=>o===batch?[]:o);
   });
 }
 async function restore(forward=false,version?:string){
   const d=current.current,target=version??(forward?redo:undo).at(-1);
   if(!d||!target||active.current||count.current||conflict)return;
   active.current=true;setPending(1);setError("");
   try{
     const incoming=await canvasApi("restore",{id:d.id,pageId:d.pageId,revision:d.revision,version:target});
     show(incoming);setOps([]);
     if(version){
       setUndo(prev=>[...prev,d.revision]);setRedo([]);setNotice("Projektversion geladen");
     }else{
       (forward?setUndo:setRedo)(prev=>[...prev,d.revision]);
       (forward?setRedo:setUndo)(prev=>prev.slice(0,-1));
     }
   }catch(e){setError((e as Error).message);}
   finally{active.current=false;setPending(0);}
 }
 return {workspace,open,pending,ops,preview:setOps,commit,restore,canUndo:!!undo.length,canRedo:!!redo.length,
   error,setError,notice,setNotice,failed,conflict,clear:()=>{setFailed([]);setError("");setNotice("");}};
}
