import {bounds,round,uid,type Op,type Point,type Box} from "./model.ts";
export const vectorNames={pen:"Pfad",pencil:"Freihand",star:"Stern",polygon:"Vieleck"};
type Shape=keyof typeof vectorNames;
export function linkPoints(points:Point[],closed=false) {
  return points.map(({x,y},i)=>(i?"L ":"M ")+round(x)+" "+round(y)).join(" ")+(closed?" Z":"");
}
// Keep corners while reducing an arbitrary number of pointer samples to editable vertices.
export function simplify(points:Point[],epsilon:number){
 if(points.length<=2)return points;
 const keep=new Set([0,points.length-1]),segments=[[0,points.length-1]];
 while(segments.length&&keep.size<500){
   const [l,r]=segments.pop()!;
   const a=points[l],b=points[r],dx=b.x-a.x,dy=b.y-a.y,dist=dx*dx+dy*dy;
   let max=epsilon,index=-1;
   for(let j=l+1;j<r;j++){
     const x=points[j].x-a.x,y=points[j].y-a.y;
     const t=dist?Math.max(0,Math.min(1,(x*dx+y*dy)/dist)):0;
     const d=Math.hypot(x-t*dx,y-t*dy);
     if(d>max){max=d;index=j;}
   }
   if(index>0){keep.add(index);segments.push([l,index],[index,r]);}
 }
 return Array.from(keep).sort((a,b)=>a-b).map(k=>points[k]);
}
export function vectorOps(kind:Shape,parent:string,points:Point[],closed:boolean,offset:Point={x:0,y:0}):Op[]{
 const path=kind==="pen"||kind==="pencil";
 const b=bounds(points.map(p=>({...p,w:0,h:0} as Box)));
 const pad=path?4:0,id=uid(kind),w=Math.max(1,Math.ceil(b.w+2*pad)),h=Math.max(1,Math.ceil(b.h+2*pad));
 const scale=Math.min(3,2048/w,2048/h),width=Math.max(1,Math.round(w*scale)),height=Math.max(1,Math.round(h*scale));
 const layer=path?{type:"path",fill:closed?"#AFA0FF":null,stroke:{color:"#6757E0",width:Math.max(1,4*scale)},
   d:linkPoints(points.map(p=>({x:(p.x-b.x+pad)*scale,y:(p.y-b.y+pad)*scale})),closed)}
   :{type:kind,box:[0,0,width,height],sides:kind==="star"?5:6,fill:"#8067EC"};
 return [{op:"create",type:"image",parent,id,name:vectorNames[kind],
   position:[Math.round(b.x-offset.x-pad),Math.round(b.y-offset.y-pad)],size:[w,h]},
   {op:"vector",id,scene:{width,height,layers:[layer]}}];
}
