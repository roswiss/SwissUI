import type {RuiDoc} from "../lib/rui";
import {isShown, meta, prop, type Box, type Frame, type Point} from "./model.ts";

export type Axis="x"|"y";
type Ink={visible:boolean;color:string;opacity:number};
export type LayoutGrid=Ink&{margin:number}&({type:"grid";size:number}|{type:"columns"|"rows";count:number;gutter:number});
export type GuideLine=Ink&{axis:Axis;at:number};
export type GuideSettings={visible?:boolean;rulers?:boolean;lines?:GuideLine[];grids?:LayoutGrid[]};
export type Plane={id:string;settings:GuideSettings;box:Box;angle:number;scale:number;locked:boolean};
export type DraftGuide={owner:string;axis:Axis;at:number;index:number;remove:boolean;pointer:Point};

export const newLine=(axis:Axis,at:number):GuideLine=>({axis,at,color:"#00ABEB",opacity:1,visible:true});
export function newGrid(type:LayoutGrid["type"]):LayoutGrid{
 const base={margin:0,visible:true};
 return type==="grid"?{...base,type,color:"#F87171",opacity:.3,size:8}:
   {...base,type,color:type==="columns"?"#9D87FF":"#24C6AC",opacity:.15,count:type==="columns"?12:6,gutter:16};
}
function guideData(doc:RuiDoc){
 return (meta(doc) as {guides?:Record<string,GuideSettings>}).guides||{};
}
// Ignore malformed rows from manually authored extension data.
export function guideSettings(doc:RuiDoc,id:string):GuideSettings{
 const data=guideData(doc)[id];
 if(!data)return {};
 const ink=(item:Ink)=>item&&/^#[0-9a-f]{6}$/i.test(item.color)&&Number.isFinite(item.opacity);
 const grids=Array.isArray(data.grids)?data.grids.slice(0,16).filter(g=>ink(g)&&Number.isFinite(g.margin)&&
   (g.type==="grid"?g.size>=1&&Number.isFinite(g.size):["rows","columns"].includes(g.type)&&Number.isInteger(g.count)&&g.count>=1&&g.count<=128&&Number.isFinite(g.gutter))):[];
 const lines=Array.isArray(data.lines)?data.lines.slice(0,256).filter(l=>ink(l)&&["x","y"].includes(l.axis)&&Number.isFinite(l.at)):[];
 return {visible:data.visible!==false,rulers:data.rulers===true,grids,lines};
}
export function layoutPlanes(doc:RuiDoc,frames:Map<string,Frame>,boxes:Map<string,Box>,owner:string){
 const result:Plane[]=[];
 for(const id of new Set([...Object.keys(guideData(doc)),owner])){
   const f=frames.get(id),box=boxes.get(id);
   if(!box||box.w<=0||box.h<=0||!f)continue;
   let ancestor:Frame|undefined=f;
   while(ancestor&&isShown(ancestor.node))ancestor=frames.get(ancestor.parent?.id??"");
   if(ancestor||box.sources?.Visible?.value===false&&f.node.properties?.Visible===undefined)continue;
   const settings=guideSettings(doc,id);
   if(settings.visible===false&&id!==owner)continue;
   result.push({id,box,settings,angle:Number(prop(f.node,"Rotation",0))||0,scale:box.scale||1,locked:f.blocked});
 }
 return result;
}
export function stationary(planes:Plane[],frames:Map<string,Frame>,moving:string[]){
 return planes.filter(p=>{
   let f=frames.get(p.id);
   while(f){
     if(moving.includes(f.node.id))return false;
     f=frames.get(f.parent?.id??"");
   }
   return true;
 });
}
export const axisLength=(b:Box,axis:Axis)=>axis==="x"?b.w:b.h;
export const edges=(b:Box,axis:Axis)=>[b[axis],b[axis]+axisLength(b,axis)/2,b[axis]+axisLength(b,axis)];
export const isActive=(item:Ink)=>item.visible!==false&&item.opacity>0;
export function localPoint(p:Plane,q:Point){
 const {box:b,scale}=p,angle=-p.angle*Math.PI/180,dx=q.x-b.x-b.w/2,dy=q.y-b.y-b.h/2;
 return {x:(b.w/2+dx*Math.cos(angle)-dy*Math.sin(angle))/scale,
         y:(b.h/2+dx*Math.sin(angle)+dy*Math.cos(angle))/scale};
}
// Both the overlay and snapping use the same local track and gap dimensions.
export function track(g:LayoutGrid,extent:number,zoom:number){
 const available=extent-g.margin*2;
 if(available<=0)return;
 if(g.type==="grid"){
   // Thin out sub-pixel lines and their snap targets equally at low zoom levels.
   const size=g.size*Math.max(1,Math.ceil(4/(g.size*zoom)));
   return {available,span:0,pitch:size};
 }
 const span=(available-g.gutter*(g.count-1))/g.count;
 if(span>0)return {available,span,pitch:span+g.gutter};
}
export function guideTargets(planes:Plane[],axis:Axis,b:Box,zoom:number,ignore?:{owner:string;index:number}){
 const targets:number[]=[];
 const anchors=edges(b,axis),gap=5/zoom;
 for(const {id,settings,box,scale,angle} of planes){
   if(angle%360||settings.visible===false||box.x>b.x+b.w+gap||box.x+box.w<b.x-gap||box.y>b.y+b.h+gap||box.y+box.h<b.y-gap)continue;
   const extent=axisLength(box,axis)/scale;
   settings.lines?.forEach((l,i)=>{
     if(l.axis===axis&&isActive(l)&&l.at>=0&&l.at<=extent&&!(ignore?.owner===id&&ignore.index===i))
       targets.push(box[axis]+l.at*scale);
   });
   for(const g of settings.grids||[]){
     if(!isActive(g)||g.type==="rows"&&axis==="x"||g.type==="columns"&&axis==="y")continue;
     if(g.type==="grid"){
       const cross=axis==="x"?"y":"x",margin=g.margin*scale;
       if(2*margin>=Math.min(box.w,box.h)||b[cross]+axisLength(b,cross)<box[cross]+margin-gap||
         b[cross]>box[cross]+axisLength(box,cross)-margin+gap)continue;
     }
     const t=track(g,extent,scale*zoom);
     if(!t)continue;
     const {span,pitch,available}=t;
     // Only the closest start and end per anchor can win, even for very dense grids.
     for(const anchor of anchors){
       const relative=(anchor-box[axis])/scale-g.margin;
       for(const offset of span?[0,span]:[0]){
         const last=g.type==="grid"?Math.floor(available/pitch+1e-8):g.count-1;
         const index=Math.max(0,Math.min(last,Math.round((relative-offset)/pitch)));
         targets.push(box[axis]+(g.margin+index*pitch+offset)*scale);
       }
     }
   }
 }
 return targets;
}
