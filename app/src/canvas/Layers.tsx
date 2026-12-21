import {useEffect,useLayoutEffect,useRef,useState,type DragEvent,type CSSProperties} from "react";
import type {LiveRow} from "./liveBuild";
import {ChevronDown,ChevronRight,Search,Eye,EyeOff,Lock,LockOpen,Frame as FrameIcon,Square,Circle,Type,Image,MousePointerClick,Monitor,Component, FolderOpen, ArrowUp, ArrowDown} from "lucide-react";
import {rootsOf,type RuiDoc,type RuiNode} from "../lib/rui";
import {gui,paintOrder,layerPlacement,meta,prop,isShown,surface,modifier,type Op,type Frame,type Box} from "./model";
type Props={
 doc:RuiDoc;frames:Map<string,Frame>;ids:string[];boxes:Map<string,Box>;edit:boolean;
 select:(ids:string[])=>void;hover:string;setHover:(id:string)=>void;focus:(key:string)=>void;
 command:(cmd:string)=>void;commit:(batch:Op[])=>void;
 live?:LiveRow[];saved?:Map<string,Frame>;
};
export default function Layers({doc,frames,ids,boxes,edit,select,hover,setHover,focus,command,commit,live=[],saved}:Props){
 const [query,setQuery]=useState(""),[closed,collapse]=useState<string[]>([]);
 const branch=useRef<HTMLDivElement>(null);
 const [rename,renaming]=useState(""),[drag,dragging]=useState(""),[target,over]=useState("");
 const components=meta(doc) as {instances?:Record<string,unknown>;masters?:Record<string,unknown>};
 const unfolded=new Set<string>();
 const liveKey=live.map(a=>a.key+"-"+a.step).join("/");
 for(const item of live){
   let current=frames.get(item.id);
   while(current?.parent&&!unfolded.has(current.parent.id)){
     unfolded.add(current.parent.id);
     current=frames.get(current.parent.id);
   }
 }
 useLayoutEffect(()=>{
   const list=branch.current;
   const hot=list?.querySelector<HTMLElement>("[data-drawing]");
   if(!list||!hot||query||rename||drag)return;
   const row=hot.getBoundingClientRect(),view=list.getBoundingClientRect();
   if(row.bottom>view.bottom)list.scrollTop+=row.bottom-view.bottom+5;
   else if(row.top<view.top)list.scrollTop-=view.top-row.top+5;
 },[liveKey]);
 useEffect(()=>{
   const parents:string[]=[];
   for(const id of ids){
     let p=frames.get(id)?.parent;
     while(p){parents.push(p.id);p=frames.get(p.id)?.parent;}
   }
   collapse(c=>c.filter(k=>!parents.includes(k)));
 },[ids]);
 function destination(e:DragEvent,n:RuiNode){
   const b=e.currentTarget.getBoundingClientRect(),fraction=(e.clientY-b.top)/b.height;
   return n.className==="ScreenGui"||surface(n)&&fraction>.24&&fraction<.76?"inside":fraction<.5?"before":"after";
 }
 function drop(e:DragEvent,n:RuiNode){
   e.preventDefault();over("");dragging("");if(!drag||drag===n.id||!edit)return;
   const mode=destination(e,n);
   const t=mode==="inside"?n:frames.get(n.id)?.parent,from=frames.get(drag)?.parent;
   if(!t||!from)return;
   const source=frames.get(drag)?.node;
   if(!source)return;
   const batch=layerPlacement(source,t,mode==="inside"?undefined:n,mode==="before",boxes,t.id!==from.id);
   if(t.id===from.id){commit(batch);return;}
   const src=boxes.get(drag),to=boxes.get(t.id);
   if(src&&to)batch[0].position=[Math.round(src.x-to.x),Math.round(src.y-to.y)];
   commit(batch);
 }
 const search=query.trim().toLocaleLowerCase();
 function visible(n:RuiNode):boolean{return (n.name+" "+n.id+" "+n.className).toLocaleLowerCase().includes(search)||!!n.children?.some(visible);}
 function row(n:RuiNode,depth:number):React.ReactNode{
   const f=frames.get(n.id);
   if(!f||!visible(n))return null;
   const icon=n.className;
   const kids=paintOrder(n.children??[],boxes),shown=isShown(n)&&boxes.get(n.id)?.sources?.Visible?.value!==false,locked=meta(doc).locked?.[n.id];
   const isComponent="component" in n||components.instances?.[n.id]||components.masters?.[n.id];
   const Icon=!f.parent?Monitor:isComponent?Component:icon.includes("Button")?MousePointerClick:icon.startsWith("Image")?Image:icon.startsWith("Text")?Type:
     prop(modifier(n,"UICorner"),"CornerRadius",[0])[0]===.5?Circle:kids.length?FrameIcon:Square;
   const pending=!!saved&&!saved.has(n.id);
   const drawing=live.filter(a=>a.id===n.id);
   const folded=!search&&closed.includes(n.id)&&!unfolded.has(n.id);
   return <div key={n.id}>
     <div className={"cv-layer"+(ids.includes(n.id)?" selected":"")+(hover===n.id?" hovered":"")+(shown?"":" muted")+(target.startsWith(n.id+"/")?" "+target.split("/")[1]:"")}
       style={{paddingLeft:Math.min(depth*13,78)+4,"--agent-color":drawing[0]?.color} as CSSProperties}
       title={n.name+" · "+n.id+(pending?" · Live-Entwurf":"")} data-layer={n.id} data-pending={pending||undefined}
       data-drawing={drawing[0]?.name}
       onMouseEnter={()=>{if(!pending)setHover(n.id);}} onMouseLeave={()=>setHover("")}
       draggable={!!f.parent&&edit&&!pending&&!f.blocked&&!rename} onDragStart={e=>{dragging(n.id);e.dataTransfer.setData("text/plain",n.id);}}
       onDragOver={e=>{if(drag&&drag!==n.id){e.preventDefault();over(n.id+"/"+destination(e,n));}}} onDrop={e=>drop(e,n)}
       onDragEnd={()=>{over("");dragging("");}}
       onClick={e=>{
         if(pending||(e.target as Element).closest("button,input"))return;
         if(e.shiftKey||e.ctrlKey||e.metaKey)select(ids.includes(n.id)?ids.filter(k=>k!==n.id):[...ids,n.id]);else select([n.id]);
       }}>
       <button className="cv-tree-toggle" title={folded?"Aufklappen":"Einklappen"} disabled={!kids.length} onClick={()=>collapse(folded?closed.filter(k=>k!==n.id):[...closed,n.id])}>{kids.length>0&&(folded?<ChevronRight/>:<ChevronDown/>)}</button>
       <Icon className="cv-item-icon" size={14} onDoubleClick={()=>{if(!pending)focus(n.id);}}/>
       {rename===n.id?<input className="cv-rename" autoFocus defaultValue={n.name} onFocus={e=>e.target.select()} onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur();if(e.key==="Escape"){e.currentTarget.value=n.name||"";e.currentTarget.blur();}}} onBlur={e=>{renaming("");if(e.target.value.trim()&&n.name!==e.target.value)commit([{op:"edit",id:n.id,name:e.target.value.trim()}]);}}/>:
       <span onDoubleClick={()=>edit&&!pending&&!f.blocked&&renaming(n.id)}>{n.name||n.id}</span>}
       {drawing.map(a=><small className="cv-drawing-name" key={a.key} title={a.name} style={{"--agent-color":a.color} as CSSProperties}>{a.name}</small>)}
       {edit&&!pending&&<div className="cv-layer-actions">
         <button className={f.blocked?"show":""} title={locked?"Entsperren":"Sperren"} disabled={f.blocked&&!locked} onClick={()=>commit([{op:"edit",id:n.id,locked:!locked}])}>{f.blocked?<Lock/>:<LockOpen/>}</button>
         <button className={shown?"":"show"} title={shown?"Hide":"Show"} disabled={f.blocked||typeof prop(n,f.parent?"Visible":"Enabled",true)!=="boolean"}
           onClick={()=>commit([{op:"edit",id:n.id,...(f.parent?{visible:!shown}:{properties:{Enabled:!shown}})}])}>{shown?<Eye/>:<EyeOff/>}</button>
       </div>}
     </div>
     {!folded&&[...kids].reverse().map(c=>row(c,depth+1))}
   </div>;
 }
 return <div className="cv-layers">
   <div className="cv-row cv-layer-title"><strong>Layers</strong>{saved&&<small className="cv-drawing-total">{Array.from(frames.values()).filter(f=>f.parent&&gui(f.node)).length} · LIVE</small>}<span/>
     <button title="Move forward" disabled={!edit||ids.length!==1} onClick={()=>command("up")}><ArrowUp/></button>
     <button title="Move backward" disabled={!edit||ids.length!==1} onClick={()=>command("down")}><ArrowDown/></button>
     <button title="Expand all" onClick={()=>collapse([])}><FolderOpen/></button>
   </div>
   <label className="cv-search"><Search size={14}/><input type="search" placeholder="Find layer" value={query} onChange={e=>setQuery(e.target.value)}/></label>
   <div className="cv-branch" ref={branch}>{paintOrder(rootsOf(doc),boxes).reverse().map(n=>row(n,0))}</div>
 </div>;
}
