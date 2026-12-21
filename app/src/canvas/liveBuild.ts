import {useEffect,useRef,useState} from "react";
import type {RuiDoc,RuiNode} from "../lib/rui";
import {tree,gui} from "./model.ts";
import type {Workspace} from "./useWorkspace";
import {watchEnabled,watchEvent} from "./liveNavigation.ts";
import {applyLayoutContext,type LayoutContext} from "./liveScene.ts";

export type Stroke={id:string;parent?:string;index?:number;node?:RuiNode;op:string;type?:string;stacks?:unknown;paints?:unknown;fx?:unknown;action?:string;role?:"master"|"instance"};
export type Draft={thread:string;key:string;color?:string;steps:Stroke[];revision:string;orders?:Record<string,string[]>;context?:LayoutContext};
export type Brush=Draft & {start:number;pace:number;ended?:number};
export type DrawFrame={brushes:Brush[];indices:number[];draft:RuiDoc;boxes:Map<string,import("./model").Box>;menu?:string};
export type LiveRow={id:string;name:string;color:string;label:string;key:string;step:number;count:number;kind:string};
export function liveRows(frame?:DrawFrame):LiveRow[]{
 if(!frame)return [];
 return frame.brushes.flatMap((brush,i)=>{
   const ix=frame.indices[i],s=brush.steps[ix];
   if(!s)return [];
   return [{id:s.id,name:brush.thread,color:threadColor(brush.thread,brush.color),
     label:s.node?.name||s.id,key:brush.key,step:ix+1,count:brush.steps.length,
     kind:s.op==="remove"?"Entfernen":s.role==="instance"?"Instanz":s.role==="master"?"Komponente":s.node?.className||s.type||s.op}];
 });
}
type Pulse={drafts?:Draft[];active?:string[]};
const palette=["#7855F7","#097F9E","#D64672","#18854C","#BD500C","#365FD4"];
export function threadColor(thread:string,color?:string){
 if(color&&/^#[\da-f]{6}$/i.test(color))return color;
 let index=0;
 for(const c of thread)index=(index*31+c.charCodeAt(0))>>>0;
 return palette[index%palette.length];
}

export function useBuildSession(ws:Workspace|undefined,available:boolean){
 const [enabled,toggle]=useState(watchEnabled);
 useEffect(()=>{
   const sync=()=>toggle(watchEnabled());
   window.addEventListener("storage",sync);
   return ()=>window.removeEventListener("storage",sync);
 },[]);
 const [reduced,reduce]=useState(()=>matchMedia("(prefers-reduced-motion: reduce)").matches);
 const [brushes,set]=useState<Brush[]>([]);
 const [frame,publish]=useState<DrawFrame>();
 const readouts=useRef(new Map<string,HTMLElement>());
 const active=useRef<Brush[]>([]);
 const completed=useRef(new Set<string>());
 const recent=useRef(new Set<string>());
 const refresh=useRef(0);
 const positions=useRef(new Map<string,{x:number;y:number}>());
 const follow=enabled&&!!ws?.editable&&available;
 useEffect(()=>{
   const preference=matchMedia("(prefers-reduced-motion: reduce)");
   const change=()=>reduce(preference.matches);
   preference.addEventListener("change",change);
   return ()=>preference.removeEventListener("change",change);
 },[]);
 useEffect(()=>{
   positions.current.clear();active.current=[];completed.current.clear();set([]);publish(undefined);
 },[ws?.id,ws?.pageId,follow]);
 function pulse(){
   return follow?{follow,seen:active.current.map(b=>b.key),finished:[...completed.current]}:{};
 }
 function receive({drafts,active:keys}:Pulse){
   if(!follow||!drafts||!keys)return;
   const now=performance.now();
   let changed=false;
   const next=active.current.filter(b=>{
     if(!keys.includes(b.key)){
       if(b.ended===undefined){
         b.ended=now;
         completed.current.delete(b.key);
       }
       const timeline=ws?.activity??[],entry=timeline.findIndex(e=>e.gesture===b.key);
       const received=entry>=0&&timeline.slice(entry).some(e=>e.revision===ws?.revision);
       if(received||now-b.ended>4500||!recent.current.has(b.key)){changed=true;return false;}
       if(now-refresh.current>250){
         refresh.current=now;
         window.dispatchEvent(new Event("swissui-commit"));
       }
     }
     return true;
   });
   for(const d of drafts){
     if(!d.steps?.length||next.some(b=>b.key===d.key)||ws?.activity?.some(e=>e.gesture===d.key))continue;
     // A remount or a temporary pause must never replay the same gesture from zero.
     const marker="canvas.draw.starts";
     let started=Date.now();
     try{
       const parsed=JSON.parse(sessionStorage.getItem(marker)??"{}");
       const starts=new Map(Object.entries(parsed).filter(([,t])=>typeof t==="number"&&t<=started&&started-t<120000));
       const stored=starts.get(d.key);
       if(typeof stored==="number")started=stored;
       starts.set(d.key,started);
       sessionStorage.setItem(marker,JSON.stringify(Object.fromEntries([...starts].slice(-64))));
     }catch{/* storage may be unavailable */}
     const pace=Math.max(160,Math.min(1220,12500/d.steps.length,850+440/d.steps.length));
     next.push({...d,start:now-Math.max(0,Date.now()-started),pace});
     changed=true;
   }
   if(changed){active.current=next;set(next);if(!next.length)publish(undefined);}
 }
 function finish(key:string){
   if(active.current.some(b=>b.key===key&&!b.ended)){
     completed.current.add(key);recent.current.add(key);
     if(recent.current.size>64)recent.current.delete(recent.current.values().next().value!);
   }
 }
 return {enabled,reduced,follow,positions,brushes:follow?brushes:[],pulse,receive,finish,publish,readouts,
   frame:follow&&frame?.brushes===brushes?frame:undefined,
   toggle:()=>{localStorage.setItem("canvas.watch",enabled?"0":"1");toggle(!enabled);window.dispatchEvent(new Event(watchEvent));}};
}
export type BuildSession=ReturnType<typeof useBuildSession>;

// Project the completed steps and the current tool into a temporary render tree.
// The actual editor, undo history and exports always use the validated workspace.
export function stageDraft(source:RuiDoc,brushes:Brush[],indices:number[]){
 const doc=structuredClone(source);
 const registry=tree(doc);
 const extensions=(doc.extensions??={}) as Record<string,Record<string,Record<string,unknown>>>;
 const data=extensions["swissui.canvas"]??={};
 brushes.forEach((brush,i)=>{
   const ranks=new Map<string,Map<string,number>>();
   for(const [stepIndex,s] of brush.steps.slice(0,indices[i]+1).entries()){
     const old=registry.get(s.id);
     if(s.op==="remove"){
       if(old?.parent&&indices[i]>stepIndex){
         old.parent.children=old.parent.children?.filter(n=>n.id!==s.id);
         registry.delete(s.id);
       }
       continue;
     }
     const parent=s.parent&&registry.get(s.parent)?.node;
     if(!s.node||(!parent&&s.node.className!=="ScreenGui"))continue;
     const n=structuredClone(s.node);
     if(old?.node.children&&!["symbol","duplicate","group"].includes(s.op))
       n.children=[...n.children??[],...old.node.children.filter(gui)];
     if(!parent){
       const screens=doc.screens??(doc.root?[doc.root]:[]);
       const index=screens.findIndex(r=>r.id===n.id);
       if(index<0)screens.push(n);else screens[index]=n;
       if(doc.screens||screens.length>1){doc.screens=screens;delete doc.root;}else doc.root=n;
       registry.set(n.id,{node:n,depth:0,blocked:false});continue;
     }
     if(old?.parent&&old.parent!==parent)old.parent.children=old.parent.children?.filter(t=>t.id!==s.id);
     const list=parent.children??=[];
     const idx=list.findIndex(t=>t.id===s.id);
     if(s.index!==undefined){
       if(idx>=0)list.splice(idx,1);
       list.splice(s.index,0,n);
     }else if(idx<0){
       const order=brush.orders?.[parent.id];
       if(Array.isArray(order)&&!ranks.has(parent.id))ranks.set(parent.id,new Map(order.map((id,j)=>[id,j])));
       const rank=ranks.get(parent.id),at=rank?.get(n.id);
       const next=at===undefined?-1:list.findIndex(t=>(rank?.get(t.id)??-1)>at);
       list.splice(next<0?list.length:next,0,n);
     }else list[idx]=n;
     // Register the actual cloned children so the next operation can address a
     // nested instance, even while the original document is still unchanged.
     function indexNode(item:RuiNode,owner:RuiNode){
       const last=registry.get(item.id);
       if(last?.parent&&last.parent.id!==owner.id)
         last.parent.children=last.parent.children?.filter(c=>c.id!==item.id);
       registry.set(item.id,{node:item,parent:owner,depth:0,blocked:false});
       item.children?.forEach(child=>indexNode(child,item));
     }
     indexNode(n,parent);
     if(s.op==="symbol"||s.role){
       for(const [key,role] of [["masters","master"],["instances","instance"]] as const){
         const entries=data[key]??={};
         if(s.role===role)entries[s.id]??={};else delete entries[s.id];
       }
     }
     for(const attr of ["paints","stacks","fx"] as const){
       const values=data[attr]??={};
       if(s[attr])values[s.id]=s[attr];else delete values[s.id];
     }
   }
   applyLayoutContext(doc,brush.context);
 });
 return doc;
}
