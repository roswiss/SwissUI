import {useEffect,useLayoutEffect,useMemo,useRef,useState,type PointerEvent as Ptr,type CSSProperties} from "react";
import { MousePointer2, Hand, Frame as FrameIcon, Square, Circle, Minus, Type, MousePointerClick, ImagePlus, Blend, Scan, Plus, ZoomOut, Crosshair } from "lucide-react";
import {baseId,type RuiDoc} from "../lib/rui";
import {auto, axisSnap,bounds, clamp, createShape,existingPaint,defaultPaint, moveOp, paintOp, prop, rect, resized, resizeOp, round, spans, surface, type Box, type Frame, type Op, type Point, type Tool} from "./model";
import {interpolate,type Gradient} from "./PaintEditor";
import {PenTool,Pencil,Star,Hexagon,ChevronDown,Ruler} from "lucide-react";
import GuideOverlay,{rulerWidth} from "./GuideOverlay";
import {axisLength,edges,guideSettings,guideTargets,layoutPlanes,localPoint,newLine,stationary,type DraftGuide,type Axis} from "./guideLayout";
import {linkPoints,simplify,vectorOps} from "./paths";
import type {Peer} from "./Workbook";
import {beforeRender,type Motion} from "./motion";
import {peerPoint,type Aim} from "./livePreview";
import {PrototypeScroll} from "./prototypeScroll";
import {PrototypePop} from "./prototypePop";
import {uncover,followCamera} from "./liveScene";
import {menuBoards,projectBoard} from "./menuBoards";
import LiveCursors from "./LiveCursors";
import type {BuildSession} from "./liveBuild";

export type Camera={x:number;y:number;z:number};
type Props={
 session:BuildSession;
 motion:{current?:Motion};
 peers:Peer[];track:(point?:Point,aim?:Aim)=>void;
 following?:{label:string;id:string;prototype:boolean};
 stopIndex:number;pickStop:(i:number)=>void;
 doc:RuiDoc; frames:Map<string,Frame>; width:number; height:number; theme?:string; touch:boolean;devicePreview:boolean;
 ids:string[];select:(ids:string[])=>void;hover:string;setHover:(id:string)=>void;root:string;
 tool:Tool;setTool:(t:Tool)=>void;commit:(ops:Op[],ids?:string[])=>void;preview:(ops:Op[])=>void;
 view:Camera;setView:(c:Camera)=>void;focus:{key:string;count:number};
 boxes:Map<string,Box>;setBoxes:(m:Map<string,Box>)=>void;
 edit:boolean;playing:boolean;activate:(id:string,trigger?:string,percent?:number)=>void; image:(file?:File,point?:Point)=>void;
 grid:boolean;snap:boolean;dark:boolean;warn:(text:string)=>void;
};
const tools=[
 ["select","Auswahl · V",MousePointer2],["pan","Hand · H oder Leertaste",Hand],["frame","Frame · F",FrameIcon],
 ["rectangle","Rechteck · R",Square],["ellipse","Ellipse · O",Circle],["line","Linie · L",Minus],
 ["text","Text · T",Type],["button","Button · B",MousePointerClick],["gradient","Farbverlauf · G",Blend]
] as const;
type Gesture={move:(p:Point,dx:number,dy:number,e:Ptr)=>void;end:(e:Ptr)=>void};
const place=(b:Box):CSSProperties=>({left:b.x,top:b.y,width:b.w,height:b.h});
const step=(n:number,z:number)=>Math.round(n*z*1000)/1000;
function axes(g:Gradient,b:Box){
 const a=g.angle*Math.PI/180,u=Math.cos(a),v=Math.sin(a),linear=g.type==="linear";
 const c={x:b.w*g.center[0],y:b.h*g.center[1]};
 const r=(linear?Math.abs(b.w*u)+Math.abs(b.h*v):b.w)*g.scale[0]/2;
 return {c,ax:linear?{x:c.x-r*u,y:c.y-r*v}:c,bx:{x:c.x+r*u,y:c.y+r*v},
   by:{x:c.x-b.h*g.scale[1]*v/2,y:c.y+b.h*g.scale[1]*u/2}};
}
export function Stage(p:Props){
 const {doc,width:w,height:h,view,view:{x,y,z},setView,tool,setTool,ids,select,frames,boxes,commit,preview}=p;
 const host=useRef<HTMLDivElement>(null),stage=useRef<HTMLDivElement>(null);
 const scroll=useRef(new PrototypeScroll());
 const pop=useRef(new PrototypePop());
 const grab=useRef(false),drag=useRef<Gesture|null>(null),origin=useRef({x:0,y:0});
 const [hand,setHand]=useState(false),[drawing,setDrawing]=useState<Box>(),[guides,setGuides]=useState<{x?:number;y?:number}>({});
 const [editing,textEdit]=useState(""),[fonts,ready]=useState(false);
 const [over,hoverButton]=useState(""),[focused,focusButton]=useState("");
 function button(id:string){
   let f=frames.get(id);
   while(f&&!f.node.className.endsWith("Button"))f=frames.get(f.parent?.id??"");
   return f?.node.id||"";
 }
 function enter(id:string){
   pop.current.over(id);
   if(pop.current.enabled(id))id="";
   if(id===over)return;
   if(over)p.activate(over,"MouseLeave");
   if(id)p.activate(id,"MouseEnter");
   hoverButton(id);
 }
 useEffect(()=>{hoverButton("");focusButton("");},[p.playing]);
 const [path,setPath]=useState<Point[]>([]),[cursor,pointTo]=useState<Point>(),[more,expand]=useState(false);
 const vectors=[["pen","Zeichenstift · P",PenTool],["pencil","Freihand · Umschalt P",Pencil],["star","Stern",Star],["polygon","Vieleck",Hexagon]] as const;
 const [size,setSize]=useState({w:0,h:0});
 const [zoomInput,changeZoom]=useState("");
 const [rendererVersion,setRendererVersion]=useState(0);
 useEffect(()=>{
   const refresh=()=>setRendererVersion(n=>n+1);
   window.addEventListener("swissui-renderer",refresh);
   return ()=>window.removeEventListener("swissui-renderer",refresh);
 },[]);
 const fingers=useRef(new Map<number,Point>()),pinch=useRef<{center:Point;dist:number;cam:Camera} | null>(null);
 const client=(e:{clientX:number;clientY:number})=>{
   const r=stage.current!.getBoundingClientRect();return {x:e.clientX-r.left,y:e.clientY-r.top};
 };
 const world=(a:Point)=>({x:(a.x-x)/z,y:(a.y-y)/z});
 const chosen=ids.map(id=>frames.get(id)).filter((v):v is Frame=>!!v);
 const selected=chosen[0]?.node,box=selected&&boxes.get(selected.id);
 const [draftGuide,setDraftGuide]=useState<DraftGuide>();
 const draggingGuide=useRef(false);
 const owner=ids.length===1&&selected&&surface(selected)&&!("component" in selected)?selected.id:p.root;
 const planes=useMemo(()=>p.playing?[]:layoutPlanes(doc,frames,boxes,owner),[doc,frames,boxes,owner,p.playing]);
 const rulerRoot=guideSettings(doc,p.root).rulers;
 const rulerFrame=owner!==p.root&&guideSettings(doc,owner).rulers;
 const rulersOn=!p.playing&&!!(rulerRoot||rulerFrame);
 const rulerIds=rulerFrame?(rulerRoot?[p.root,owner]:[owner]):[p.root];
 const paint=selected&&existingPaint(doc,selected);
 const frameBox={x:0,y:0,w,h};
 const single=p.playing||!!p.following?.prototype||!!p.session.brushes.length;
 const boards=useMemo(()=>single?[]:menuBoards(doc,w,h),[doc,w,h,single]);
 const [activeBoard,chooseBoard]=useState("");
 const currentBoard=boards.find(b=>b.id===activeBoard)??boards[0];
 const overview=boards.length?bounds(boards):frameBox;
 const selectedBoxes=ids.flatMap(id=>boxes.get(id)??[]);
 const selectedArea=selectedBoxes.length?bounds(selectedBoxes):undefined;
 const hit=(el:EventTarget|null)=>{
   const key=(el as Element)?.closest?.("[data-rui-id]")?.getAttribute("data-rui-id")??"";
   if(frames.has(baseId(key)))return baseId(key);
   return [...frames.keys()].filter(id=>key.startsWith(id+"-")).sort((a,b)=>b.length-a.length)[0]??"";
 };
 function zoom(value:number,q={x:size.w/2,y:size.h/2}){
   const a=world(q),f=clamp(value,.015,32);
   setView({x:q.x-a.x*f,y:q.y-a.y*f,z:f});
 }
 function fit(key=""){
   const el=stage.current;if(!el)return;
   const b=key==="all"?bounds([overview,...boxes.values()]):key==="selected"?selectedArea:
     boards.find(b=>b.id===key)??(key?boxes.get(key):overview);
   const target=b||frameBox;
   const f=clamp(Math.min((el.clientWidth-92)/Math.max(target.w,1),(el.clientHeight-166)/Math.max(target.h,1)),.015,4);
   setView({x:Math.round(el.clientWidth/2-(target.x+target.w/2)*f),
     y:Math.round((el.clientHeight-30)/2-(target.y+target.h/2)*f),z:f});
 }
 useLayoutEffect(()=>{
   const el=stage.current!;
   const ro=new ResizeObserver(()=>setSize({w:el.clientWidth,h:el.clientHeight}));
   ro.observe(el);document.fonts.ready.then(()=>ready(true));
   return ()=>ro.disconnect();
 },[]);
 useLayoutEffect(()=>{fit(p.focus.key);},[w,h,p.focus.count,p.playing,boards.length]);
 const target=p.following?.id;
 const reveal=target&&!p.following?.prototype?target:"";
 useLayoutEffect(()=>{
   const el=host.current!;
   try{
     const renderer=window.RobloxUIRenderer;
     if(!renderer)throw new Error("Vorschau konnte nicht geladen werden.");
     const transition=p.playing?beforeRender(el,p.motion.current,doc):undefined;
     p.motion.current=undefined;
     const next=new Map<string,Box>();
     for(const [id,f] of frames)if(f.node.className==="ScreenGui")next.set(id,currentBoard??frameBox);
     if(boards.length)el.replaceChildren();
     // Render the active frame first so that shared header/backdrop layers
     // have a single unambiguous editing origin without duplicating IDs in storage.
     for(const board of currentBoard?[currentBoard,...boards.filter(b=>b!==currentBoard)]:[undefined]){
       const target=board?document.createElement("div"):el;
       const dx=board?.x??0,dy=board?.y??0;
       if(board){
         target.dataset.menuBoard=board.id;
         Object.assign(target.style,{position:"absolute",left:dx+"px",top:dy+"px",width:w+"px",height:h+"px",overflow:"hidden",isolation:"isolate"});
         el.appendChild(target);
       }
       const result=renderer.render(board?projectBoard(doc,boards,board):structuredClone(doc),target,{width:w,height:h,theme:p.theme,play:p.playing&&p.devicePreview,touch:p.touch,manualInput:true,editSources:true,fxLive:true,fxInteractive:p.playing,
         hoverIds:over?[over]:[],useFontMetrics:true,assetBase:"/rui/asset?file=",preferredInput:p.touch?"Touch":"KeyboardAndMouse"});
       for(const r of result.layout){
         const key=baseId(r.id);
         if(frames.has(key)&&!next.has(key))next.set(key,{x:r.x+dx,y:r.y+dy,w:r.w,h:r.h,sources:r.sources,scale:r.scale});
       }
     }
     if(reveal){
       const rect=next.get(reveal);
       const owner=rect&&boards.find(b=>spans(b,{x:rect.x+rect.w/2,y:rect.y+rect.h/2}));
       const area=owner?Array.from(el.children).find(n=>(n as HTMLElement).dataset.menuBoard===owner.id):el;
       if(area instanceof HTMLElement)uncover(area,frames,[reveal],next);
     }
     scroll.current.bind(el,frames,p.playing);
     pop.current.bind(el,doc,frames,p.playing);
     p.setBoxes(next);
     transition?.();
   }catch(e){p.warn((e as Error).message);}
 },[doc,frames,w,h,p.theme,p.touch,p.devicePreview,p.playing,fonts,over,rendererVersion,reveal,boards,currentBoard]);
 const following=!!p.following;
 useLayoutEffect(()=>{
   if(!following)return;
   const el=stage.current!;
   const item=target&&boxes.get(target)||frameBox;
   const board=boards.find(b=>spans(b,{x:item.x+item.w*.5,y:item.y+item.h*.5}));
   if(board){fit(board.id);return;}
   const next=followCamera(view,item,el.clientWidth,el.clientHeight);
   if(next)setView(next);
 },[following,target,boxes,size.w,size.h]);
 function trackPoint(q:Point,id:string){
   const key=button(id)||id,box=boxes.get(key);
   p.track(q,box&&box.w&&box.h?{id:key,u:(q.x-box.x)/box.w,v:(q.y-box.y)/box.h}:undefined);
 }
 useEffect(()=>{
   function wheel(e:WheelEvent){
     e.preventDefault();
     const list=scroll.current.at(e);
     if(list&&!e.ctrlKey&&!e.shiftKey&&!e.altKey&&!e.metaKey){
       const dy=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?list.clip.clientHeight*z:1);
       list.set(list.offset+dy/z);
       pop.current.over(button(hit(document.elementFromPoint(e.clientX,e.clientY))));
       return;
     }
     if(e.shiftKey&&!e.ctrlKey)setView({...view,x:x-e.deltaY,y:y-e.deltaX});
     else if(e.altKey)setView({...view,x:x-e.deltaX,y:y-e.deltaY});
     else zoom(z*Math.exp(-clamp(e.deltaY,-180,180)*.0025),client(e));
   }
   const el=stage.current!;
   el.addEventListener("wheel",wheel,{passive:false});
   return ()=>el.removeEventListener("wheel",wheel);
 },[view,frames]);
 function cancel(){
   pop.current.release(false);
   setPath([]);pointTo(undefined);expand(false);
   drag.current=null;draggingGuide.current=false;setGuides({});setDraftGuide(undefined);setDrawing(undefined);preview([]);pinch.current=null;
 }
 // Never replace a newer set of guides with the snapshot held by an in-flight gesture.
 useLayoutEffect(()=>{
   if(draggingGuide.current){
     drag.current=null;draggingGuide.current=false;setDraftGuide(undefined);
   }
 },[doc,tool,p.edit,p.playing]);
 useEffect(()=>{setPath([]);pointTo(undefined);expand(false);setDraftGuide(undefined);},[tool,p.playing]);
 function drawPath(kind:"pen"|"pencil",points:Point[],close:boolean){
   const board=boards.find(b=>spans(b,points[0]));
   return vectorOps(kind,board?.id??p.root,points,close,board&&boxes.get(board.id));
 }
 function finishPath(close:boolean){
   if(path.length<2)return;
   const batch=drawPath("pen",path,close);
   commit(batch,[batch[0].id!]);setPath([]);setTool("select");
 }
 useEffect(()=>{
   function down(e:KeyboardEvent){
     if((e.target as Element)?.closest?.("input,textarea,select,[contenteditable]"))return;
     if(p.playing&&e.key==="Tab"){
       const targets=[...host.current!.querySelectorAll<HTMLElement>(".TextButton,.ImageButton")].map(el=>button(hit(el))).filter(Boolean);
       if(targets.length){
         e.preventDefault();
         const i=targets.indexOf(focused),index=i<0?(e.shiftKey?targets.length-1:0):(i+(e.shiftKey?-1:1)+targets.length)%targets.length;
         if(focused)p.activate(focused,"SelectionLost");
         focusButton(targets[index]);p.activate(targets[index],"SelectionGained");
       }
       return;
     }
     if(p.playing&&focused&&(e.key==="Enter"||e.key===" ")){
       e.preventDefault();if(!e.repeat)p.activate(focused);return;
     }
     if(e.key===" "){e.preventDefault();grab.current=true;setHand(true);}
     if(e.key==="Escape"&&!p.playing)cancel();
     if(tool==="pen"&&e.key==="Enter"){e.preventDefault();finishPath(false);}
     if(tool==="pen"&&path.length&&e.key==="Backspace"){e.preventDefault();e.stopImmediatePropagation();setPath(path.slice(0,-1));}
     if(!e.ctrlKey&&!e.metaKey){
       if(e.shiftKey&&e.code==="Digit1")fit("all");
       else if(e.shiftKey&&e.code==="Digit2")fit("selected");
       else if(e.key==="0")fit();
       if(e.key==="+"||e.key==="=")zoom(z*1.25);
       if(e.key==="-")zoom(z/1.25);
     }
   }
   function up(){grab.current=false;setHand(false);}
   window.addEventListener("keydown",down);window.addEventListener("keyup",up);window.addEventListener("blur",up);
   return ()=>{window.removeEventListener("keydown",down);window.removeEventListener("keyup",up);window.removeEventListener("blur",up);};
 });
 function begin(e:Ptr,g:Gesture){
   origin.current=world(client(e));drag.current=g;
   stage.current!.setPointerCapture(e.pointerId);
 }
 function live(e:Ptr,update:(point:Point,dx:number,dy:number,ev:Ptr)=>Op[]){
   let ops:Op[]=[];
   begin(e,{move:(q,dx,dy,ev)=>{ops=update(q,dx,dy,ev);preview(ops);},end:()=>{if(ops.length)commit(ops);}});
 }
 function gradientHandle(e:Ptr,q:Box,n:NonNullable<typeof selected>,g:Gradient,handle:string){
   const {ax,bx,c}=axes(g,q),angle=-prop(n,"Rotation",0)*Math.PI/180;
   if(handle.startsWith("gradient-stop")){
     const dx=bx.x-ax.x,dy=bx.y-ax.y;
     const project=(x:number,y:number)=>((x*Math.cos(angle)-y*Math.sin(angle))*dx+(x*Math.sin(angle)+y*Math.cos(angle))*dy)/Math.max(.0001,dx*dx+dy*dy);
     const position=(v:number)=>Math.round(clamp(v,0,1)*10000)/10000;
     if(handle==="gradient-stop-add"){
       if(g.stops.length>=20){p.warn("Maximal 20 Farbstopps pro Verlauf.");return;}
       const pt=world(client(e));
       const at=position(project(pt.x-q.x-q.w/2,pt.y-q.y-q.h/2)+((q.w/2-ax.x)*dx+(q.h/2-ax.y)*dy)/Math.max(.0001,dx*dx+dy*dy));
       const stop=interpolate(g.stops,at),stops=[...g.stops,stop].sort((a,b)=>a.at-b.at);
       p.pickStop(stops.indexOf(stop));commit([paintOp(n,{...g,stops})]);return;
     }
     const index=Number(handle.slice("gradient-stop-".length));
     p.pickStop(index);
     live(e,(_pt,mx,my,ev)=>{
       const old=g.stops[index],at=old.at+project(mx,my);
       const stop={...old,at:position(ev.shiftKey?Math.round(at*20)/20:at)};
       const stops=g.stops.map((s,i)=>i===index?stop:s).sort((a,b)=>a.at-b.at);
       p.pickStop(stops.indexOf(stop));
       return [paintOp(n,{...g,stops})];
     });
     return;
   }
   live(e,(p,_dx,_dy,ev)=>{
     const next=structuredClone(g),lx=p.x-q.x-q.w/2,ly=p.y-q.y-q.h/2;
     const vx=q.w/2+lx*Math.cos(angle)-ly*Math.sin(angle),vy=q.h/2+lx*Math.sin(angle)+ly*Math.cos(angle);
     if(handle==="gradient-center")next.center=[round(vx/q.w),round(vy/q.h)];
     else if(handle==="gradient-y")next.scale[1]=clamp(round(Math.hypot(vx-c.x,vy-c.y)*2/q.h),.01,5);
     else{
       const linear=g.type==="linear",start=handle==="gradient-start";
       const a=start?{x:vx,y:vy}:ax,b=start?bx:{x:vx,y:vy};
       const rad=Math.atan2(b.y-a.y,b.x-a.x);
       next.angle=ev.shiftKey?Math.round(rad*12/Math.PI)*15:round(rad*180/Math.PI);
       const length=Math.hypot(b.y-a.y,b.x-a.x);
       if(linear)next.center=[(a.x+b.x)/2/q.w,(a.y+b.y)/2/q.h];
       const base=linear?Math.abs(q.w*Math.cos(rad))+Math.abs(q.h*Math.sin(rad)):q.w/2;
       next.scale[0]=clamp(round(length/base),.01,5);
     }
     return [paintOp(n,next)];
   });
 }
 function dragGuide(e:Ptr,target:HTMLElement){
   const axis=target.dataset.guideAxis as Axis,index=Number(target.dataset.guideIndex??-1);
   const plane=planes.find(item=>item.id===target.dataset.guideOwner);
   if(!p.edit||!plane)return;
   if(plane.locked){p.warn("Diese Ebene ist gesperrt.");return;}
   const {id,box:b,settings,scale}=plane,lines=[...(settings.lines||[])];
   if(index===-1&&lines.length>=256){p.warn("Pro Ebene sind höchstens 256 Hilfslinien möglich.");return;}
   const extent=axisLength(b,axis)/scale;
   const anchors=edges(b,axis);
   for(const f of frames.values()){
     const child=boxes.get(f.node.id);
     if(f.parent?.id===id&&child&&!prop(f.node,"Rotation",0))anchors.push(...edges(child,axis));
   }
   let change:DraftGuide|undefined;
   draggingGuide.current=true;
   begin(e,{move:(q,dx,dy,ev)=>{
     if(!change&&Math.hypot(dx,dy)*z<2)return;
     const pointer=client(ev),remove=rulersOn&&pointer[axis]<=rulerWidth;
     let at=localPoint(plane,q)[axis];
     if(!remove&&p.snap&&!ev.altKey&&!plane.angle){
       const targets=guideTargets(planes,axis,{...q,w:0,h:0},z,{owner:id,index});
       const snap=axisSnap(q[axis],0,[...targets,...anchors],5/z);
       at+=snap.delta/scale;
     }
     change={owner:id,axis,index,at:round(clamp(at,0,extent)),remove,pointer};
     setDraftGuide(change);
   },end:()=>{
     draggingGuide.current=false;setDraftGuide(undefined);
     if(!change){if(index>=0)select([id]);return;}
     if(change.remove){
       if(index<0)return;
       lines.splice(index,1);
     }else if(index<0)lines.push(newLine(axis,change.at));
     else lines[index]={...lines[index],at:change.at};
     commit([{op:"guides",id,lines,visible:true}]);
   }});
 }
 function start(e:Ptr){
   if((e.target as HTMLElement).closest(".cv-menu-title"))return;
   expand(false);
   if(e.button===2||editing||p.session.brushes.length)return;
   const point=client(e);
   let a=world(point);
   if(e.pointerType==="touch"){
     fingers.current.set(e.pointerId,point);
     if(fingers.current.size===2){
       cancel();stage.current!.setPointerCapture(e.pointerId);
       const [m,n]=[...fingers.current.values()];
       pinch.current={center:world({x:(m.x+n.x)/2,y:(m.y+n.y)/2}),dist:Math.max(1,Math.hypot(m.x-n.x,m.y-n.y)),cam:view};return;
     }
   }
   const target=e.target as HTMLElement;
   const board=target.closest<HTMLElement>("[data-menu-board]")?.dataset.menuBoard;
   if(board&&board!==currentBoard?.id)chooseBoard(board);
   const id=hit(target),handle=target.dataset.handle;
   if(e.button===1||grab.current||tool==="pan"){
     e.preventDefault();begin(e,{move:(_q,_dx,_dy,ev)=>{const m=client(ev);setView({x:x+m.x-point.x,y:y+m.y-point.y,z});},end:()=>{}});return;
   }
   if(p.playing){
     if(target.matches("canvas[data-studio-fx]"))return;
     const key=button(id);
     // A marked horizontal prototype control drives its local numeric action, 0–100.
     const range=boxes.get(key);
     if(range&&range.w>0&&frames.get(key)?.node.tags?.includes("PrototypeSlider")){
       let previous=-1;
       const change=(q:Point)=>{
         const value=Math.round(100*clamp((q.x-range.x)/range.w,0,1));
         if(value!==previous){previous=value;p.activate(key,"Activated",value);}
       };
       begin(e,{move:change,end:up=>change(world(client(up)))});
       change(a);
       return;
     }
     const list=scroll.current.at(e);
     const animated=pop.current.enabled(key);
     if(animated||(list&&e.pointerType==="touch")){
       const startY=list?.offset??0;
       if(animated)pop.current.press(key);
       let moved=false;
       begin(e,{move:(_q,dx,dy)=>{
         if(e.pointerType!=="touch")return;
         if(!moved&&Math.hypot(dx,dy)*z>6){moved=true;pop.current.release(false);}
         if(moved)list?.set(startY-dy);
       },end:up=>{
         const current=button(hit(document.elementFromPoint(up.clientX,up.clientY)));
         const accept=!moved&&current===key;
         if(up.pointerType==="mouse")pop.current.over(current);
         pop.current.release(accept);
         if(accept&&key)p.activate(key);
       }});
       return;
     }
     if(key){trackPoint(a,key);hoverButton("");p.activate(key);}
     return;
   }
   const guide=target.closest<HTMLElement>("[data-guide-axis]");
   if(guide){dragGuide(e,guide);return;}
   if(target.closest(".cv-guide-unit"))return;
   if(tool==="pen"&&p.edit){
     select([]);
     if(path.length>2&&Math.hypot(a.x-path[0].x,a.y-path[0].y)*z<10){finishPath(true);return;}
     if(path.length>1&&Math.hypot(a.x-path.at(-1)!.x,a.y-path.at(-1)!.y)*z<3){finishPath(false);return;}
     setPath([...path,a]);return;
   }
   if(tool==="pencil"&&p.edit){
     select([]);const pts=[a];setPath(pts);
     begin(e,{move:q=>{
       if(Math.hypot(q.x-pts.at(-1)!.x,q.y-pts.at(-1)!.y)*z>.9){pts.push(q);setPath([...pts]);}
     },end:()=>{
       if(pts.length>1){
         const batch=drawPath("pencil",simplify(pts,1.5/z),false);
         commit(batch,[batch[0].id!]);
       }
       setPath([]);setTool("select");
     }});
     return;
   }
   if(handle&&selected&&box&&p.edit&&!chosen[0]?.blocked){
     if(handle==="rotate"){
       const cx=box.x+box.w/2,cy=box.y+box.h/2;
       const initial=Math.atan2(a.y-cy,a.x-cx),rotation=prop(selected,"Rotation",0);
       live(e,(q,_dx,_dy,ev)=>{
         const deg=rotation+(Math.atan2(q.y-cy,q.x-cx)-initial)*180/Math.PI;
         return [{op:"edit",id:selected.id,rotation:ev.shiftKey?Math.round(deg/15)*15:round(deg)}];
       });
     }else if(handle.startsWith("gradient-")&&paint)gradientHandle(e,box,selected,paint,handle);
     else live(e,(_q,dx,dy,ev)=>{
       const angle=-prop(selected,"Rotation",0)*Math.PI/180;
       if(!angle&&!ev.shiftKey&&p.snap&&!ev.altKey){
         const candidate=resized(box,handle,dx,dy,false);
         const fixed=stationary(planes,frames,ids);
         const sx=/[ew]/.test(handle)?axisSnap(candidate.x+(handle.includes("e")?candidate.w:0),0,guideTargets(fixed,"x",candidate,z),5/z):undefined;
         const sy=/[ns]/.test(handle)?axisSnap(candidate.y+(handle.includes("s")?candidate.h:0),0,guideTargets(fixed,"y",candidate,z),5/z):undefined;
         dx+=sx?.delta??0;dy+=sy?.delta??0;setGuides({x:sx?.guide,y:sy?.guide});
       }else setGuides({});
       const next=resized(box,handle,dx*Math.cos(angle)-dy*Math.sin(angle),dx*Math.sin(angle)+dy*Math.cos(angle),ev.shiftKey);
       if(angle){
         const cx=next.x-box.x+(next.w-box.w)/2,cy=next.y-box.y+(next.h-box.h)/2;
         next.x+=cx*(Math.cos(angle)-1)+cy*Math.sin(angle);
         next.y+=cy*(Math.cos(angle)-1)-cx*Math.sin(angle);
       }
       return [resizeOp(selected,box,next,boxes.get(chosen[0].parent?.id??""))];
     });
     return;
   }
   if((tool==="select"||tool==="gradient")&&id){
     const f=frames.get(id)!;
     if(tool==="gradient"&&p.edit&&!f.blocked){
       select([id]);if(!existingPaint(doc,f.node))commit([paintOp(f.node,defaultPaint(prop(f.node,"BackgroundColor3","#7867ED")))]);return;
     }
     if(e.shiftKey||e.ctrlKey||e.metaKey){
       select(ids.includes(id)?ids.filter(k=>k!==id):[...ids,id]);return;
     }
     const keys=ids.includes(id)?ids:[id];select(keys);
     if(!p.edit||f.blocked||tool==="gradient")return;
     const moving=keys.map(k=>frames.get(k)!).filter(t=>t&&!t.blocked&&!auto(t.parent)&&t.parent&&!keys.includes(t.parent.id));
     const bs=moving.flatMap(t=>boxes.get(t.node.id)??[]);
     if(!bs.length)return;
     const group=bounds(bs),near=[frameBox,...[...frames.values()].filter(t=>!keys.includes(t.node.id)&&t.parent===f.parent).flatMap(t=>boxes.get(t.node.id)??[])];
     const fixed=stationary(planes,frames,keys);
     live(e,(_,dx,dy,ev)=>{
       if(Math.abs(dx*z)+Math.abs(dy*z)<2)return [];
       if(ev.shiftKey){if(Math.abs(dx)>Math.abs(dy))dy=0;else dx=0;}
       if(p.snap&&!ev.altKey){
         const next={...group,x:group.x+dx,y:group.y+dy};
         const sx=ev.shiftKey&&!dx?undefined:axisSnap(next.x,next.w,[...guideTargets(fixed,"x",next,z),...near.flatMap(t=>edges(t,"x"))],5/z);
         const sy=ev.shiftKey&&!dy?undefined:axisSnap(next.y,next.h,[...guideTargets(fixed,"y",next,z),...near.flatMap(t=>edges(t,"y"))],5/z);
         dx+=sx?.delta??0;dy+=sy?.delta??0;setGuides({x:sx?.guide,y:sy?.guide});
       }else setGuides({});
       return moving.map(t=>moveOp(t.node,dx,dy,boxes.get(t.node.id),boxes.get(t.parent!.id)));
     });
     return;
   }
   if(tool==="gradient"){setTool("select");return;}
   const draw=tool!=="select"&&p.edit;
   function snapPoint(q:Point,ev:Ptr){
     if(!draw||!p.snap||ev.altKey||ev.shiftKey){setGuides({});return q;}
     const b={...q,w:0,h:0};
     const sx=axisSnap(q.x,0,guideTargets(planes,"x",b,z),5/z),sy=axisSnap(q.y,0,guideTargets(planes,"y",b,z),5/z);
     setGuides({x:sx.guide,y:sy.guide});
     return {x:q.x+sx.delta,y:q.y+sy.delta};
   }
   a=snapPoint(a,e);
   let end=a,area=rect(a,a);
   begin(e,{move:(q,dx,dy,ev)=>{
     end=snapPoint(q,ev);
     if(draw&&ev.shiftKey&&tool!=="line"){const side=Math.max(Math.abs(dx),Math.abs(dy));end={x:a.x+Math.sign(dx||1)*side,y:a.y+Math.sign(dy||1)*side};}
     area=rect(a,end);setDrawing(area);
   },end:()=>{
     if(!draw){
       const result=area.w*z<3||area.h*z<3?[]:[...frames.values()].filter(f=>{
         const b=boxes.get(f.node.id);
         return f.parent&&b&&!f.blocked&&spans(area,b)&&spans(area,{x:b.x+b.w,y:b.y+b.h});
       }).map(f=>f.node.id);
       select([...new Set([...(e.shiftKey?ids:[]),...result.filter(k=>!result.includes(frames.get(k)?.parent?.id??""))])]);return;
     }
     const kind=tool as "rectangle"|"frame"|"line"|"text"|"ellipse"|"button";
     const clicked=area.w*z<4&&area.h*z<4;
     if(clicked){
       const [dw,dh]=kind==="text"?[230,46]:kind==="frame"?[360,280]:kind==="button"?[180,54]:[140,140];
       area={...a,w:dw,h:dh};
     }
     let parent=boards.find(b=>spans(b,a))?.id??p.root,ancestor=frames.get(id);
     while(ancestor?.parent){
       const r=boxes.get(ancestor.node.id);
       if(surface(ancestor.node)&&!ancestor.blocked&&!(ancestor.node as {component?:unknown}).component&&r&&spans(r,a)&&spans(r,end)){
         parent=ancestor.node.id;break;
       }
       ancestor=frames.get(ancestor.parent.id);
     }
     const offset=boxes.get(parent)??frameBox;
     if(tool==="star"||tool==="polygon"){
       const batch=vectorOps(tool,parent,[area,{x:area.x+area.w,y:area.y+area.h}],true,offset);
       commit(batch,[batch[0].id!]);setTool("select");return;
     }
     const op=createShape(kind,parent,{...area,x:area.x-offset.x,y:area.y-offset.y});
     if(kind==="line"){
       const dx=clicked?140:end.x-a.x,dy=clicked?0:end.y-a.y,len=Math.max(1,Math.hypot(dx,dy));
       op.rotation=round(Math.atan2(dy,dx)*180/Math.PI);
       op.position=[Math.round(a.x+(dx-len)/2-offset.x),Math.round(a.y+dy/2-offset.y-1)];
       op.size=[Math.round(len),2];
     }
     commit([op],[op.id!]);setTool("select");
   }});
 }
 function move(e:Ptr){
   const m=client(e);
   if(fingers.current.has(e.pointerId))fingers.current.set(e.pointerId,m);
   if(pinch.current&&fingers.current.size===2){
     const [a,b]=[...fingers.current.values()],t=pinch.current;
     const f=clamp(t.cam.z*Math.hypot(a.x-b.x,a.y-b.y)/t.dist,.015,32);
     setView({x:(a.x+b.x)/2-f*t.center.x,y:(a.y+b.y)/2-f*t.center.y,z:f});return;
   }
   const q=world(m);
   trackPoint(q,hit(e.target));
   if(tool==="pen")pointTo(q);
   if(drag.current)drag.current.move(q,q.x-origin.current.x,q.y-origin.current.y,e);
   else if(!p.playing)p.setHover(hit(e.target));
   else if(e.pointerType==="mouse")enter(button(hit(e.target)));
 }
 function end(e:Ptr){
   fingers.current.delete(e.pointerId);
   if(pinch.current){pinch.current=null;return;}
   const g=drag.current;drag.current=null;setGuides({});setDrawing(undefined);g?.end(e);
 }
 function overlay(b:Box){
   return {left:x+b.x*z,top:y+b.y*z,width:step(b.w,z),height:step(b.h,z)};
 }
 const marks=box&&paint&&axes(paint,box);
 const period=z<.08?1000:z<.3?160:z<1?40:z<3?16:z<12?4:1;
 const rulerStyle=p.grid?{backgroundSize:period*z+"px "+period*z+"px",backgroundPosition:(x-period*z/2)+"px "+(y-period*z/2)+"px"}:{};
 const hoverBox=boxes.get(p.hover);
 const points=box&&paint&&marks&&tool==="gradient"?[
   {name:"gradient-center",pos:marks.c},
   ...(paint.type==="linear"?[{name:"gradient-start",pos:marks.ax}]:paint.type!=="angular"?[{name:"gradient-y",pos:marks.by}]:[]),
   {name:"gradient-end",pos:marks.bx}
 ]:[];
 return <div className={"cv-center"+(p.dark?" is-dark":"")}>
   <div ref={stage} className={"cv-viewport"+(p.grid?" dotted":"")} style={{...rulerStyle,cursor:hand||tool==="pan"?"grab":p.playing?"default":tool==="select"?"default":"crosshair"}}
      onDragOver={e=>{if(e.dataTransfer.types.includes("Files"))e.preventDefault();}}
      onDrop={e=>{if(e.dataTransfer.files.length){e.preventDefault();p.image(e.dataTransfer.files[0],world(client(e)));}}}
      onPointerDownCapture={start} onPointerMove={move} onPointerLeave={()=>{p.track();p.setHover("");if(p.playing)enter("");}} onPointerUpCapture={end}
      onPointerCancel={()=>{cancel();fingers.current.clear();}}
      onDoubleClick={e=>{const id=hit(e.target),f=frames.get(id);if(p.edit&&!p.playing&&f&&!f.blocked&&f.node.className.startsWith("Text")&&typeof prop(f.node,"Text","")==="string"){
        if(prop(f.node,"RichText")){select([id]);return;}
        textEdit(id);
      }}}>
     {boards.length?boards.map(b=><button key={b.id} className="cv-menu-title" style={{left:x+b.x*z,top:y+b.y*z-25,maxWidth:b.w*z}}
       title={b.name+" einpassen"} onClick={()=>{chooseBoard(b.id);select([b.id]);fit(b.id);}}>{b.name}</button>):
       <div className="cv-board-title" style={{left:x,top:y-25}}>{doc.meta?.name} <span>{w} × {h}</span></div>}
     <div ref={host} className={"cv-host"+(p.playing?" playing":"")} style={{width:w,height:h,transform:"translate("+x+"px,"+y+"px) scale("+z+")"}} />
     {!p.playing&&<GuideOverlay planes={planes} draft={draftGuide} view={view} size={size} owner={owner}
       rulers={rulersOn} edit={p.edit&&tool==="select"&&!hand}/>}
     {!!p.session.brushes.length&&<LiveCursors session={p.session} doc={doc} width={w} height={h} view={view} setView={setView} touch={p.touch} theme={p.theme} boxes={boxes}/>}
     {p.playing&&focused&&boxes.has(focused)&&<div className="cv-outline" style={overlay(boxes.get(focused)!)}/>}
     {!p.playing&&<>
       {p.following&&<div className="cv-live-count" role="status" data-live-focus={target}><i/>Live · {p.following.label}</div>}
       {reveal&&boxes.has(reveal)&&<div className="cv-peer-selection" style={{...overlay(boxes.get(reveal)!),outlineColor:"#ff5868"}}/>}
       {!p.session.brushes.length&&p.peers.map(peer=>{
         const point=peerPoint(peer.aim,peer.point,boxes);
         return <div key={peer.key}>
          {boxes.has(peer.selected)&&<div className="cv-peer-selection" style={{...overlay(boxes.get(peer.selected)!),outlineColor:peer.color}}/>}
          {point&&<div className="cv-peer" style={{color:peer.color,left:x+point[0]*z,top:y+point[1]*z}}><MousePointer2 fill="currentColor" stroke="white" size={18}/><b style={{backgroundColor:"#1a1b24",borderLeft:"4px solid currentColor"}}><span>{peer.name}</span></b></div>}
       </div>})}
       {p.hover&&!ids.includes(p.hover)&&hoverBox&&<div className="cv-hover" style={overlay(hoverBox)}/>}
       {ids.map(id=>{
         const n=frames.get(id),b=boxes.get(id);if(!b||!n?.parent)return null;
         const single=ids.length===1,can=single&&!n.blocked&&p.edit;
         return <div key={id} className={"cv-outline"+(n.blocked?" locked":"")} style={{...overlay(b),transform:"rotate("+prop(n.node,"Rotation",0)+"deg)"}}>
           {can&&tool==="select"&&<>
             {["nw","ne","sw","se","n","s","e","w"].filter(k=>k.length>1||Math.min(b.w,b.h)*z>30).map(k=><i key={k} className={"cv-grip "+k} data-handle={k} style={{cursor:k+"-resize"}}/>)}
             <i className="cv-rotate" title="Rotate" data-handle="rotate"/>
           </>}
           {can&&marks&&points.length>0&&<>
             <svg className="cv-axis" width="100%" height="100%">
               <line x1={marks.ax.x*z} y1={marks.ax.y*z} x2={marks.bx.x*z} y2={marks.bx.y*z}/>
               <line data-handle="gradient-stop-add" className="cv-rail" x1={marks.ax.x*z} y1={marks.ax.y*z} x2={marks.bx.x*z} y2={marks.bx.y*z}><title>Add color stop</title></line>
               {points.some(a=>a.name==="gradient-y")&&<line x1={marks.c.x*z} y1={marks.c.y*z} x2={marks.by.x*z} y2={marks.by.y*z}/>}
             </svg>
             {paint?.stops.map((s,i)=>{
               const dx=marks.bx.x-marks.ax.x,dy=marks.bx.y-marks.ax.y;
               const left=z*(marks.ax.x+s.at*dx),top=z*(marks.ax.y+s.at*dy);
               const rotation=Math.atan2(dy,dx);
               return <span key={i} className="cv-stop-origin" style={{left,top,transform:"rotate("+rotation+"rad)"}}>
                  <i data-handle={"gradient-stop-"+i} className={"cv-stage-stop"+(i===Math.min(p.stopIndex,paint.stops.length-1)?" active":"")}
                     style={{backgroundColor:s.color,transform:"rotate("+(-rotation)+"rad)"}} title={round(s.at*100)+" % · "+s.color}/>
               </span>;
             })}
             {points.map(pt=><i key={pt.name} data-handle={pt.name} className={"cv-paint-grip "+pt.name} title={pt.name==="gradient-center"?"Mittelpunkt":"Verlauf ziehen"}
              style={{left:z*pt.pos.x,top:z*pt.pos.y,background:pt.name==="gradient-center"?"white":pt.name==="gradient-start"?paint?.stops[0].color:paint?.stops.at(-1)?.color}}/>)}
           </>}
           {single&&<b className="cv-dims">{Math.round(b.w)} × {Math.round(b.h)}</b>}
         </div>;
       })}
       {drawing&&<div className="cv-draw" style={{...overlay(drawing),borderRadius:tool==="ellipse"?"50%":0}}/>}
       {path.length>0&&<svg className="cv-sketch"><g transform={"translate("+x+" "+y+") scale("+z+")"}>
         <path d={linkPoints(path)} fill="none" stroke="#7056EB" strokeWidth={Math.max(1/z,4)} strokeLinejoin="round"/>
         {tool==="pen"&&cursor&&<path d={linkPoints([path.at(-1)!,cursor])} stroke="#7056EB" strokeWidth={1.5/z}/>}
         {tool==="pen"&&path.map((pt,i)=><circle key={i} cx={pt.x} cy={pt.y} r={4/z} stroke="#7056EB" strokeWidth={1.5/z} fill="white"/>)}
       </g></svg>}
       {guides.x!==undefined&&<i className="cv-snap" style={{left:x+guides.x*z,top:0,bottom:0,width:1}}/>}
       {guides.y!==undefined&&<i className="cv-snap" style={{top:y+guides.y*z,left:0,right:0,height:1}}/>}
       {editing&&box&&selected&&<textarea className="cv-inline" style={{...overlay(box),minWidth:100,minHeight:36,fontSize:clamp(z*prop(selected,"TextSize",18),13,70)}}
          autoFocus onFocus={e=>e.target.select()} defaultValue={prop(selected,"Text","")} onKeyDown={e=>{
            if(e.key==="Escape"){e.currentTarget.dataset.cancel="1";e.currentTarget.blur();}
            if(e.key==="Enter"&&!e.shiftKey)e.currentTarget.blur();
          }} onBlur={e=>{if(!e.target.dataset.cancel)commit([{op:"edit",id:editing,text:e.target.value}]);textEdit("");}}/>}
     </>}
   </div>
   {tool==="pen"&&<div className="cv-path-help">Click for points · Enter to finish · First point to close</div>}
   {!p.playing&&more&&<div className="cv-shapes">
     {vectors.map(([k,t,I])=><button key={k} title={t} onClick={()=>{setTool(k);expand(false);}}><I/>{t}</button>)}
   </div>}
   {!p.playing&&<div className="cv-dock">
    {tools.map(([k,label,Icon],i)=><button key={k} title={label} aria-label={label} aria-pressed={tool===k} disabled={!p.edit&&i>1}
      onClick={()=>setTool(k)}><Icon size={19}/></button>)}
    <button title="Vector tools" aria-expanded={more} aria-pressed={vectors.some(v=>v[0]===tool)} disabled={!p.edit} onClick={()=>expand(!more)}><PenTool/><ChevronDown/></button>
    <button title="Insert image" disabled={!p.edit} onClick={()=>p.image()}><ImagePlus size={19}/></button>
   </div>}
   <div className="cv-zoom" style={rulersOn?{top:rulerWidth+9}:undefined}>
     {!!boards.length&&<button className="cv-menu-all" title="Show menus side by side" onClick={()=>fit()}>{boards.length} Menüs</button>}
     {!p.playing&&<button title="Rulers" aria-pressed={rulersOn} disabled={!p.edit||rulerIds.some(id=>frames.get(id)?.blocked)}
       onClick={()=>commit(rulerIds.map(id=>({op:"guides",id,rulers:!rulersOn})))}><Ruler size={16}/></button>}
     <button title="Zoom out" onClick={()=>zoom(z/1.25)}><ZoomOut size={16}/></button>
     <input aria-label="Zoom percentage" value={zoomInput||round(z*100)+"%"} inputMode="decimal" onFocus={e=>e.target.select()}
       onChange={e=>changeZoom(e.target.value)} onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur();}}
       onBlur={()=>{const v=parseFloat(zoomInput);if(v>0)zoom(v/100);changeZoom("");}}/>
     <button title="Zoom in" onClick={()=>zoom(z*1.25)}><Plus size={16}/></button>
     <button title="Fit screen · 0" onClick={()=>fit()}><Scan size={16}/></button>
     <button title="Center selection · Shift + 2" onClick={()=>fit("selected")}><Crosshair size={15}/></button>
   </div>
 </div>;
}
