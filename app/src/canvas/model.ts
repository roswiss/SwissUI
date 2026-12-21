import { findNode, rootsOf, type RuiDoc, type RuiNode, type StyleSources } from "../lib/rui.ts";
import type { Gradient } from "./PaintEditor.tsx";

export type Box = {x:number;y:number;w:number;h:number;sources?:StyleSources;scale?:number};
export type Point = {x:number;y:number};
export type Op = {op:string; id?:string; [field:string]:unknown};
export type Paint = Gradient & {nativeApproximation?:boolean;nativeReasons?:string[]};
export type Data = {fx?:Record<string,Record<string,Record<string,unknown>>>;paints?:Record<string,Paint>;locked?:Record<string,boolean>;vectors?:Record<string,unknown>;stacks?:Record<string,Record<string,unknown>>};
export type Frame = {node:RuiNode;parent?:RuiNode; depth:number; blocked:boolean};
export type Tool = "select"|"pan"|"frame"|"rectangle"|"ellipse"|"text"|"button"|"line"|"gradient"|"pen"|"star"|"polygon"|"pencil";
export const shapes = {frame:"Frame",rectangle:"Rechteck",ellipse:"Ellipse",text:"Text",button:"Button",line:"Linie"};
export const uid = (type="layer") => type+"-"+crypto.randomUUID().slice(0,8);
export const clamp=(n:number,min:number,max:number)=>Math.max(min,Math.min(n,max));
export const val=(raw:unknown,fallback:unknown=undefined):any=>
  raw!==null && typeof raw==="object" && "value" in raw ? raw.value : raw??fallback;
export const typed=(type:string,value:unknown)=>({$type:type,value});
export const prop=(n:RuiNode|undefined,key:string,d?:unknown)=>val(n?.properties?.[key],d);
export const meta=(doc:RuiDoc):Data=>(doc.extensions as Record<string,Data>)?.["swissui.canvas"]||{};
export const modifier=(node:RuiNode|undefined,type:string)=>node?.children?.find(n=>n.className===type);
export const auto=(node?:RuiNode)=>node?.children?.find(n=>/^UI(Grid|List|Table|Page)Layout$/.test(n.className));
export const surface=(n:RuiNode)=>/^(Frame|CanvasGroup|ScrollingFrame)$/.test(n.className);
export const gui=(n:RuiNode)=>!n.className.startsWith("UI") && n.className!=="StyleQuery" && n.className!=="LocalScript";
export const isShown=(n:RuiNode)=>prop(n,n.className==="ScreenGui"?"Enabled":"Visible")!==false;
// Native order breaks ties. Never reorder the underlying layout while listing layers.
export function layerDepth(n:RuiNode,boxes:Map<string,Box>){
 const raw=n.className==="ScreenGui"?prop(n,"DisplayOrder",0):prop(n,"ZIndex",boxes.get(n.id)?.sources?.ZIndex?.value??1);
 return typeof raw==="number"?raw:1;
}
export function paintOrder(nodes:readonly RuiNode[],boxes:Map<string,Box>){
 return nodes.filter(gui).sort((a,b)=>layerDepth(a,boxes)-layerDepth(b,boxes));
}
// Place beside the reference in both the native list and the visible Z stack.
export function layerPlacement(n:RuiNode,parent:RuiNode,ref:RuiNode|undefined,above:boolean,boxes:Map<string,Box>,reparent=false):Op[]{
 const others=parent.children?.filter(t=>t.id!==n.id)??[];
 const index=ref?others.indexOf(ref)+(above?1:0):others.length;
 const target=ref??paintOrder(others,boxes).at(-1);
 const ops:Op[]=[reparent?{op:"reparent",id:n.id,index,parent:parent.id}:{op:"order",id:n.id,index}];
 if(target){
   const z=layerDepth(target,boxes),old=layerDepth(n,boxes);
   if(z!==old&&(ref||z>old))ops.push({op:"edit",id:n.id,z});
 }
 return ops;
}
export const round=(n:number)=>Math.round(n*100)/100;
export const rect=(a:Point,b:Point)=>({x:Math.min(a.x,b.x),y:Math.min(a.y,b.y),w:Math.abs(a.x-b.x),h:Math.abs(a.y-b.y)});
export const spans=(box:Box,p:Point)=>p.x>=box.x&&p.y>=box.y&&p.x<=box.x+box.w&&p.y<=box.y+box.h;
export const bounds=(boxes:Box[])=>{
 const x=Math.min(...boxes.map(b=>b.x)),y=Math.min(...boxes.map(b=>b.y));
 return {x,y,w:Math.max(...boxes.map(b=>b.x+b.w))-x,h:Math.max(...boxes.map(b=>b.y+b.h))-y};
};
export function tree(doc:RuiDoc) {
 const nodes=new Map<string,Frame>();
 const locked=meta(doc).locked;
 function visit(n:RuiNode,parent?:RuiNode,depth=0,ancestor=false){
   const blocked=!!(ancestor||locked?.[n.id]);
   nodes.set(n.id,{node:n,parent,depth,blocked});
   n.children?.forEach(c=>visit(c,n,depth+1,blocked));
 }
 rootsOf(doc).forEach(n=>visit(n));
 return nodes;
}
export function designSize(doc:RuiDoc) {
 const v=val((doc.meta as Record<string,unknown>)?.designViewport);
 return Array.isArray(v)&&v.length===2?{w:v[0] as number,h:v[1] as number}:{w:1920,h:1080};
}
export function existingPaint(doc:RuiDoc,n:RuiNode):Paint|null {
 const saved=meta(doc).paints?.[n.id];
 if(saved)return saved;
 const g=modifier(n,"UIGradient");
 type Key={time:number;color:string;value:number};
 const keys=(p:string)=> (g?.properties?.[p] as {keypoints?:Key[]})?.keypoints;
 const colors=keys("Color");
 if(!colors?.length)return null;
 const alpha=keys("Transparency")??[];
 const opacity=(at:number)=>{
   if(!alpha.length)return 1;
   const idx=alpha.findIndex(t=>t.time>=at);
   if(idx<=0)return 1-alpha[idx<0?alpha.length-1:idx].value;
   const a=alpha[idx-1],b=alpha[idx];
   return 1-(a.value+(b.value-a.value)*(at-a.time)/Math.max(.0001,b.time-a.time));
 };
 return {type:prop(g,"Type")==="Radial"?"radial":"linear",angle:prop(g,"Rotation",0),center:[.5,.5],scale:[1,1],
   stops:colors.map(k=>({at:k.time,color:k.color,opacity:opacity(k.time)}))};
}
export const defaultPaint=(color:string):Gradient=>({type:"linear",angle:28,center:[.5,.5],scale:[1,1],
 stops:[{at:0,color,opacity:1},{at:1,color:"#29E2D7",opacity:1}]});
// A StyleQuery can supply geometry that is absent from the source node.
function localOrigin(n:RuiNode,b:Box,parent?:Box) {
 if(Array.isArray(b.sources?.Position?.value))return b.sources.Position.value;
 const anchor=prop(n,"AnchorPoint",[0,0]);
 const scale=parent?.scale||1;
 return [0,(b.x-(parent?.x??0)+anchor[0]*b.w)/scale,0,(b.y-(parent?.y??0)+anchor[1]*b.h)/scale];
}
export function moveOp(n:RuiNode,dx:number,dy:number,b?:Box,parent?:Box):Op {
 dx/=parent?.scale||1;dy/=parent?.scale||1;
 if(b&&!prop(n,"Position")){
   const origin=localOrigin(n,b,parent);
   return {op:"edit",id:n.id,position:[origin[0],Math.round(origin[1]+dx),origin[2],Math.round(origin[3]+dy)]};
 }
 return {op:"move",id:n.id,dx:Math.round(dx),dy:Math.round(dy)};
}
// Retain parent-relative scales and anchor points when the designer edits pixel bounds.
export function resizeOp(n:RuiNode,b:Box,next:Box,parent?:Box):Op {
 const scale=b.scale||1,ps=parent?.scale||1;
 const size=prop(n,"Size",b.sources?.Size?.value??[0,b.w/scale,0,b.h/scale]),pos=prop(n,"Position",localOrigin(n,b,parent)),anchor=prop(n,"AnchorPoint",[0,0]);
 const dw=next.w-b.w,dh=next.h-b.h;
 const edit:Op={op:"edit",id:n.id,size:[size[0],Math.round(size[1]+dw/scale),size[2],Math.round(size[3]+dh/scale)]};
 if(!pos.length)return edit;
 if(pos.length===4 && (next.x!==b.x||next.y!==b.y||anchor[0]||anchor[1]))
   edit.position=[pos[0],Math.round(pos[1]+(next.x-b.x+dw*anchor[0])/ps),pos[2],Math.round(pos[3]+(next.y-b.y+dh*anchor[1])/ps)];
 return edit;
}
// Write through to the active local rule, but never silently edit a shared selector.
export function activeRules(doc:RuiDoc,boxes:Map<string,Box>,ops:Op[]):Op[]{
 type Rule={id:string;selector:string;properties:Record<string,unknown>};
 const sheets=doc.stylesheets as {id:string;rules?:Rule[]}[]|undefined;
 if(!sheets?.length)return ops;
 const frames=tree(doc),edits=new Map<Rule,Rule>(),out:Op[]=[];
 for(const op of ops){
   const frame=op.id&&frames.get(op.id);
   const sources=op.id?boxes.get(op.id)?.sources:undefined;
   if(op.op!=="edit"||!sources||!frame||frame.blocked){out.push(op);continue;}
   const rest={...op};
   for(const [key,propName] of [["size","Size"],["position","Position"],["fontSize","TextSize"],["visible","Visible"]] as const){
     const source=sources[propName];
     if(!source||!(key in op)||frame.node.properties?.[propName]!==undefined)continue;
     const rule=sheets.find(s=>s.id===source.sheet)?.rules?.find(r=>r.id===source.id);
     const tag=rule?.selector.match(/(?:^|\s)\.([\w-]+)$/)?.[1];
     if(!rule||!tag||!frame.node.tags?.includes(tag)||[...frames.values()].some(f=>f!==frame&&f.node.tags?.includes(tag)))
       throw new Error("Die Regel "+source.id+" ist geteilt oder extern. Bitte die Stilregel direkt bearbeiten.");
     const prev=rule.properties[propName];
     if(prev&&typeof prev==="object"&&("$token" in prev||"$state" in prev))throw new Error("Den gebundenen Wert unter Variablen anpassen.");
     let edit=edits.get(rule);
     if(!edit){
       edit=structuredClone(rule);edits.set(rule,edit);
       out.push({op:"rule",sheet:source.sheet,value:edit});
     }
     const value=op[key];
     edit.properties[propName]=Array.isArray(value)?typed("UDim2",value.length===2?[0,value[0],0,value[1]]:value):value;
     delete rest[key];
   }
   if(Object.keys(rest).length>2)out.push(rest);
 }
 return out;
}
export function axisSnap(start:number,len:number,targets:number[],max:number){
 let shift=max+1,guide:number|undefined;
 for(const target of targets)for(const edge of [start,start+len/2,start+len]){
   const d=target-edge;
   if(Math.abs(d)<Math.abs(shift)&&Math.abs(d)<=max){shift=d;guide=target;}
 }
 return {delta:guide===undefined?0:shift,guide};
}
export function resized(b:Box,edge:string,dx:number,dy:number,ratio:boolean):Box {
 let w=Math.max(1,b.w+(edge.includes("w")?-dx:edge.includes("e")?dx:0));
 let h=Math.max(1,b.h+(edge.includes("n")?-dy:edge.includes("s")?dy:0));
 if(ratio&&b.h&&b.w){
   if(Math.abs(w-b.w)>Math.abs(h-b.h))h=Math.max(1,w*b.h/b.w);
   else w=Math.max(1,h*b.w/b.h);
 }
 return {x:b.x+(edge.includes("w")?b.w-w:0),y:b.y+(edge.includes("n")?b.h-h:0),w,h};
}
export function createShape(tool:keyof typeof shapes,parent:string,r:Box):Op {
 const base:Op={op:"create",type:tool==="line"?"rectangle":tool,id:uid(tool),name:shapes[tool],parent,
   position:[Math.round(r.x),Math.round(r.y)],size:[Math.max(1,Math.round(r.w)),Math.max(1,Math.round(r.h))]};
 if(tool==="text")return {...base,text:"Dein Text",ink:"#232238",fontSize:Math.min(32,Math.max(12,Math.round(r.h*.62))),weight:"Bold",align:"Left"};
 if(tool==="button")return {...base,text:"Weiter",ink:"#FFFFFF",fontSize:18,weight:"Bold",radius:14,fill:"#6755D9"};
 if(tool==="frame")return {...base,fill:"#FFFFFF",clip:true};
 return {...base,fill:tool==="line"?"#454252":"#C4BEF9"};
}
export function paintOp(n:RuiNode,value:Gradient|string|null):Op {
 return {op:"edit",id:n.id,...(typeof value==="object"&&value?{gradient:value}:{gradient:null,fill:value})};
}
export function simulate(source:RuiDoc,ops:Op[]):RuiDoc {
 if(!ops.length)return source;
 const doc=structuredClone(source);
 for(const a of ops){
   if(!a.id)continue;
   const n=findNode(doc,a.id);
   if(!n)continue;
   const p=n.properties??={};
   if(a.op==="paintStack"){
     const ext=(doc.extensions??={}) as Record<string,Data>;
     const data=ext["swissui.canvas"]??={};
     const stacks=data.stacks??={};
     const stack=stacks[n.id]??={};
     for(const k of ["fills","effects","mask","opacity","blend","adjustments"])if(k in a){
       if(a[k]==null)delete stack[k];else stack[k]=a[k];
     }
     continue;
   }
   if(a.op==="vector"){
     const ext=(doc.extensions??={}) as Record<string,Data>;
     const data=ext["swissui.canvas"]??={};
     (data.vectors??={})[a.id]=a.scene;
     continue;
   }
   if(a.op==="move"){
     const v=prop(n,"Position",[0,0,0,0]);
     p.Position=typed("UDim2",[v[0],v[1]+Number(a.dx??0),v[2],v[3]+Number(a.dy??0)]);
   }
   if(a.op!=="edit")continue;
   if("position" in a)p.Position=typed("UDim2",a.position);
   if("size" in a)p.Size=typed("UDim2",a.size);
   if("rotation" in a)p.Rotation=a.rotation;
   if("text" in a)p.Text=a.text;
   if("fill" in a){
     p.BackgroundTransparency=a.fill===null?1:0;
     if(a.fill)p.BackgroundColor3=typed("Color3",a.fill);
   }
   if("gradient" in a) {
     const ext=(doc.extensions??={}) as Record<string,Data>;
     const data=ext["swissui.canvas"]??={};
     const paints=data.paints??={};
     n.children=n.children?.filter(v=>v.className!=="UIGradient")??[];
     if(a.gradient){
       if(!paints[n.id])p.BackgroundTransparency=0;
       paints[n.id]=a.gradient as Gradient;
       p.BackgroundColor3=typed("Color3","#FFFFFF");
       n.children.push({id:n.id+"-gradient",className:"UIGradient",name:"Farbverlauf",properties:{}});
     }else delete paints[n.id];
   }
 }
 return doc;
}
