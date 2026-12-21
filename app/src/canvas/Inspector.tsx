import {useState, type ReactNode} from "react";
import {AlignStartVertical,AlignEndVertical,AlignCenterVertical,AlignStartHorizontal,AlignEndHorizontal,AlignCenterHorizontal, AlignHorizontalDistributeCenter, AlignVerticalDistributeCenter, Group, Ungroup,CopyPlus,Trash2,Lock,Blend,Eye,EyeOff,ChevronDown} from "lucide-react";
import {type RuiDoc,type RuiNode,findNode,rootsOf} from "../lib/rui";
import {auto,existingPaint,modifier,paintOp,prop,round,moveOp,resizeOp,surface,type Op,type Frame,type Box,type Tool} from "./model";
import StudioFx from "./StudioFx";
import type {Workspace} from "./useWorkspace";
import PaintEditor from "./PaintEditor";
import DesignExtras from "./DesignExtras";
import Prototype from "./Prototype";
import VectorEditor from "./VectorEditor";
import PaintStack from "./PaintStack";
import Adjustments from "./Adjustments";
import RichText from "./RichText";
import {guideSettings,newGrid,newLine,track,type LayoutGrid,type GuideLine,type GuideSettings} from "./guideLayout";
import "./canvasGuides.css";

export function Field({name,value,set,num=false,min,max,suffix="",hint,disabled=false}:{name:string;value:number|string;set:(v:any)=>void;num?:boolean;min?:number;max?:number;suffix?:string;hint?:string;disabled?:boolean}){
 const [draft,write]=useState<string|null>(null);
 return <label className="cv-field" title={hint||name}><span>{name}</span>
   <input type={num?"number":"text"} step={num?"any":undefined} min={min} max={max} aria-label={hint||name} disabled={disabled}
    value={draft??value} onChange={e=>write(e.target.value)}
    onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur();if(e.key==="Escape"){e.currentTarget.dataset.skip="yes";e.currentTarget.blur();}}}
    onBlur={e=>{
      if(draft?.trim()&&!e.target.dataset.skip){
        const v=num?Math.max(min??-1000000,Math.min(max??1000000,+draft)):draft;
        if(v!==value&&(!num||Number.isFinite(v)))set(v);
      }
      delete e.target.dataset.skip;write(null);
    }}/>{suffix&&<span>{suffix}</span>}</label>;
}
export function Section({title,children,right}:{title:string;children:ReactNode;right?:ReactNode}){
 return <section className="cv-section"><div className="cv-section-title">{title}{right}</div>{children}</section>;
}
function GuideControls({doc,id,box,disabled,commit}:{doc:RuiDoc;id:string;box?:Box;disabled:boolean;commit:(ops:Op[])=>void}){
 const {grids=[],lines=[],visible=true,rulers=false}=guideSettings(doc,id);
 const [type,choose]=useState<LayoutGrid["type"]>("columns");
 const save=(patch:GuideSettings)=>commit([{op:"guides",id,...patch}]);
 const width=(box?.w??0)/(box?.scale||1),height=(box?.h??0)/(box?.scale||1);
 function addGrid(){
   const grid=newGrid(type);
   if(grid.type!=="grid"&&box){
     grid.gutter=Math.min(grid.gutter,Math.floor((type==="columns"?width:height)/(grid.count*2)));
   }
   save({grids:[...grids,grid],visible:true});
 }
 const ink=(item:GuideLine|LayoutGrid,label:string,patch:(v:Partial<GuideLine|LayoutGrid>)=>void,remove:()=>void)=>
   <div className="cv-guide-ink">
     <input type="color" key={item.color} title={"Farbe · "+label} aria-label={"Farbe · "+label}
       defaultValue={item.color} onBlur={e=>{if(e.target.value.toUpperCase()!==item.color.toUpperCase())patch({color:e.target.value});}}/>
     <Field name="◐" num min={0} max={100} suffix="%" hint={"Deckkraft · "+label} value={round(item.opacity*100)} set={v=>patch({opacity:v/100})}/>
     <button title={"Sichtbarkeit · "+label} aria-pressed={item.visible} onClick={()=>patch({visible:!item.visible})}>{item.visible?<Eye/>:<EyeOff/>}</button>
     <button title={"Entfernen · "+label} onClick={remove}><Trash2/></button>
   </div>;
 return <details className="cv-section cv-guide-controls">
   <summary><ChevronDown/>Grid and guides <small>{grids.length+lines.length||""}</small></summary>
   <fieldset disabled={disabled}>
     <label className="cv-switch"><input type="checkbox" checked={rulers} onChange={()=>save({rulers:!rulers})}/>Layer rulers</label>
     <label className="cv-switch"><input type="checkbox" checked={visible} onChange={()=>save({visible:!visible})}/>Show grid and guides</label>
     <div className="cv-guide-add">
       <select className="cv-select" aria-label="Grid type" value={type} onChange={e=>choose(e.target.value as LayoutGrid["type"])}>
         <option value="grid">Square grid</option><option value="columns">Columns</option><option value="rows">Rows</option>
       </select>
       <button disabled={grids.length>=16} onClick={addGrid}>+ Grid</button>
     </div>
     {grids.map((g,i)=>{
       const label=(g.type==="grid"?"Quadratraster":g.type==="rows"?"Reihen":"Spalten")+" "+(i+1);
       const patch=(v:Partial<LayoutGrid>)=>save({grids:grids.map((row,k)=>k===i?{...row,...v} as LayoutGrid:row)});
       const valid=track(g,g.type==="rows"?height:g.type==="grid"?Math.min(width,height):width,1);
       return <div className="cv-guide-item" key={i+g.type}>
         <strong>{label}</strong>
         <div className="cv-two">
           {g.type==="grid"?<Field name="Grösse" hint={"Grösse · "+label} num min={1} max={16384} value={g.size} set={size=>patch({size})}/>:
             <Field name="Anzahl" hint={"Anzahl · "+label} num min={1} max={128} value={g.count} set={v=>patch({count:Math.round(v)})}/>}
           <Field name="Rand" hint={"Rand · "+label} num min={0} max={16384} value={g.margin} set={margin=>patch({margin})}/>
           {g.type!=="grid"&&<Field name="Steg" hint={"Steg · "+label} num min={0} max={16384} value={g.gutter} set={gutter=>patch({gutter})}/>}
           {g.type!=="grid"&&valid&&<small>{round(valid.span)} px je {g.type==="rows"?"Reihe":"Spalte"}</small>}
         </div>
         {box&&!valid&&<p className="cv-hint">Reduce the margin, count or gutter to fit.</p>}
         {ink(g,label,patch,()=>save({grids:grids.filter((_,k)=>k!==i)}))}
       </div>;
     })}
     <div className="cv-guide-add">
       {(["x","y"] as const).map(axis=><button key={axis} disabled={lines.length>=256}
         onClick={()=>save({lines:[...lines,newLine(axis,round((axis==="x"?width:height)/2))],visible:true})}>
         + {axis==="x"?"Vertikal":"Horizontal"}</button>)}
     </div>
     {lines.map((line,i)=>{
       const label="Guide "+(i+1);
       const patch=(v:Partial<GuideLine>)=>save({lines:lines.map((row,k)=>k===i?{...row,...v}:row)});
       const outside=line.at<0||line.at>(line.axis==="x"?width:height);
       return <div key={i+line.axis} className="cv-guide-item">
         <Field name={label+" · "+line.axis.toUpperCase()} suffix="px" num value={line.at} set={at=>patch({at})}/>
         {box&&outside&&<p className="cv-hint">Outside this layer</p>}
         {ink(line,label,patch,()=>save({lines:lines.filter((_,k)=>k!==i)}))}
       </div>;
     })}
     <p className="cv-hint">Drag guides out from a ruler and back to remove. Hold Alt to suspend snapping.</p>
   </fieldset>
 </details>;
}
type Props = {
 ws?:Workspace;
 stopIndex:number;pickStop:(i:number)=>void;
 doc:RuiDoc;raw:RuiDoc;ids:string[];frames:Map<string,Frame>;boxes:Map<string,Box>;edit:boolean;tool:Tool;setTool:(t:Tool)=>void;
 commit:(a:Op[])=>void;preview:(a:Op[])=>void;play:()=>void;command:(k:string)=>void;w:number;h:number;
 theme?:string;setTheme:(t:string)=>void;tab:string;setTab:(s:string)=>void;grid:boolean;dark:boolean;snap:boolean;toggle:(key:string)=>void;
};
const aligns=[["left","Links",AlignStartVertical],["centerX","Horizontal zentrieren",AlignCenterVertical],
 ["right","Rechts",AlignEndVertical],["top","Oben",AlignStartHorizontal],["centerY","Vertikal zentrieren",AlignCenterHorizontal],["bottom","Unten",AlignEndHorizontal]] as const;

export default function Inspector(p:Props) {
 const {doc,raw,ids,frames,boxes,edit,commit,tab,setTab}=p;
 const f=frames.get(ids[0]),n=f?.node,b=n&&boxes.get(n.id),par=f?.parent&&boxes.get(f.parent.id);
 const isGroup=ids.length>1;
 const screen=n?.className==="ScreenGui"?n:rootsOf(raw)[0];
 const rulerScreen=n?.className==="ScreenGui"?n:rootsOf(raw).at(-1);
 const enabled=screen?.properties?.Enabled as {$state?:string}|undefined;
 const menu=!!enabled?.$state?.match(/^menu[0-9a-f]{12}$/);
 const locked=ids.some(k=>frames.get(k)?.blocked);
 const id=n?.id??"";
 const resolved=findNode(doc,id)??n;
 const paint=resolved?existingPaint(doc,resolved):null;
 const set=(props:Record<string,unknown>)=>commit([{op:"edit",id,...props}]);
 const noDrag=!!auto(f?.parent);
 const hidden=prop(n,"Visible",b?.sources?.Visible?.value)===false;
 const instance=n&&"component" in n;
 const text=n?.className.startsWith("Text");
 const color=prop(resolved,"BackgroundColor3","#FFFFFF");
 const fill=prop(resolved,"BackgroundTransparency",0)===1||typeof color!=="string"?null:color;
 const rad=prop(modifier(resolved,"UICorner"),"CornerRadius",[0,0]);
 const trans=n?.className==="TextLabel"?"TextTransparency":n?.className?.startsWith("Image")?"ImageTransparency":n?.className==="CanvasGroup"?"GroupTransparency":"BackgroundTransparency";
 const face=resolved?.properties?.FontFace as {family?:string;weight?:string}|undefined;
 const weight=face?.weight??"Regular";
 const family=face?.family?.split("/").at(-1)?.split(".")[0]??"GothamSSm";
 function font(w:string,fo:string){set({properties:{FontFace:{$type:"Font",family:"rbxasset://fonts/families/"+fo+".json",weight:w}}});}
 function align(edge:string){
   if(isGroup)commit([{op:"align",ids,edge}]);
   else if(n&&b&&par){
     const dx=edge==="left"?par.x-b.x:edge==="right"?par.x+par.w-b.x-b.w:edge==="centerX"?par.x-b.x+(par.w-b.w)/2:0;
     const dy=edge==="top"?par.y-b.y:edge==="bottom"?par.y+par.h-b.y-b.h:edge==="centerY"?par.y-b.y+(par.h-b.h)/2:0;
     commit([moveOp(n,dx,dy,b,par)]);
   }
 }
 function dimension(k:"w"|"h",v:number){
   if(!b)return;
   commit([resizeOp(n,b,{...b,[k]:Math.round(v)},par)]);
 }
 const boundText=typeof prop(resolved,"Text","")!=="string";
 return <div className="cv-inspector">
   <div className="cv-tabs">{["Design","Prototyp","FX"].map(s=><button key={s} aria-pressed={tab===s} onClick={()=>setTab(s)}>{s}</button>)}</div>
   {tab==="FX"?<StudioFx key={id} doc={raw} node={isGroup?undefined:n} ws={p.ws} canEdit={edit} disabled={!edit||locked} commit={commit}/>:
   tab==="Prototyp"?<div className="cv-extra"><Prototype doc={raw} selected={n} commit={commit} play={p.play}/></div>:
   !n||!f.parent?<><Section title="Canvas">
     <div className="cv-two">
       <Field name="B" num value={p.w} min={1} max={16384} set={v=>commit([{op:"viewport",size:[Math.round(v),p.h]}])} disabled={!edit}/>
       <Field name="H" num value={p.h} min={1} max={16384} set={v=>commit([{op:"viewport",size:[p.w,Math.round(v)]}])} disabled={!edit}/>
     </div>
     <p className="cv-hint">Design size defines the visible frame. You can keep working outside it.</p>
     {screen&&<label className="cv-switch"><input type="checkbox" disabled={!edit||locked||(enabled!==undefined&&!menu)} checked={menu} onChange={e=>commit([{op:"menu",id:screen.id,enabled:e.target.checked}])}/>Full-screen menu</label>}
     <p className="cv-hint">Hide Roblox touch controls when the menu opens.</p>
     {doc.themes?.available&&<select aria-label="Theme" value={p.theme||doc.themes.default} onChange={e=>p.setTheme(e.target.value)}>{doc.themes.available.map(t=><option key={t}>{t}</option>)}</select>}
    </Section><Section title="Workspace">{[["grid","Punktraster",p.grid],["snap","Intelligente Hilfslinien",p.snap],["dark","Dunkle Arbeitsfläche",p.dark]].map(([k,name,checked])=>
       <label key={String(k)} className="cv-switch"><input type="checkbox" checked={!!checked} onChange={()=>p.toggle(String(k))}/>{name}</label>)}</Section>
     {rulerScreen&&<GuideControls doc={raw} id={rulerScreen.id} box={{x:0,y:0,w:p.w,h:p.h}} disabled={!edit||!!frames.get(rulerScreen.id)?.blocked} commit={commit}/>}
     <Section title="Shortcuts"><div className="cv-shortcuts">{[["Verschieben","Leertaste + Ziehen"],["Zoomen","Mausrad"],["Rechteck / Ellipse","R / O"],["Frame / Text","F / T"],["Farbverlauf","G"],["Alles einpassen","⇧ 1"],["Auswahl einpassen","⇧ 2"],["Duplizieren","Strg D"],["Gruppieren","Strg G"],["Panels ausblenden","Tab"]].map(([a,b])=><div key={a}>{a}<kbd>{b}</kbd></div>)}</div></Section></>:
   <div key={id}>
    <div className="cv-titleline">{isGroup?<strong>{ids.length} Ebenen</strong>:<input aria-label="Layer name" key={n.name} defaultValue={n.name} disabled={!edit||locked} onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur();}} onBlur={e=>{if(e.target.value.trim()&&n.name!==e.target.value)set({name:e.target.value.trim()});}}/>}
       <button title="Duplicate · Ctrl D" disabled={!edit} onClick={()=>p.command("duplicate")}><CopyPlus/></button>
       {isGroup?<button title="Group" disabled={locked||!edit} onClick={()=>p.command("group")}><Group/></button>:surface(n)&&<button title="Ungroup" disabled={locked||!edit} onClick={()=>p.command("ungroup")}><Ungroup/></button>}
       <button disabled={locked||!edit} title="Delete" onClick={()=>p.command("delete")}><Trash2/></button>
    </div>
    {locked&&<p className="cv-note"><Lock size={14}/> Unlock in the layer list</p>}
    {instance&&<p className="cv-note">Instance · Inputs under Variables</p>}
    {noDrag&&<p className="cv-note">The parent auto layout sets the position.</p>}
    <fieldset disabled={!edit||locked}>
     <Section title="Position">
       <div className="cv-align">{aligns.map(([k,label,I])=><button key={k} disabled={noDrag||(!isGroup&&(!b||!par))} title={label} onClick={()=>align(k)}><I size={15}/></button>)}
       {isGroup&&(["x","y"] as const).map(axis=><button key={axis} title={"Verteilen "+axis} onClick={()=>commit([{op:"distribute",ids,axis}])}>{axis==="x"?<AlignHorizontalDistributeCenter/>:<AlignVerticalDistributeCenter/>}</button>)}</div>
       {!isGroup&&b&&par&&<div className="cv-two">
         <Field name="X" num disabled={noDrag} value={round(b.x-par.x)} set={v=>commit([moveOp(n,v+par.x-b.x,0,b,par)])}/>
         <Field name="Y" num disabled={noDrag} value={round(b.y-par.y)} set={v=>commit([moveOp(n,0,v+par.y-b.y,b,par)])}/>
         <Field name="B" num min={1} hint="Breite" value={round(b.w)} set={v=>dimension("w",v)}/>
         <Field name="H" num min={1} hint="Höhe" value={round(b.h)} set={v=>dimension("h",v)}/>
       </div>}
       {!isGroup&&!noDrag&&(b?.sources?.Position||b?.sources?.Size)&&<p className="cv-hint">Aktive Layoutregel · {b.sources.Position?.id??b.sources.Size?.id}</p>}
     </Section>
     {!isGroup&&<>
       {surface(n)&&!instance&&<GuideControls doc={raw} id={id} box={b} disabled={!edit||locked} commit={commit}/>}
       <VectorEditor doc={doc} node={n} commit={commit}/>
       <Section title="Appearance" right={<button title="Visibility" onClick={()=>set({visible:hidden})}>{hidden?<EyeOff/>:<Eye/>}</button>}>
         <div className="cv-two">
           <Field num name="∠" hint="Drehung" suffix="°" value={prop(resolved,"Rotation",0)} set={v=>set({rotation:v})}/>
           <Field num name="◐" hint="Deckkraft" suffix="%" min={0} max={100} value={round(100*(1-prop(resolved,trans,0)))} set={v=>set({opacity:v/100})}/>
           <Field num name="Radius" min={0} value={rad[0]&&b?round(Math.min(b.w,b.h)*rad[0]+rad[1]):rad[1]||0} set={v=>set({radius:v})}/>
           <Field num name="Z" hint="Z-Index" value={prop(resolved,"ZIndex",1)} set={v=>set({z:Math.round(v)})}/>
         </div>
         {surface(n)&&<label className="cv-switch"><input type="checkbox" checked={!!prop(n,"ClipsDescendants",false)} onChange={e=>set({clip:e.target.checked})}/>Clip content</label>}
       </Section>
       {text&&<Section title="Text">
        {boundText?<p className="cv-hint">Text controlled by state</p>:<RichText key={n.id} node={n} commit={commit}/>}
        <div className="cv-two">
         <select className="cv-select" aria-label="Font family" value={family} onChange={e=>font(weight,e.target.value)}>{[...new Set([family,"GothamSSm","Montserrat","FredokaOne","SourceSansPro","Roboto"])].map(t=><option key={t}>{t}</option>)}</select>
         <select className="cv-select" aria-label="Font style" value={weight} onChange={e=>font(e.target.value,family)}>{["Light","Regular","Medium","SemiBold","Bold","ExtraBold","Heavy"].map(t=><option key={t}>{t}</option>)}</select>
         <Field name="Grösse" num min={1} max={500} value={prop(resolved,"TextSize",b?.sources?.TextSize?.value??16)} set={v=>set({fontSize:v})}/>
         <select className="cv-select" aria-label="Text alignment" value={prop(resolved,"TextXAlignment","Center")} onChange={e=>set({align:e.target.value})}><option value="Left">Left</option><option value="Center">Center</option><option value="Right">Right</option></select>
        </div>
        <div className="cv-row"><input type="color" title="Text color" key={prop(resolved,"TextColor3","#000000")} defaultValue={prop(resolved,"TextColor3","#000000")} onBlur={e=>{if(e.target.value.toUpperCase()!==String(prop(resolved,"TextColor3","")).toUpperCase())set({ink:e.target.value});}}/>
          <label className="cv-switch"><input type="checkbox" checked={!!prop(n,"TextWrapped",false)} onChange={e=>set({wrap:e.target.checked})}/>Wrap</label></div>
       </Section>}
       <Section title="Fill" right={<button title="Gradient handles · G" aria-pressed={p.tool==="gradient"} onClick={()=>p.setTool(p.tool==="gradient"?"select":"gradient")}><Blend/></button>}>
        <PaintEditor key={id} fill={fill} gradient={paint} selected={p.stopIndex} select={p.pickStop} onChange={(value,final)=>{
          const batch=[paintOp(n,value)];
          if(final){commit(batch);if(!value||typeof value==="string")p.setTool("select");}
          else p.preview(batch);
        }}/>
        {paint?.nativeApproximation&&<p className="cv-hint" title={paint.nativeReasons?.join(" · ")}>Roblox approximates this gradient. PNG preserves the preview.</p>}
       </Section>
       {b&&edit&&!locked&&<Adjustments key={"adj-"+id} node={n} doc={doc} box={b} commit={commit}/>}
       <PaintStack key={id} node={n} doc={raw} commit={commit} preview={p.preview}/>
       <div className="cv-extra"><DesignExtras node={n} doc={raw} commit={commit}/></div>
       <details className="cv-info"><summary><ChevronDown size={14}/> MCP and properties</summary><code>{id}</code><pre>{JSON.stringify(n.properties,null,2)}</pre></details>
     </>}
    </fieldset>
   </div>}
 </div>;
}
