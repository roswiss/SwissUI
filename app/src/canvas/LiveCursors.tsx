import {useLayoutEffect,useMemo,useRef,useState} from "react";
import {baseId,type RuiDoc} from "../lib/rui";
import {bounds,clamp,tree,type Box,type Point} from "./model";
import {drawingView,followCamera,uncover} from "./liveScene";
import type {Camera} from "./Stage";
import {stageDraft,threadColor,type Brush,type Stroke,type BuildSession,type DrawFrame} from "./liveBuild";
import "./liveCursors.css";

type Props={
 doc:RuiDoc; session:BuildSession; width:number;height:number;theme?:string;touch:boolean;
 view:Camera; setView:(view:Camera)=>void; boxes:Map<string,Box>;
};
const smooth=(t:number)=>{t=clamp(t,0,1);return t*t*(3-2*t);};
const mix=(x:number,y:number,t:number)=>x+(y-x)*t;
const pt=(a:Point,b:Point,t:number)=>({x:mix(a.x,b.x,t),y:mix(a.y,b.y,t)});
const far=(r:Box)=>({x:r.x+r.w,y:r.y+r.h});
const middle=(r:Box)=>({x:r.x+r.w/2,y:r.y+r.h/2});
const fresh=(s:Stroke)=>["create","duplicate","group"].includes(s.op)||s.op==="symbol"&&s.action==="insert";
const label=(s:Stroke)=>{
 if(s.op==="symbol")return s.action==="insert"?"Instanz platzieren":s.action==="define"?"Komponente erstellen":"Instanz bearbeiten";
 if(s.op==="order")return "Ebene anordnen";
 if(s.type==="ellipse")return "Ellipse aufziehen";
 if(s.type==="line")return "Linie zeichnen";
 if(s.type==="rectangle")return "Rechteck aufziehen";
 if(fresh(s))return s.node?.className==="TextLabel"?"Text schreiben":s.node?.className.endsWith("Button")?"Button aufziehen":s.node?.className==="ImageLabel"?"Bild platzieren":"Frame aufziehen";
 return ({move:"Verschieben",resize:"Grösse ändern",paintStack:"Füllung & Effekte",richText:"Text formatieren",vector:"Pfad zeichnen",remove:"Remove",layout:"Layout setzen",transition:"Übergang setzen"} as Record<string,string>)[s.op]??"Edit";
};
function Pointer({brush}:{brush:Brush}){
 const color=threadColor(brush.thread,brush.color);
 return <div className="cv-agent" style={{color}} data-thread={brush.thread}>
   <div className="cv-trace"><i/><i/><i/><i/><small/></div>
   <div className="cv-cursor">
     <svg viewBox="0 0 24 28" width="24" height="28" aria-hidden><path fill="currentColor" stroke="white" strokeWidth="1.7" strokeLinejoin="round" d="M1 1 21 15 12 16.4 7.5 25Z"/></svg>
     <span><b style={{backgroundColor:color}}/>{brush.thread}<em/></span>
   </div>
 </div>;
}

export default function LiveCursors(p:Props){
 const brushes=p.session.brushes;
 // A single projection cannot simultaneously show two mutually exclusive routes.
 // Keep a shared stage for co-editing and give independent menus their own camera.
 const split=useMemo(()=>{
   if(brushes.length<2)return false;
   const all=tree(stageDraft(p.doc,brushes,brushes.map(b=>b.steps.length)));
   const routes=new Set<string>();
   for(const brush of brushes)for(const step of brush.steps){
     const path=[];
     for(let layer=all.get(step.id);layer;layer=layer.parent&&all.get(layer.parent.id)){
       const n=layer.node,v=n.properties?.Visible;
       if(n.className==="ScreenGui"||v===false||v&&typeof v==="object")path.push(n.id);
     }
     if(path.length)routes.add(path.join("/"));
     if(routes.size>1)return true;
   }
   return false;
 },[brushes,p.doc]);
 const frames=useMemo(()=>new Map<string,DrawFrame>(),[brushes]);
 if(!split)return <Surface {...p}/>;
 function publish(key:string,frame:DrawFrame){
   frames.set(key,frame);
   const indices=brushes.map(b=>frames.get(b.key)?.indices[0]??0);
   const draft=stageDraft(p.doc,brushes,indices);
   const boxes=new Map([...frames.values()].flatMap(f=>[...f.boxes]));
   p.session.publish({brushes,indices,draft,boxes});
 }
 return <div className="cv-live-panes" style={{gridTemplateColumns:"repeat("+Math.ceil(Math.sqrt(brushes.length))+",minmax(0,1fr))"}}>
   {brushes.map(brush=><Pane key={brush.key} {...p} brush={brush} publish={publish}/>)}
 </div>;
}

function Pane(p:Props&{brush:Brush;publish:(key:string,frame:DrawFrame)=>void}){
 const ref=useRef<HTMLDivElement>(null);
 const [view,setView]=useState<Camera>({x:0,y:0,z:1});
 const brushes=useMemo(()=>[p.brush],[p.brush]);
 const [frame,setFrame]=useState<DrawFrame>();
 useLayoutEffect(()=>{
   const el=ref.current!;
   function fit(){
     const z=clamp(Math.min((el.clientWidth-24)/p.width,(el.clientHeight-60)/p.height),.015,4);
     setView({x:(el.clientWidth-p.width*z)/2,y:(el.clientHeight+32-p.height*z)/2,z});
   }
   const observer=new ResizeObserver(fit);observer.observe(el);fit();
   return ()=>observer.disconnect();
 },[p.width,p.height]);
 const session={...p.session,brushes,frame,publish:(next:DrawFrame)=>{setFrame(next);p.publish(p.brush.key,next);}};
 return <div ref={ref} className="cv-live-pane"><Surface {...p} session={session} view={view} setView={setView}/></div>;
}

function Surface(p:Omit<Props,"session">&{session:Omit<BuildSession,"publish">&{publish:(frame:DrawFrame)=>void}}){
 const {doc,width,height,session:{brushes},theme,touch}=p;
 const layer=useRef<HTMLDivElement>(null);
 const overlay=useRef<HTMLDivElement>(null);
 const current=useRef(p);
 current.current=p;
 const positions=p.session.positions;
 const origins=useRef(new Map<string,Point>());
 const memory=useRef(new Map<string,Box>());
 useLayoutEffect(()=>{
   const live=layer.current!,hud=overlay.current!;
   const pointers=hud.querySelectorAll<HTMLElement>(".cv-agent");
   let boxes=new Map<string,Box>();
   let elements=new Map<string,HTMLElement>();
   let borders=new Map<string,HTMLElement[]>();
   // Reserve every sibling's layout slot up front. The layer list and the
   // drawing surface still reveal only the steps reached by each actor.
   const additions=brushes.every(b=>b.steps.every(fresh));
   const plan=additions?stageDraft(doc,brushes,brushes.map(b=>b.steps.length)):undefined;
   let rendered="",layout=new Map<string,Box>();
   let parts:{id:string;el:HTMLElement;display:string}[]=[];
   const originals=new Map<HTMLElement,string>();
   let route:string[]=[];
   let last="",request=0;
   const shown=new Map<string,number>();
   const frame=()=>{
     const now=performance.now(),{view:{x,y,z},session,boxes:base}=current.current;
     const fractions=brushes.map(b=>{
       const elapsed=Math.max(0,(now-b.start)/b.pace);
       const previous=shown.get(b.key);
       // Give each operation a visible frame even when a complex render missed a tick.
       const fraction=previous===undefined?elapsed:Math.min(elapsed,
         Math.floor(previous)+(previous%1<.55 ? .65 : 1.65));
       shown.set(b.key,fraction);
       return fraction;
     });
     const indices=fractions.map((f,i)=>Math.min(Math.floor(f),brushes[i].steps.length));
     const key=indices.join("/");
     if(key!==last){
       const draft=stageDraft(doc,brushes,indices);
       const targetsNow=brushes.flatMap((b,i)=>b.steps[indices[i]]?[b.steps[indices[i]].id]:[]);
       if(targetsNow.length)route=targetsNow;
       const scene=plan??draft;
       const menu=drawingView(scene,route);
       const visible=tree(draft);
       for(const [el,style] of originals)el.style.cssText=style;
       originals.clear();
       if(!plan||rendered!==menu.selected){
         const result=window.RobloxUIRenderer!.render(menu.project(scene),live,{width,height,theme,play:false,touch,manualInput:true,
           editSources:true,hoverIds:[],useFontMetrics:true,assetBase:"/rui/asset?file=",preferredInput:touch?"Touch":"KeyboardAndMouse"});
         rendered=menu.selected;
         layout=new Map(result.layout.map(r=>[baseId(r.id),{x:r.x,y:r.y,w:r.w,h:r.h,sources:r.sources}]));
         elements=new Map([...live.querySelectorAll<HTMLElement>("[data-rui-id]")].map(n=>[baseId(n.dataset.ruiId!),n]));
         borders=new Map();
         for(const ring of live.querySelectorAll<HTMLElement>("[data-stroke-owner]")){
           const id=baseId(ring.dataset.strokeOwner!);
           borders.set(id,[...borders.get(id)??[],ring]);
         }
         parts=[...live.querySelectorAll<HTMLElement>("[data-rui-id],[data-paint-group],[data-canvas-clip]")].map(el=>({
           id:baseId(el.dataset.strokeOwner??el.dataset.ruiId??el.dataset.paintGroup??el.dataset.canvasClip!),
           el,display:el.style.display
         }));
       }
       if(plan)for(const part of parts){
         const display=visible.has(part.id)?part.display:"none";
         if(part.el.style.display!==display)part.el.style.display=display;
       }
       boxes=new Map([...layout].filter(([id])=>visible.has(id)&&elements.has(id)));
       uncover(live,visible,route,boxes);
       for(const id of targetsNow){
         const target=elements.get(id);
         if(target)originals.set(target,target.style.cssText);
         for(const ring of borders.get(id)??[])originals.set(ring,ring.style.cssText);
       }
       session.publish({brushes,indices,draft,boxes,menu:menu.title});
       // Only reframe on a new operation. Panning by hand remains possible between steps.
       const targets=brushes.flatMap((b,i)=>{
         const s=b.steps[indices[i]];
         if(!s)return [];
         const box=boxes.get(s.id);
         return box?[box]:[];
       });
       const vw=hud.clientWidth,vh=hud.clientHeight;
       if(targets.length&&vw>150&&vh>180){
         const region=bounds(targets);
         const next=followCamera({x,y,z},region,vw,vh);
         if(next)current.current.setView(next);
       }
       last=key;
     }
     const client=(a:Point)=>({x:x+a.x*z,y:y+a.y*z});
     const vw=hud.clientWidth,vh=hud.clientHeight;
     let ticking=false;
     brushes.forEach((brush,i)=>{
       const el=pointers[i],index=indices[i],step=brush.steps[index];
       if(!step){
         session.finish(brush.key);
         el.style.display="none";return;
       }
       ticking=true;
       const name=brush.thread;
       const uid=brush.key+"-"+index;
       const node=elements.get(step.id);
       const box=boxes.get(step.id)??
         (step.node?.className==="ScreenGui"?{x:0,y:0,w:width,h:height}:undefined);
       if(!box){el.style.display="none";delete el.dataset.layerId;delete el.dataset.phase;return;}
       el.style.display="";
       const t=session.reduced ? .89 : fractions[i]-index;
       const start=origins.current;
       if(!start.has(uid)){
         start.set(uid,positions.current.get(name)??{x:width*(.28+.19*(i%3)),y:height*.48});
         memory.current.set(uid,base.get(step.id)??box);
       }
       const b=memory.current.get(uid)!;
       const drawing=fresh(step)&&!session.reduced;
       const typing=drawing&&step.node?.className==="TextLabel";
       const move=step.op==="move"||step.op==="reparent";
       const resize=step.op==="resize";
       const from=typing?{x:box.x,y:box.y+box.h/2}:drawing?box:resize?far(b):move?middle(b):middle(box);
       const to=typing?{x:box.x+box.w*.92,y:from.y}:drawing||resize?far(box):middle(box);
       const drag=session.reduced?1:smooth((t-.27)/.61);
       let cursor=t<.27?pt(start.get(uid)!,from,smooth(t/.27)):pt(from,to,drag);
       if(t<.27)cursor.y-=Math.sin(t/.27*Math.PI)*16/z;
       const r:Box={...box};
       if(drawing&&!typing){r.w*=drag;r.h*=drag;}
       if(move){r.x=mix(b.x,box.x,drag);r.y=mix(b.y,box.y,drag);}
       if(resize){r.w=mix(b.w,box.w,drag);r.h=mix(b.h,box.h,drag);}
       if(node){
         if(drawing){
           if(typing){
             const reveal=Math.ceil(drag*24)/24;
             node.style.clipPath="inset(0 "+(100-100*reveal)+"% 0 0)";
             if(reveal===1)node.style.removeProperty("clip-path");
           }else{
             node.style.transformOrigin=drag<1?"top left":"";
             node.style.scale=drag<1?String(drag):"";
           }
           node.style.visibility=t<.27?"hidden":"";
         }else if(move)node.style.translate=(r.x-box.x)+"px "+(r.y-box.y)+"px";
         else if(resize){node.style.width=r.w+"px";node.style.height=r.h+"px";}
         else if(step.op==="remove")node.style.opacity=String(1-drag);
       }
       positions.current.set(name,cursor);
       for(const ring of borders.get(step.id)??[]){
         if(drawing){
           ring.style.visibility=t<.27?"hidden":"";
           ring.style.transformOrigin=drag<1?"top left":"";
           ring.style.scale=drag<1?String(drag):"";
         }else if(move)ring.style.translate=(r.x-box.x)+"px "+(r.y-box.y)+"px";
         else if(step.op==="remove")ring.style.opacity=String(1-drag);
       }
       const arrow=el.querySelector<HTMLElement>(".cv-cursor")!;
       const trace=el.querySelector<HTMLElement>(".cv-trace")!;
       const pos=client(cursor),corner=client(r);
       const px=clamp(pos.x,3,vw-16),py=clamp(pos.y,4,vh-19);
       arrow.style.transform="translate3d("+px+"px,"+py+"px,0)";
       arrow.classList.toggle("west",px>vw-172);
       arrow.classList.toggle("north",py>vh-100);
       arrow.classList.toggle("pressing",t>.26&&t<.88);
       const action=arrow.querySelector("em")!;
       if(action.textContent!==label(step))action.textContent=label(step);
       trace.style.opacity=t<.26?"0":String(1-smooth((t-.9)/.1));
       Object.assign(trace.style,{left:corner.x+"px",top:corner.y+"px",width:r.w*z+"px",height:r.h*z+"px"});
       const size=trace.querySelector("small")!;
       size.textContent=Math.round(r.w)+" × "+Math.round(r.h);
       const inspector=session.readouts.current.get(brush.key);
       if(inspector&&inspector.textContent!==size.textContent)inspector.textContent=size.textContent;
       size.style.display=r.w*z<80?"none":"";
       el.dataset.layerId=step.id;el.dataset.phase=t<.27?"approach":t<.88?"drag":"release";
       el.dataset.operation=step.op;
     });
     if(ticking)request=requestAnimationFrame(run);
   };
   const run=()=>{
     try{frame();}catch(error){
       console.warn("Live-Zeiger",error);
       live.style.visibility="hidden";
       live.parentElement?.classList.remove("cv-drawing");
       for(const b of brushes)current.current.session.finish(b.key);
     }
   };
   live.parentElement?.classList.add("cv-drawing");
   run();
   return ()=>{cancelAnimationFrame(request);live.parentElement?.classList.remove("cv-drawing");};
 },[doc,width,height,theme,touch,brushes]);
 return <>
   <div aria-hidden ref={layer} className="cv-host cv-draft" style={{width,height,transform:"translate("+p.view.x+"px,"+p.view.y+"px) scale("+p.view.z+")"}}/>
   <div aria-hidden className="cv-agents" ref={overlay}>{brushes.map(b=><Pointer key={b.key} brush={b}/>)}</div>
   <div className="cv-live-count" role="status" data-live-view={p.session.frame?.menu}><i/>Live · {brushes.map(b=>b.thread).join("  /  ")}{p.session.frame?.menu&&" · "+p.session.frame.menu}</div>
 </>;
}
