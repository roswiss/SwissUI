import {useEffect, useMemo, useRef, useState} from "react";
import {ArrowLeft,Layers3,Image as Photo, Sparkles,Variable,Undo2,Redo2,Plus,Copy,Play,Square,Download,Monitor,ChevronDown,PanelLeft,PanelRight,X,Grid2X2,ImagePlus,FilePlus2,FileJson,FileImage,CodeXml,SunMoon,Magnet,Maximize2,RotateCcw} from "lucide-react";
import {rootsOf,DEVICES,findNode,type RuiDoc,type LiveEntry,type DocEntry} from "../lib/rui";
import {download} from "../lib/zip";
import {RobloxPanel} from "./RobloxPanel";
import {BrandMark} from "../components/BrandMark";
import {Box as RobloxIcon} from "lucide-react";
import {canvasApi,useWorkspace} from "./useWorkspace";
import {tree,meta,prop,auto,uid,surface,gui,moveOp,designSize,simulate,activeRules,existingPaint,paintOp,defaultPaint,layerDepth,layerPlacement,paintOrder,type Op,type Box,type Tool,type Point} from "./model";
import {Stage,type Camera} from "./Stage";
import Layers from "./Layers";
import Inspector from "./Inspector";
import Variables from "./Variables";
import {Pages,Symbols,Team,useRoom} from "./Workbook";
import {Component,MessageCircle} from "lucide-react";
import FigImport from "./FigImport";
import AgentTasks from "./AgentTasks";
import {useBuildSession,threadColor,liveRows} from "./liveBuild";
import {editing,useFollowDestination,type Destination} from "./liveNavigation";
import {drawingView} from "./liveScene";
import {menuBoards} from "./menuBoards";
import {previewOf} from "./livePreview";
import {MousePointer2} from "lucide-react";
import {motionFor,type Motion} from "./motion";
import "./canvas.css";

type Props={docs:DocEntry[];initial:string;live:LiveEntry[];onOpen:(id:string)=>void;exit:()=>void;destination?:Destination;arrived:()=>void};
const empty:RuiDoc={};
const tabs=[["File",Layers3],["AI",Sparkles],["Assets",Photo],["Components",Component],["Variables",Variable],["Team",MessageCircle]] as const;
type Display="left"|"right"|"dark"|"grid"|"snap";
const preference=(k:string,f:boolean)=>localStorage.getItem("canvas."+k)===null?f:localStorage.getItem("canvas."+k)==="1";
const safeName=(n:string)=>n.replace(/[^a-zA-Z0-9_-]+/g,"-")||"Design";
const byPath=(p:string)=>p.replaceAll("\\","/").split("/").at(-1);
function playable(doc:RuiDoc,values:Record<string,unknown>){
 const temp=structuredClone(doc);
 const vars=(temp.state as any)?.variables??{};
 for(const [k,v] of Object.entries(values))if(Object.hasOwn(vars,k)){
   vars[k].default=v;delete vars[k].mock;
 }
 return temp;
}
export default function Canvas({docs,initial,live,onOpen,exit,destination,arrived}:Props){
 const api=useWorkspace(initial,onOpen);
 const {workspace:ws,pending,commit:save,ops,error,notice,setError,setNotice}=api;
 const [ids,select]=useState<string[]>([]),[hover,setHover]=useState("");
 const [tool,chooseTool]=useState<Tool>("select");
 const [stopIndex,pickStop]=useState(0);
 useEffect(()=>pickStop(0),[ids[0],ws?.id]);
 const [theme,setTheme]=useState<string>();
 const [tab,setTab]=useState("Design"),[panel,setPanel]=useState("File");
 const [view,setView]=useState<Camera>({x:0,y:0,z:1});
 const [focus,setFocus]=useState({key:"",count:0});
 const [boxes,setBoxes]=useState(new Map<string,Box>());
 const [device,setDevice]=useState("design");
 const [dialog,setDialog]=useState(""),[docName,rename]=useState("");
 const [busy,setBusy]=useState(""),[playing,play]=useState(false);
 const [exporting,setExporting]=useState(false);
 const available=!ops.length&&!pending&&!busy&&!api.conflict&&!dialog&&!exporting;
 const session=useBuildSession(ws,available);
 const [values,setValues]=useState<Record<string,unknown>>({});
 const broadcast=useMemo(()=>playing?previewOf({revision:ws?.revision,values,theme}):undefined,[playing,ws?.revision,values,theme]);
 const room=useRoom(ws,ids[0]||"",session,broadcast);
 const motion=useRef<Motion|undefined>(undefined);
 const [json,code]=useState("");
 const [panels,display]=useState<Record<Display,boolean>>(()=>({left:innerWidth>850,right:innerWidth>700,
    dark:preference("dark",true),grid:preference("grid",true),snap:preference("snap",true)}));
 const imageFile=useRef<HTMLInputElement>(null);
 const copied=useRef<{path:string;ids:string[]}>({path:"",ids:[]});
 const raw=ws?.document??empty,source=ws?.resolved??empty;
 const frames=useMemo(()=>tree(raw),[raw]);
 const liveDoc=session.frame?.draft;
 const layerFrames=useMemo(()=>liveDoc?tree(liveDoc):frames,[liveDoc,frames]);
 const drawing=liveRows(session.frame);
 // One-way projection only. A viewer never republishes another session's prototype.
 const watching=available&&!playing&&session.enabled&&!session.brushes.length&&!!ws&&!json.trim();
 const peers=room.peers.filter(peer=>peer.pageId===ws?.pageId);
 const presenter=watching?peers.filter(peer=>peer.preview&&peer.preview.revision===ws?.revision)
   .sort((a,b)=>b.changed-a.changed)[0]:undefined;
 const activity=watching&&!presenter?live.filter(l=>l.doc===ws?.id&&l.focus&&frames.has(l.focus))
   .sort((a,b)=>Date.parse(b.updatedAt)-Date.parse(a.updatedAt))[0]:undefined;
 const focusId=activity?.focus??"";
 const route=useMemo(()=>focusId?drawingView(source,[focusId]):undefined,[source,focusId]);
 // Cursor positions change more often than menu state. Reuse the projected tree across pulses.
 const snapshot=presenter?.preview?JSON.stringify(presenter.preview.values):"";
 const doc=useMemo(()=>playing?playable(source,values):snapshot?playable(source,JSON.parse(snapshot)):
   route?route.project(source):simulate(source,ops),[source,ops,playing,values,snapshot,route]);
 const following=presenter?{label:presenter.name+" · Prototyp",id:presenter.aim?.id||"",prototype:true}:
   activity?{label:[activity.thread,route?.title,frames.get(focusId)?.node.name||focusId].filter((s,i,a)=>s&&a.indexOf(s)===i).join(" · "),id:focusId,prototype:false}:undefined;
 const selected=frames.get(ids[0])?.node;
 const design=designSize(raw),devicePreset=DEVICES.find(d=>d.id===device);
 const {w,h}=devicePreset??design;
 const roots=rootsOf(raw);
 let root=frames.get(ids[0]);
 while(root?.parent)root=frames.get(root.parent.id);
 const parent=root?.node.id??roots.at(-1)?.id??"main-gui";
 const edit=!!ws?.editable&&!api.conflict&&!playing;
 function setTool(t:Tool){
   if(t==="gradient"&&edit&&selected&&ids.length===1&&frames.get(selected.id)?.parent&&!frames.get(selected.id)?.blocked&&!existingPaint(doc,selected)){
     const color=prop(selected,"BackgroundColor3");
     commit([paintOp(selected,defaultPaint(typeof color==="string"?color:"#785BDD"))]);
   }
   chooseTool(t);
 }
 const approx=Object.values(meta(raw).paints??{}).filter(g=>g.nativeApproximation).length;
 const title=ws?.projectName||raw.meta?.name||"Draft";
 const stacks=Object.keys(meta(raw).stacks??{}).length;
 const mode=busy||pending?"Working …":api.conflict?"Conflict":error?"Review change":ws?.editable?"Saved":"Read-only";
 const fit=(key="")=>setFocus(v=>({key,count:v.count+1}));
 const assets=(source.assets??[]) as {id:string;kind:string;source?:{file?:string}}[];
 function toggle(k:string){
   const key=k as Display;
   const single=innerWidth<780&&["left","right"].includes(key)&&!panels[key];
   display({...panels,...(single?{left:false,right:false}:{}),[key]:!panels[key]});
   localStorage.setItem("canvas."+k,panels[key]?"0":"1");
 }
 function commit(batch:Op[],selection?:string[]){
   if(!edit){setError("Bitte eine bearbeitbare Kopie öffnen oder die Vorschau beenden.");return;}
   const placed=batch.map(op=>{
     const instance=op.op==="symbol"&&op.action==="insert";
     if(!(op.op==="create"||instance)||typeof op.parent!=="string"||"z" in op||op.properties)return op;
     const master=instance?frames.get(String(op.master))?.node:undefined;
     const top=paintOrder(frames.get(op.parent)?.node.children??[],boxes).at(-1);
     if(!top)return op;
     const z=layerDepth(top,boxes);
     return z>(master?layerDepth(master,boxes):1)?{...op,z}:op;
   });
   try{save(activeRules(raw,boxes,placed),()=>{if(selection)select(selection);});}
   catch(e){api.preview([]);setError((e as Error).message);}
 }
 function resetPlay(){
   motion.current=undefined;
   play(false);setValues({});setTheme(undefined);setNotice("");
 }
 function startPlay(){
   let item=frames.get(ids[0]);
   while(item?.parent&&item.parent.id!==source.root?.id)item=frames.get(item.parent.id);
   const menu=menuBoards(source,w,h).find(b=>b.id===item?.node.id);
   select([]);setTool("select");play(true);setValues(menu?{view:menu.value}:{});fit();
 }
 function activate(id:string,trigger="Activated",percent?:number){
   if(session.brushes.length)return;
   const node=findNode(source,id);
   if(prop(node??undefined,"Interactable",true)===false)return;
   const playSound=(event:string)=>{
     let owner=frames.get(id);
     while(owner){
       const sound=meta(raw).fx?.[owner.node.id]?.sound;
       if(sound){window.SwissUIFx?.sound(sound,event);break;}
       owner=owner.parent?frames.get(owner.parent.id):undefined;
     }
   };
   if(trigger==="MouseEnter"||trigger==="SelectionGained")playSound("hover");
   if(trigger==="Activated"&&percent===undefined)playSound("click");
   const handlers=node?.events;
   const events=[trigger,...(trigger==="Activated"?["MouseButton1Click"]:[])].flatMap(k=>Array.isArray(handlers?.[k])?handlers[k] as string[]:[]);
   if(!events.length)return;
   motion.current=motionFor(source,id,trigger)??(trigger==="Activated"?motionFor(source,id,"MouseButton1Click"):undefined);
   if(motion.current?.kind==="scale"&&node?.tags?.includes("PrototypeShrinkExit"))
     motion.current={...motion.current,shrinkExit:true};
   const changes:Record<string,unknown>={};
   for(const name of events){
     const action=(source.actions as any[])?.find(a=>a.id===name);
     if(!action)continue;
     const v=(source.state as any)?.variables?.[action.variable];
     if(action.kind==="setTheme")setTheme(action.theme);
     else if(v&&(!v.source||v.source==="local")&&action.kind==="toggleState")changes[action.variable]=!(changes[action.variable]??values[action.variable]??v.default);
     else if(v&&(!v.source||v.source==="local")&&action.kind==="setState"){
       const value=percent!==undefined&&v.type==="number"?percent:action.value;
       if(value&&typeof value==="object"&&value.$state)
         changes[action.variable]=changes[value.$state]??values[value.$state]??(source.state as any)?.variables?.[value.$state]?.default;
       else if(typeof value!=="object")changes[action.variable]=value;
       else setNotice("Dieser Ausdruck benötigt das Spiel.");
     }else setNotice("Die Aktion "+action.kind+" läuft nur im Spiel.");
   }
   // A colour or a counter update alone is not navigation.
   if(trigger==="Activated"&&Object.keys(changes).length){
     for(const {node} of frames.values()){
       const screen=node.className==="ScreenGui";
       const binding=node.properties?.[screen?"Enabled":"Visible"] as {$state?:string}|undefined;
       const key=binding?.$state;
       if(!key||!(key in changes)||changes[key]===(values[key]??(source.state as any)?.variables?.[key]?.default))continue;
       if(screen||node.children?.some(child=>child.className.endsWith("Button"))){
         playSound("menu");break;
       }
     }
   }
   if(Object.keys(changes).length)setValues(current=>({...current,...changes}));
 }
 useEffect(()=>{
   select([]);setTool("select");setDevice("design");setBoxes(new Map());setHover("");resetPlay();fit();
 },[ws?.id,ws?.pageId]);
 useEffect(()=>{
   if(session.brushes.length&&!editing()&&!json.trim()&&!["Team","AI"].includes(panel))setPanel("File");
 },[session.brushes.length>0]);
 useEffect(()=>{if(ids.some(k=>!frames.has(k)))select(ids.filter(k=>frames.has(k)));},[frames]);
 useEffect(()=>{if(!notice)return;const t=setTimeout(()=>setNotice(""),4000);return ()=>clearTimeout(t);},[notice]);
 function copyText(text:string){void navigator.clipboard.writeText(text).then(()=>setNotice("In die Zwischenablage kopiert"),()=>setError("Zwischenablage nicht verfügbar."));}
 function command(cmd:string){
   if(cmd==="undo"||cmd==="redo"){void api.restore(cmd==="redo");return;}
   if(cmd==="copy"){copied.current={ids:[...ids],path:ws?.path||""};setNotice("Ebenen kopiert");return;}
   const keys=cmd==="paste"&&copied.current.path===ws?.path?copied.current.ids:ids;
   if(!edit||!keys.length)return;
   const list=keys.map(k=>frames.get(k)).filter(f=>!!f&&f.parent).filter(f=>{
     let ancestor=f?.parent;while(ancestor){if(keys.includes(ancestor.id))return false;ancestor=frames.get(ancestor.id)?.parent;}return true;
   });
   if(!list.length)return;
   const id=list[0]!.node.id;
   if(cmd==="duplicate"||cmd==="paste"){
     const copies=list.map(f=>({op:"duplicate",id:f!.node.id,newId:uid("copy"),name:(f!.node.name||"Ebene")+" Copy",dx:20,dy:20}));
     commit(copies,copies.map(c=>c.newId));return;
   }
   if(cmd==="delete")commit(list.map(f=>({op:"remove",id:f!.node.id})),[]);
   if(cmd==="group"&&keys.length>1){
      const key=uid("group");commit([{op:"group",ids:keys,id:key,name:"Gruppe"}],[key]);
   }
   if(cmd==="ungroup")commit([{op:"ungroup",id}],list[0]!.node.children?.filter(gui).map(n=>n.id)??[]);
   if(cmd==="up"||cmd==="down"){
     const parent=list[0]!.parent!,node=list[0]!.node;
     const siblings=paintOrder(parent.children??[],boxes);
     const forward=cmd==="up";
     const other=siblings[siblings.indexOf(node)+(forward?1:-1)];
     if(other)commit(layerPlacement(node,parent,other,forward,boxes));
   }
 }
 function insertAsset(asset:{id:string},point?:Point,extra=false,width=240,height=180){
   const id=uid("image"),q=point??{x:w/2-width/2,y:h/2-height/2};
   commit([...(extra?[{op:"asset",value:asset}]:[]),{op:"create",id,parent,type:"image",image:asset.id,name:"Bild",size:[width,height],position:[Math.round(q.x),Math.round(q.y)]}],[id]);
 }
 async function image(file?:File,point?:Point){
   if(!edit)return;
   if(!file){imageFile.current?.click();return;}
   try{
     if(!["image/png","image/jpeg","image/webp"].includes(file.type)||file.size>8*1024*1024)throw new Error("PNG, JPEG oder WebP bis 8 MB wählen.");
     setBusy("Bild wird importiert …");
     const dataUrl=await new Promise<string>((yes,no)=>{const r=new FileReader();r.onload=()=>yes(String(r.result));r.onerror=no;r.readAsDataURL(file);});
     const result=await canvasApi("asset",{dataUrl});
     const bitmap=await createImageBitmap(file),k=Math.min(1,Math.max(100,w*.6)/bitmap.width,Math.max(100,h*.6)/bitmap.height);
     if(result.asset)insertAsset(result.asset,point,!assets.find(a=>a.id===result.asset!.id),Math.max(1,Math.round(bitmap.width*k)),Math.max(1,Math.round(bitmap.height*k)));
     bitmap.close();
   }catch(e){setError((e as Error).message);}finally{setBusy("");}
 }
 useEffect(()=>{
   const key=(e:KeyboardEvent)=>{
     if((e.target as Element)?.closest?.("input,textarea,select,[contenteditable]")||exporting)return;
     const k=e.key.toLowerCase(),ctrl=e.ctrlKey||e.metaKey;
     if(k==="escape"){
       if(dialog)setDialog("");else if(playing)resetPlay();else if(tool!=="select")setTool("select");else select([]);
       return;
     }
     if(dialog||playing)return;
     if(k==="tab"){e.preventDefault();display({...panels,left:!panels.left&&!panels.right,right:!panels.left&&!panels.right});return;}
     if(ctrl){
       const op:Record<string,string>={d:"duplicate",z:e.shiftKey?"redo":"undo",y:"redo",g:e.shiftKey?"ungroup":"group",c:"copy"};
       if(op[k]){e.preventDefault();command(op[k]);}
       if(k==="s"){e.preventDefault();if(!pending)setNotice("Änderungen werden automatisch gespeichert.");}
       if(k==="a"){e.preventDefault();select(frames.get(parent)?.node.children?.filter(gui).map(n=>n.id)??[]);}
       return;
     }
     if(edit&&["backspace","delete"].includes(k)){
       e.preventDefault();
       if(tool==="gradient"){
         const paint=selected&&existingPaint(doc,selected);
         if(!selected||!paint||ids.length!==1||frames.get(selected.id)?.blocked)return;
         if(paint.stops.length<=2){setNotice("Ein Verlauf braucht mindestens zwei Farbstopps.");return;}
         const index=Math.min(stopIndex,paint.stops.length-1);
         commit([paintOp(selected,{...paint,stops:paint.stops.filter((_,i)=>i!==index)})]);
         pickStop(Math.max(0,index-1));return;
       }
       command("delete");return;
     }
     if(edit&&ids.length&&k.startsWith("arrow")){
       e.preventDefault();const d=e.shiftKey?10:1;
       const dx=k==="arrowleft"?-d:k==="arrowright"?d:0,dy=k==="arrowup"?-d:k==="arrowdown"?d:0;
       const batch=ids.flatMap(id=>{const f=frames.get(id);return f?.parent&&!auto(f.parent)&&!f.blocked&&!ids.includes(f.parent.id)?[moveOp(f.node,dx,dy,boxes.get(id),boxes.get(f.parent.id))]:[];});
       if(batch.length)commit(batch);
     }
     const activeTool=({v:"select",h:"pan",f:"frame",r:"rectangle",o:"ellipse",l:"line",b:"button",t:"text",g:"gradient",p:e.shiftKey?"pencil":"pen"} as Record<string,Tool>)[k];
     if(activeTool&&(edit||k==="h"||k==="v"))setTool(activeTool);
   };
   const paste=(e:ClipboardEvent)=>{
     if((e.target as Element)?.closest?.("input,textarea,select,[contenteditable]")||dialog||playing||exporting)return;
     if(e.clipboardData?.files[0]){e.preventDefault();void image(e.clipboardData.files[0]);}
     else if(copied.current.ids.length){e.preventDefault();command("paste");}
   };
   document.addEventListener("keydown",key);window.addEventListener("paste",paste);
   return ()=>{document.removeEventListener("keydown",key);window.removeEventListener("paste",paste);};
 });
 function create(copy=false){rename(copy?title+" Copy":"");setDialog(copy?"copy":"new");}
 async function renderPng(){
   if(!ws)return;
   try{
     setBusy("PNG wird gerendert …");
     const r=await canvasApi("png",{id:ws.id,pageId:ws.pageId,revision:ws.revision,width:w,height:h,theme,touch:devicePreset?.touch});
     if(r.dataUrl){const a=document.createElement("a");a.href=r.dataUrl;a.download=safeName(title)+".png";a.click();}
   }catch(e){setError((e as Error).message);}finally{setBusy("");}
 }
 const instructions=JSON.stringify({path:ws?.path,pageId:ws?.pageId,revision:ws?.revision,ids},null,2);
 const chooseLayer=(k:string)=>{select([k]);fit(k);};
 const left=panels.left&&!playing,right=panels.right&&!playing;
 const complaint=api.conflict?"Neuere Fassung auf dem Computer. Deine letzten Änderungen wurden nicht übernommen.":error;
 const disabled=!!(pending||busy);
 useFollowDestination(destination,ws,disabled||!!ops.length||api.conflict||!!api.failed.length||!!dialog||
    exporting||playing||!!session.brushes.length||!!json.trim(),api.open,arrived);
 const docsHere=docs.filter(d=>d.own&&/^(documents|schema\/examples)\//.test(d.label));
 const showLoading=(!ws||busy)&&!complaint;
 return <div className="cv-app">
  <input hidden type="file" accept="image/png,image/jpeg,image/webp" ref={imageFile} onChange={e=>{if(e.target.files?.[0])void image(e.target.files[0]);e.target.value="";}}/>
  <div className="cv-main">
    {!playing&&<nav className="cv-rail">
      <button className="cv-brand" title="Open diagnostics" aria-label="SwissUI – Open diagnostics" disabled={disabled} onClick={exit}><BrandMark size={34}/></button>
      {tabs.map(([label,Icon])=><button key={label} title={label} aria-label={label} aria-pressed={left&&panel===label} onClick={()=>{if(!left||panel===label)toggle("left");setPanel(label);}}><Icon/><span>{label}</span></button>)}
      <div className="cv-spacer"/>
      <button onClick={()=>{location.hash="bildstudio";}} disabled={disabled} title="Go to Image Studio"><ImagePlus/><span>Image Studio</span></button>
      <button disabled={disabled} onClick={exit} title="Technical diagnostics"><ArrowLeft/><span>Diagnostics</span></button>
    </nav>}
    {left&&<aside className="cv-left">
      <div className="cv-file-head">
        <div className="cv-row"><strong>SwissUI</strong><small>Design</small><span className="cv-spacer"/><button title="Close sidebar" onClick={()=>toggle("left")}><PanelLeft/></button></div>
        <label className="cv-file-select" title={ws?.path}><span>{title}</span><ChevronDown/>
          <select aria-label="Switch document" value={ws?.id??""} disabled={disabled} onChange={e=>void api.open(e.target.value)}>
            {ws&&!docsHere.find(d=>d.id===ws.id)&&<option value={ws.id}>{title}</option>}
            {docsHere.map(d=><option key={d.id} value={d.id}>{d.name} · {byPath(d.id)}</option>)}
          </select>
        </label>
          <div className="cv-row cv-state"><i className={pending||api.conflict?"saving":""}/>{session.brushes.length?"Live draft":mode}
          <span className="cv-spacer"/><button title="Duplicate document" onClick={()=>create(true)} disabled={!ws||disabled}><Copy/></button>
          <button title="New document" onClick={()=>create()} disabled={disabled}><Plus/></button>
        </div>
      </div>
      {panel==="File"?<>
        {ws&&<Pages key={ws.id+ws.pageId} ws={ws} open={id=>{if(!disabled)void api.open(ws.id,"open",undefined,id);}} edit={edit&&!disabled} commit={commit}/>}
        <div className="cv-screens"><div className="cv-row"><strong>Screens</strong><span className="cv-spacer"/>
          <button title="Add screen" disabled={!edit} onClick={()=>{const id=uid("screen");commit([{op:"create",type:"screen",id,name:"Screen "+(roots.length+1)}],[id]);}}><Plus/></button>
        </div>
        {(liveDoc?rootsOf(liveDoc):roots).map(r=><button key={r.id} disabled={!frames.has(r.id)} aria-pressed={r.id===parent} onClick={()=>{select([r.id]);fit();}}><Monitor/>{r.name||r.id}</button>)}</div>
        <Layers doc={liveDoc??raw} frames={layerFrames} live={drawing} saved={liveDoc?frames:undefined}
          edit={edit&&!liveDoc} boxes={session.frame?.boxes??boxes} {...{ids,select,hover,setHover,command,commit}} focus={fit}/>
      </>:<div className="cv-side-content">
        {panel==="Components"?<Symbols key={ids[0]||""} doc={raw} id={ids[0]||""} parent={parent} edit={edit&&!disabled} commit={commit} focus={chooseLayer}/>:
         panel==="Team"&&ws?<Team key={ws.id+ws.pageId} room={room} ws={ws} doc={raw} id={ids[0]||""} edit={edit&&!disabled} commit={commit} live={live.map(l=>l.thread)} focus={chooseLayer} restore={k=>void api.restore(false,k)}/>:
         panel==="Variables"?<Variables doc={raw} resolved={source} selected={selected} commit={commit}/>:
         panel==="Assets"?<>
          <div className="cv-row"><strong>Images</strong><span className="cv-spacer"/><button title="Import image" disabled={!edit} onClick={()=>void image()}><ImagePlus/></button></div>
          <div className="cv-row"><FigImport ws={ws!} parent={selected&&surface(selected)?selected.id:parent} commit={commit} disabled={!edit||disabled}/><span>Import Figma</span></div>
          <p className="cv-hint">Drag a PNG, JPEG or WebP file onto the canvas. Click an image to insert it.</p>
          <div className="cv-assets">{assets.map(a=>a.source?.file&&<button title={a.id} key={a.id} disabled={!edit} onClick={()=>insertAsset(a)}><img src={"/rui/asset?file="+encodeURIComponent(a.source.file)}/><span>{a.id}</span></button>)}</div>
          <button className="cv-action" onClick={()=>{location.hash="bildstudio";}} disabled={disabled}>Analyze screenshot in Image Studio</button>
        </>:<>
          <strong>Design with MCP</strong>
          <button className="cv-action" aria-pressed={session.enabled} onClick={session.toggle}><MousePointer2/>Live cursors {session.enabled?"on":"off"}</button>
          <p className="cv-hint">{session.enabled?"AI designs open automatically. Active inputs and dialogs take priority.":"Auto-open and live cursors are off."} {session.reduced?"Bewegung in den Systemeinstellungen reduziert.":""}</p>
          {ws&&<AgentTasks key={ws.id+ws.pageId} ws={ws} ids={ids} copy={copyText}/>}
          {!!ws?.activity?.length&&<details><summary>Recent AI changes</summary>{ws.activity.filter(e=>e.pageId===ws.pageId).slice(-8).reverse().map((e,i)=><p className="cv-hint" key={i}><span style={{color:threadColor(e.thread,e.cursorColor)}}>●</span> {e.thread} · {e.ids.length} Ebenen · {new Date(e.time).toLocaleTimeString("de-CH")}</p>)}</details>}
          <p className="cv-hint">Der Server swissui-studio und der Editor nutzen dieselbe Datei. Teile der KI die Auswahl mit und beschreibe die Änderung.</p>
          <pre>{instructions}</pre>
          <button className="cv-action" onClick={()=>copyText("Bearbeite mit swissui-studio und rui_canvas die folgende Auswahl. Prüfe zuerst rui_inspect und verwende die aktuelle Revision.\n"+instructions)}>Copy selection for AI</button>
          {live.map(l=><button className="cv-live" key={l.key} title={l.note??""} disabled={!l.doc||disabled} onClick={()=>l.doc&&api.open(l.doc)}><Sparkles/>{l.thread}</button>)}
          <details><summary>Run canvas commands</summary><p className="cv-hint">JSON list of rui_canvas operations. Changes are saved after validation.</p>
            <textarea className="cv-code" aria-label="Canvas commands" placeholder='[{"op":"move","id":"...","dx":8}]' value={json} onChange={e=>code(e.target.value)}/>
            <button className="cv-action" disabled={disabled||!edit||!json} onClick={()=>{try{const list=JSON.parse(json);if(!Array.isArray(list))throw new Error("Eine Liste angeben.");commit(list);}catch(e){setError((e as Error).message);}}}>Apply</button>
          </details>
        </>}
      </div>}
    </aside>}
    <div className="cv-work">
     <div className="cv-head">
       {playing?<><button className="cv-action" onClick={resetPlay}><Square/>Exit prototype</button><button title="Restart" onClick={()=>{setValues({});setTheme(undefined);}}><RotateCcw/></button></>:
       <>
        <button title="Undo · Ctrl Z" disabled={!api.canUndo||disabled} onClick={()=>command("undo")}><Undo2/></button>
        <button title="Redo · Ctrl Shift Z" disabled={!api.canRedo||disabled} onClick={()=>command("redo")}><Redo2/></button>
        <span className="cv-divider"/>
       </>}
       <label className="cv-dev"><Monitor/><select aria-label="Device view" value={device} onChange={e=>setDevice(e.target.value)}>
        <option value="design">Design · {design.w} × {design.h}</option>
        {DEVICES.map(d=><option key={d.id} value={d.id}>{d.label} · {d.w} × {d.h}</option>)}
       </select></label>
       <span className="cv-spacer"/>
       {!!room.peers.length&&!playing&&<button title="Local sessions" onClick={()=>{if(!left)toggle("left");setPanel("Team");}}><span className="cv-room-dot">{room.peers.length+1}</span></button>}
       {!playing&&<>
        <button className="cv-wide" title="Fit all layers · Shift 1" onClick={()=>fit("all")}><Maximize2/></button>
        <button title="Live agent cursors" aria-description="Neue KI-Entwürfe automatisch öffnen" className="cv-follow" aria-pressed={session.enabled} onClick={session.toggle}><MousePointer2/><span>{session.brushes.length||"Live"}</span></button>
        <button className="cv-wide" title="Dot grid" aria-pressed={panels.grid} onClick={()=>toggle("grid")}><Grid2X2/></button>
        <button className="cv-wide" title="Snapping · Hold Alt to disable" aria-pressed={panels.snap} onClick={()=>toggle("snap")}><Magnet/></button>
        <button className="cv-wide" title="Light or dark canvas" onClick={()=>toggle("dark")}><SunMoon/></button>
        <button title="Run prototype" onClick={startPlay} disabled={!ws||disabled}><Play/></button>
        <button className="cv-roblox" disabled={!ws||disabled||api.conflict} title="Roblox preview and Studio" onClick={()=>setExporting(true)}><RobloxIcon/><span>Roblox</span></button>
        <button className="cv-primary" disabled={!ws||disabled||api.conflict} onClick={()=>setDialog("export")} title="Export"><Download/><span>Export</span></button>
        <button title="Properties" onClick={()=>toggle("right")}><PanelRight/></button>
       </>}
     </div>
     {ws&&<Stage key={ws.id+ws.pageId} {...{doc,frames,ids,select,hover,setHover,tool,setTool,commit,view,setView,focus,boxes,setBoxes,edit,playing,activate,image,stopIndex,pickStop}}
        theme={presenter?.preview?.theme??theme} following={following}
        motion={motion} session={session} peers={presenter?[presenter]:peers.filter(peer=>!peer.preview)}
        track={(q,aim)=>{room.pointer.current=q?{...q,aim}:undefined;}}
       preview={api.preview} root={parent} touch={devicePreset?.touch??false} devicePreview={!!devicePreset} width={w} height={h} grid={panels.grid} dark={panels.dark} snap={panels.snap} warn={setError}/>}
     {showLoading&&<div className="cv-loading">{busy||"Dokument wird geöffnet …"}</div>}
     {ws&&!ws.editable&&!playing&&<button className="cv-readonly" onClick={()=>create(true)}>Example · Edit a copy</button>}
     {(complaint||notice)&&<div role="status" className={"cv-toast"+(complaint?" error":"")}>
       <span>{complaint||notice}</span>{complaint&&<>
       {api.failed.length>0&&<button onClick={()=>download("Nicht-gespeichert.json",JSON.stringify(api.failed,null,2))}>Save commands</button>}
       <button onClick={()=>api.open(ws?.id||initial)}>Reload</button></>}
       {!api.conflict&&<button onClick={api.clear}><X/></button>}
     </div>}
    </div>
    {right&&<aside className="cv-right">
      {drawing.length>0&&<div className="cv-drawing-list" role="status" aria-label="Current operations">
        {drawing.map(item=>{
          const rect=session.frame?.boxes.get(item.id);
          return <div key={item.key} data-live-id={item.id}>
            <div><i style={{background:item.color}}/><strong>{item.name}</strong><small>{item.step} / {item.count}</small></div>
            <b>{item.label}</b>
            <small>{item.kind}{rect&&<> · <output ref={el=>{
              if(el)session.readouts.current.set(item.key,el);else session.readouts.current.delete(item.key);
            }}>{Math.round(rect.w)+" × "+Math.round(rect.h)}</output></>}</small>
            <div role="progressbar" aria-label={item.name} aria-valuemin={0} aria-valuemax={item.count} aria-valuenow={item.step}>
              <span style={{width:item.step/item.count*100+"%",background:item.color}}/>
            </div>
          </div>;
        })}
      </div>}
      <Inspector {...{ws,doc,raw,ids,frames,boxes,edit,commit,tool,setTool,command,tab,setTab,theme,setTheme,toggle,stopIndex,pickStop}}
        w={design.w} h={design.h} play={startPlay} preview={api.preview} dark={panels.dark} snap={panels.snap} grid={panels.grid}/></aside>}
  </div>
  {!!dialog&&<div className="cv-backdrop" onPointerDown={e=>{if(e.target===e.currentTarget)setDialog("");}}>
    <div className="cv-dialog" role="dialog" aria-modal>
      <div className="cv-row"><strong>{dialog==="export"?"Export":dialog==="new"?"New document":"Create copy"}</strong><span className="cv-spacer"/><button onClick={()=>setDialog("")}><X/></button></div>
      {dialog==="export"?<>
       {approx>0&&<p className="cv-hint">{approx} gradient layers may look different in Roblox. PNG output matches the SwissUI preview.</p>}
       {stacks>0&&<p className="cv-hint">Extra fills, effects or masks on {stacks} layers only appear in the preview and PNG output.</p>}
       {ws&&ws.pages.length>1&&<button className="cv-option" onClick={async()=>{try{const r=await canvasApi("project",{id:ws.id});download(safeName(title)+"-Project.json",JSON.stringify(r.document,null,2));setDialog("");}catch(e){setError((e as Error).message);}}}><FileJson/>All pages as a project (.json)</button>}
       <button className="cv-option" onClick={()=>{setDialog("");void renderPng();}}><FileImage/>PNG · {w} × {h}</button>
       <button className="cv-option" onClick={()=>{download(safeName(title)+".json",JSON.stringify(raw,null,2));setDialog("");}}><FileJson/>Editable document (.json)</button>
       <button className="cv-option" onClick={()=>{setDialog("");setExporting(true);}}><CodeXml/>Roblox Studio and React Luau</button>
      </>:<form onSubmit={e=>{e.preventDefault();setDialog("");void api.open(ws?.id,dialog,docName.trim());}}>
        <p className="cv-hint">{dialog==="new"?"Blank canvas in documents/":"Components become individual layers in the copy."}</p>
        <input aria-label="Document name" autoFocus value={docName} placeholder="Document name" required onChange={e=>rename(e.target.value)}/>
        <button type="submit" className="cv-primary" disabled={!docName.trim()||disabled}><FilePlus2/>Create</button>
      </form>}
    </div>
  </div>}
  {exporting&&ws&&<RobloxPanel key={ws.id+ws.pageId+ws.revision} ws={ws} initialDevice={device} theme={theme} onClose={()=>setExporting(false)}/>}
 </div>;
}
