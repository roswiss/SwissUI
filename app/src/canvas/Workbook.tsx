import {useEffect,useRef,useState} from "react";
import {Plus,Copy,Trash2,ArrowUp,ArrowDown,File,Check,Component,MessageCircle,Pencil,Send} from "lucide-react";
import {type RuiDoc,findNode} from "../lib/rui";
import {canvasApi,type Workspace} from "./useWorkspace";
import {uid,meta,tree,type Op,type Point} from "./model";
import "./workbook.css";
import {threadColor} from "./liveBuild";

type Props={doc:RuiDoc;id:string;edit:boolean;commit:(ops:Op[],ids?:string[])=>void;focus:(k:string)=>void};
import type {Aim,Preview} from "./livePreview";
export type Peer={key:string;name:string;color?:string;point?:number[];selected:string;pageId:string;preview?:Preview;aim?:Aim;changed:number};
type Discussion={messages:{author:string;text:string}[];resolved:boolean;target?:string};
type Master={name:string;variant:string};
type Slot={node:string;name:string;master:string;defaultMaster:string};
type Instance={
 master:string;map:Record<string,string>;overrides:Record<string,unknown>;
 slots?:Record<string,string>;availableSlots?:Record<string,Slot>;
 transitionOverrides?:Record<string,unknown>;fieldOverrides?:Record<string,unknown>;
};
type Local={masters?:Record<string,Master>;instances?:Record<string,Instance>;comments?:Record<string,Discussion>};
const local=(d:RuiDoc)=>meta(d) as Local;

export function Pages({ws,open,edit,commit}:{ws:Workspace;open:(id:string)=>void;edit:boolean;commit:Props["commit"]}){
 const [form,setForm]=useState(""),[name,setName]=useState("");
 const pages=ws.pages??[],i=pages.findIndex(p=>p.id===ws.pageId),page=pages[i];
 if(!page)return null;
 const action=(action:string,data:object={})=>commit([{op:"page",id:page.id,action,...data}],[]);
 function prepare(kind:string){
   setForm(kind);setName(kind==="rename"?page.name:kind==="duplicate"?page.name+" Kopie":"Seite "+(pages.length+1));
 }
 return <section className="cv-pages">
   <div className="cv-row"><strong>Pages</strong><span className="cv-spacer"/>
    <button title="Rename page" disabled={!edit} onClick={()=>prepare("rename")}><Pencil/></button>
    <button title="Duplicate page" disabled={!edit} onClick={()=>prepare("duplicate")}><Copy/></button>
    <button title="New page" disabled={!edit} onClick={()=>prepare("create")}><Plus/></button></div>
   {form&&<form className="cv-row" onSubmit={e=>{
     e.preventDefault();
     if(form==="remove")action("remove");
     else if(form==="rename")action(form,{name});
     else action(form,{from:page.id,id:uid("page"),name});
     setForm("");
   }}>
    {form==="remove"?<span>Remove page?</span>:<input autoFocus aria-label="Page name" required maxLength={100} value={name} onChange={e=>setName(e.target.value)} onFocus={e=>e.target.select()}/>}
    <button title="Apply" disabled={!edit}><Check/></button><button type="button" title="Cancel" onClick={()=>setForm("")}>×</button>
   </form>}
   <div className="cv-page-list">{pages.map(p=><div key={p.id} className="cv-row">
    <button className="cv-page" title={p.name} aria-pressed={page===p} onClick={()=>{setForm("");open(p.id)}}><File/><span>{p.name}</span></button>
    {page===p&&pages.length>1&&<div className="cv-row">
      <button title="Move page up" disabled={!edit||i===0} onClick={()=>action("order",{index:i-1})}><ArrowUp/></button>
      <button title="Move page down" disabled={!edit||i===pages.length-1} onClick={()=>action("order",{index:i+1})}><ArrowDown/></button>
      {page.id!=="main"&&<button title="Delete page" disabled={!edit} onClick={()=>prepare("remove")}><Trash2/></button>}
    </div>}
   </div>)}</div>
 </section>;
}

export function Symbols({doc,id,parent,edit,commit,focus}:{parent:string}&Props){
 const {masters={},instances={}}=local(doc);
 const layers=tree(doc);
 const selected=layers.get(id)?.node;
 const [name,rename]=useState(masters[id]?.name??selected?.name??"");
 const [variant,change]=useState(masters[id]?.variant??"Standard");
 const [slotName,setSlotName]=useState("");
 const owner=Object.keys(instances).find(k=>Object.values(instances[k].map).includes(id));
 const instance=owner?instances[owner]:undefined;
 const source=instance&&Object.keys(instance.map).find(k=>instance.map[k]===id);
 const master=masters[id];
 const choices=Object.keys(masters);
 const label=(key:string)=>masters[key]?masters[key].name+" · "+masters[key].variant:key;
 const command=(action:string,fields:object={},next=owner||id)=>commit([{op:"symbol",id:owner||id,action,...fields}],[next]);
 const slots=instance?.availableSlots??{};
 const slotLabel=(path:string)=>path.split("/").map((_,i,parts)=>slots[parts.slice(0,i+1).join("/")]?.name??parts[i]).join(" › ");
 // An instance inserted anywhere in a source tree is exposed on its enclosing component.
 const containing=new Set<string>();
 for(let current=selected;current;current=layers.get(current.id)?.parent){
   if(masters[current.id])containing.add(current.id);
 }
 const canNest=!instance&&containing.size>0&&!selected?.className.startsWith("UI");
 const insert=(key:string,nested=false)=>{
   const next=uid("instance"),offset=48+(Object.keys(instances).length%8)*24;
   commit([{op:"symbol",action:"insert",master:key,id:next,parent:nested?id:parent,
     ...(nested?{name:slotName.trim()||masters[key].name,position:[0,0]}:{position:[offset,offset]})}],[next]);
 };
 return <div className="cv-book">
  <strong><Component/> Components</strong>
  {instance&&owner?<fieldset disabled={!edit}>
    <label>Swap instance<select aria-label="Switch variant" value={instance.master} onChange={e=>command("swap",{master:e.target.value})}>
      {choices.map(k=><option key={k} value={k}>{label(k)}</option>)}
    </select></label>
    <button onClick={()=>focus(instance.master)}>Go to main component</button>
    {source&&(instance.overrides[source]||instance.transitionOverrides?.[source]||instance.fieldOverrides?.[source])!=null&&
      <button onClick={()=>command("reset",{target:id},id)}>Reset this layer</button>}
    {Object.entries(slots).map(([path,slot])=>{
      const blocked=new Set([instance.master,...Object.entries(slots).filter(([p])=>path.startsWith(p+"/")).map(([,s])=>s.master)]);
      const modified=[instance.slots,instance.overrides,instance.transitionOverrides,instance.fieldOverrides].some(group=>
        Object.keys(group??{}).some(k=>k===path||k.startsWith(path+"/")));
      return <div className="cv-book-item" key={path}>
       <button className="cv-go" title={"Slot auswählen · "+path} onClick={()=>focus(slot.node)}><Component/>{slotLabel(path)}</button>
       <label>Slot wechseln
        <select aria-label={"Slot "+slotLabel(path)} value={instance.slots?.[path]??""}
          onChange={e=>command("slot",{slot:path,master:e.target.value||null},slot.node)}>
         <option value="">Standard · {label(slot.defaultMaster)}</option>
         {choices.filter(k=>k!==slot.defaultMaster&&!blocked.has(k)).map(k=><option key={k} value={k}>{label(k)}</option>)}
        </select>
       </label>
       {modified&&<button onClick={()=>command("reset",{slot:path},slot.node)}>Reset slot</button>}
      </div>;
    })}
    <button onClick={()=>command("reset")}>Reset changes</button>
    <button onClick={()=>command("detach")}>Detach instance</button>
   </fieldset>:selected&&selected.className!=="ScreenGui"?<fieldset disabled={!edit}>
    <label>Name<input aria-label="Component name" maxLength={100} value={name} onChange={e=>rename(e.target.value)}/></label>
    <label>Variant<input aria-label="Variant name" maxLength={100} value={variant} onChange={e=>change(e.target.value)}/></label>
    <button className="cv-action" onClick={()=>command("define",{name,variant})} disabled={!name.trim()||!variant.trim()}>{master?"Definition aktualisieren":"Als Komponente speichern"}</button>
    {master&&<button onClick={()=>command("detach")}>Detach definition</button>}
    </fieldset>:<p>Select a frame or layer as a template.</p>}
  {canNest?<><p>Add a slot to the selected layer. Each instance can replace it independently.</p>
    <label>Slot name<input disabled={!edit} placeholder="Component name" maxLength={100} value={slotName} onChange={e=>setSlotName(e.target.value)}/></label>
   </>:<p>Eigene Texte und Farben bleiben beim Aktualisieren erhalten. Varianten verwenden denselben Komponentennamen.</p>}
  {choices.map(k=><div className="cv-book-item" key={k}>
    <button className="cv-go" onClick={()=>focus(k)}><Component/> {label(k)}</button>
    {canNest&&!containing.has(k)&&<button disabled={!edit} title={"Als Slot einsetzen · "+label(k)} onClick={()=>insert(k,true)}><Plus/> Use as slot</button>}
    <button disabled={!edit} title={"Einfügen · "+label(k)} onClick={()=>insert(k)}><Plus/> Insert instance</button>
  </div>)}
 </div>;
}

export function useRoom(ws:Workspace|undefined,selected:string,session?:import("./liveBuild").BuildSession,preview?:Preview){
 const build=useRef(session);
 build.current=session;
 const [key]=useState(()=>crypto.randomUUID());
 const [name,nickname]=useState(()=>localStorage.getItem("canvas.author")||"Studio "+key.slice(0,4));
 const [peers,update]=useState<Peer[]>([]);
 const pointer=useRef<(Point&{aim?:Aim})|undefined>(undefined);
 const wake=useRef<()=>void>(()=>{});
 const [color,tint]=useState(()=>threadColor(key,localStorage.getItem("canvas.tint")??undefined));
 const state=useRef({name,selected,color,preview});
 state.current={name,selected,color,preview};
 useEffect(()=>{wake.current();},[preview,selected]);
 useEffect(()=>{
   if(!ws)return;
   let active=true,timer=0,inflight=false,again=false;
   const room={id:ws.id,pageId:ws.pageId,key};
   async function pulse(){
     if(!active)return;
     if(inflight){again=true;return;}
     inflight=true;
     window.clearTimeout(timer);
     let delay=state.current.preview?100:1450;
     if(!document.hidden)try{
       const q=pointer.current;
       const response=await canvasApi("presence",{...room,...state.current,...build.current?.pulse(),point:q?[q.x,q.y]:undefined,aim:q?.aim}) as unknown as {peers:Peer[];active?:string[]};
       if(active){
         build.current?.receive(response);
         const current=response.peers;
         if(current.length)delay=state.current.preview?70:190;
         if(build.current?.follow)delay=response.active?.length||current.some(p=>p.preview)?75:220;
         update(old=>!old.length&&!current.length?old:current);
       }
     }catch{ /* The editor still works when presence is unavailable. */ }
     inflight=false;
     if(active)timer=window.setTimeout(pulse,again?0:delay);
     again=false;
   }
   wake.current=pulse;
   const leave=()=>void canvasApi("presence",{...room,leave:true}).catch(()=>{});
   const visibility=()=>{if(document.hidden)leave();else void pulse();};
   document.addEventListener("visibilitychange",visibility);
   window.addEventListener("pagehide",leave);
   update([]);pointer.current=undefined;void pulse();
   return ()=>{active=false;clearTimeout(timer);wake.current=()=>{};document.removeEventListener("visibilitychange",visibility);window.removeEventListener("pagehide",leave);leave();};
 },[ws?.id,ws?.pageId,key]);
 return {peers,pointer,name,color,changeColor:(c:string)=>{tint(c);localStorage.setItem("canvas.tint",c);},
   changeName:(n:string)=>{nickname(n);localStorage.setItem("canvas.author",n);}};
}

export function Team({doc,id,edit,commit,focus,room,ws,live,restore}:{ws:Workspace;room:ReturnType<typeof useRoom>;live:string[];restore:(k:string)=>void}&Props){
 const [versions,list]=useState<{version:string;time:number}[]>([]),[version,choose]=useState(""),[err,problem]=useState("");
 useEffect(()=>{
   let active=true;
   if(ws.editable)void canvasApi("history",{id:ws.id}).then(result=>{
     if(!active)return;
     const entries=(result as unknown as {versions:typeof versions}).versions;
     list(entries.filter(v=>v.version!==ws.revision));choose("");
   }).catch(e=>problem(e.message));
   return ()=>{active=false};
 },[ws.id,ws.revision,ws.editable]);
 const {comments={}}=local(doc);
 const [text,write]=useState(""),[reply,setReply]=useState(""),[done,show]=useState(false);
 const send=()=>{
   if(!text.trim())return;
   commit([{op:"comment",id:reply||uid("thread"),action:reply?"reply":"add",target:id||undefined,text,author:room.name.trim()||"Studio"}]);
   write("");setReply("");
 };
 return <div className="cv-book">
   <strong><MessageCircle/> Collaboration</strong>
   <label>Your display name<input value={room.name} maxLength={45} onChange={e=>room.changeName(e.target.value)}/></label>
   <label>Your cursor color<input type="color" style={{height:34,padding:3}} value={room.color} onChange={e=>room.changeColor(e.target.value)}/></label>
   <p>Lokale Sitzungen · {room.peers.length+1}</p>
   {room.peers.map(peer=><button key={peer.key} disabled={peer.pageId!==ws.pageId||!peer.selected} onClick={()=>focus(peer.selected)}>{peer.name} · {ws.pages.find(p=>p.id===peer.pageId)?.name}</button>)}
   {live.map(t=><p key={t}>KI · {t}</p>)}
   <details><summary>Versionsverlauf · {versions.length}</summary>
    <p>{err||"Lokale Stände aller Seiten. Du kannst die Wiederherstellung rückgängig machen."}</p>
    <label>Project version<select value={version} onChange={e=>choose(e.target.value)}>
      <option value="">Choose version</option>
      {versions.map(v=><option key={v.version} value={v.version}>{new Date(v.time*1000).toLocaleString("de-CH")} · {v.version.slice(0,6)}</option>)}
    </select></label>
    <button disabled={!edit||!version} onClick={()=>restore(version)}>Restore version</button>
   </details>
   <fieldset disabled={!edit}>
    <label>{reply?"Antwort":findNode(doc,id)?.name||"Seitenkommentar"}<textarea aria-label="Comment" value={text} maxLength={2000} onChange={e=>write(e.target.value)} placeholder="Design feedback"/></label>
    <button className="cv-action" disabled={!text.trim()} onClick={send}><Send/> {reply?"Antwort speichern":"Kommentieren"}</button>
    {reply&&<button onClick={()=>setReply("")}>Cancel</button>}
   </fieldset>
   <button onClick={()=>show(!done)}>{done?"Offene Kommentare":"Erledigte anzeigen"}</button>
   {Object.entries(comments).filter(([,v])=>v.resolved===done).map(([k,v])=><div className="cv-book-item" key={k}>
     {v.target&&<button className="cv-go" disabled={!findNode(doc,v.target)} onClick={()=>focus(v.target!)}>{findNode(doc,v.target)?.name||"Entfernte Ebene"}</button>}
     {v.messages.map((m,i)=><div key={i}><b>{m.author}</b><p>{m.text}</p></div>)}
     <div className="cv-row">
      <button disabled={!edit} onClick={()=>setReply(k)}>Reply</button>
      <button disabled={!edit} onClick={()=>commit([{op:"comment",id:k,action:done?"reopen":"resolve"}])}>{done?"Open":"Erledigt"}</button>
     </div>
   </div>)}
 </div>;
}
