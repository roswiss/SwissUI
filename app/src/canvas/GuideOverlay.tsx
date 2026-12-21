import {isActive,newLine,track,type Axis,type DraftGuide,type LayoutGrid,type Plane} from "./guideLayout";
import type {Camera} from "./Stage";
import "./canvasGuides.css";

export const rulerWidth=21;
function Grid({g,plane,z}:{g:LayoutGrid;plane:Plane;z:number}){
 const {scale,box}=plane,s=scale*z,rows=g.type==="rows",offset=g.margin*s;
 const t=track(g,(rows?box.h:box.w)/scale,s);
 if(!isActive(g)||!t||g.type==="grid"&&offset*2>=Math.min(box.w,box.h)*z)return null;
 const ink={opacity:g.opacity,color:g.color};
 if(g.type==="grid"){
   return <div className="cv-grid-mesh" style={{...ink,inset:offset,backgroundSize:t.pitch*s+"px "+t.pitch*s+"px"}}/>;
 }
 // Stretch tracks adapt to frame size while preserving fixed margins and gutters.
 return <div className="cv-grid-bands" data-tracks={g.type} style={{...ink,
   ...(rows?{top:offset,bottom:offset}:{left:offset,right:offset}),
   backgroundImage:"repeating-linear-gradient(to "+(rows?"bottom":"right")+",currentColor 0 "+t.span*s+"px,transparent "+t.span*s+"px "+t.pitch*s+"px)"}}/>;
}
function Ruler({axis,extent,origin,scale,owner}:{axis:Axis;extent:number;origin:number;scale:number;owner:string}){
 // A left ruler creates vertical lines. Its marks measure the Y coordinate.
 const left=axis==="x",unit=Math.pow(10,Math.floor(Math.log10(60/scale)));
 const major=unit*([1,2,5,10].find(n=>n*unit*scale>=60)??10);
 const start=Math.floor(-origin/(major*scale)),end=Math.ceil((extent-origin)/(major*scale));
 const ticks=[];
 for(let i=start;i<=end;i++){
   const at=major*i,pos=origin+at*scale;
   ticks.push(<span key={i} style={left?{top:pos}:{left:pos}}>{at}</span>);
 }
 const title=left?"Vertikale Hilfslinie herausziehen":"Horizontale Hilfslinie herausziehen";
 const tick=major*scale/5+"px";
 return <div title={title} className={"cv-guide-ruler "+(left?"left":"top")} data-guide-axis={axis} data-guide-owner={owner}
   style={{backgroundSize:left?"4px "+tick:tick+" 4px",backgroundPosition:left?"right "+origin+"px":origin+"px bottom"}}>{ticks}</div>;
}
type Props={planes:Plane[];owner:string;draft?:DraftGuide;rulers:boolean;edit:boolean;view:Camera;size:{w:number;h:number}};
export default function GuideOverlay({planes,owner,draft,rulers,edit,view:{x,y,z},size}:Props){
 const active=planes.find(p=>p.id===owner),local=active&&!active.angle?active:undefined;
 const scale=(local?.scale||1)*z;
 return <>
   {planes.map(plane=>{
     const {box:b,scale,settings,id}=plane;
     const moving=draft?.owner===id?draft:undefined;
     if(settings.visible===false&&!moving)return null;
     const lines=[...(settings.lines||[])];
     if(moving&&!moving.remove){
       if(moving.index<0)lines.push(newLine(moving.axis,moving.at));
       else lines[moving.index]={...lines[moving.index],at:moving.at};
     }
     if(!lines.length&&!settings.grids?.length)return null;
     return <div className="cv-guide-layer" key={id} data-guide-plane={id}
         style={{left:x+b.x*z,top:y+b.y*z,width:b.w*z,height:b.h*z,transform:"rotate("+plane.angle+"deg)"}}>
       {settings.grids?.map((g,i)=><Grid g={g} plane={plane} z={z} key={i}/>)}
       {lines.map((line,i)=>{
         const vertical=line.axis==="x",at=line.at*scale*z;
         if(!isActive(line)||at<0||at>(vertical?b.w:b.h)*z||moving?.remove&&moving.index===i)return null;
         return <div key={i} data-guide-axis={line.axis} data-guide-index={i} data-guide-owner={id}
             className={"cv-permanent-guide"+(edit&&!plane.locked?" interactive":"")}
             title={line.axis.toUpperCase()+" "+line.at+" px · Zum Entfernen ins Lineal ziehen"}
             style={{color:line.color,opacity:line.opacity,...(vertical?{left:at}:{top:at})}}/>;
       })}
     </div>;
   })}
   {rulers&&<>
     <Ruler axis="x" origin={y+(local?.box.y||0)*z} extent={size.h} scale={scale} owner={owner}/>
     <Ruler axis="y" origin={x+(local?.box.x||0)*z} extent={size.w} scale={scale} owner={owner}/>
     <div className="cv-guide-unit" title="Local selection pixels">px</div>
   </>}
   {draft&&<output className="cv-guide-badge" style={{left:Math.min(size.w-110,draft.pointer.x+14),top:Math.max(24,draft.pointer.y-29)}}>
     {draft.remove?"Remove":draft.axis.toUpperCase()+" "+draft.at+" px"}
   </output>}
 </>;
}
