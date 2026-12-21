import {useEffect,useRef,useState} from "react";
import {AudioLines, BarChart3, Box, Check, ChevronDown, CircleDot, Diamond, Gem, Play, Plus, ScanLine, Sparkles, Trash2} from "lucide-react";
import type {RuiDoc,RuiNode} from "../lib/rui";
import {meta,type Op} from "./model";
import {canvasApi,type Workspace} from "./useWorkspace";
import catalog from "./studioFx.json";
import "./studioFx.css";

type Field={label:string;default:unknown;choices?:string[];min?:number;max?:number;step?:number};
type Settings=Record<string,unknown>;
type Props={doc:RuiDoc;node?:RuiNode;ws?:Workspace;disabled:boolean;canEdit:boolean;commit:(ops:Op[])=>void};
type Report={initial:number;recommendedOps:Op[];passes:{shots:{device:string;issues:string[][]}[];warnings:string[];attempts:{better:boolean;fewerIssues:number}[]}[]};
const icons={material:Gem,texture:CircleDot,particles:Sparkles,model:Box,chart:BarChart3,timeline:Diamond,sound:AudioLines};
const names:Record<string,string>={
 glass:"Glas",metal:"Metall",fabric:"Stoff",plastic:"Kunststoff",snow:"Schnee",sparks:"Funken",leaves:"Blätter",glitter:"Glitzer",
 dots:"Punkte",stripes:"Streifen",noise:"Rauschen",grid:"Raster",crosses:"Kreuze",checker:"Schachbrett",
 custom:"Eigenes Modell",avatar:"Avatar",vehicle:"Fahrzeug",item:"Edelstein",bars:"Säulen",line:"Linie",progress:"Fortschritt",ring:"Ring",
 soft:"Sanft",wood:"Holz",arcade:"Arcade",bell:"Glocke"
};

function Critic({ws,canEdit,commit}:Props){
 const [result,set]=useState<Report>(),[error,warn]=useState(""),[busy,wait]=useState(false);
 async function check(){
   if(!ws)return;
   wait(true);warn("");set(undefined);
   try{
     const res=await canvasApi("critic",{id:ws.id,pageId:ws.pageId,revision:ws.revision});
     set((res as unknown as {critic:Report}).critic);
   }catch(e){warn(String(e));}finally{wait(false);}
 }
 const first=result?.passes[0];
 return <section className="fx-critic">
   <strong><ScanLine size={15}/> Design review</strong>
   <small>Check desktop, portrait and landscape views and test fixes on copies.</small>
   <button disabled={busy||!ws} onClick={check}>{busy?"Prüft drei Ansichten …":"Seite prüfen"}</button>
   <div role="status">{error||result&&<>
      <b>{result.initial} Befunde</b>
      {first?.shots.map(s=><details key={s.device}><summary>{s.device} · {s.issues.length}</summary>
        {s.issues.map((issue,i)=><div key={i}>{issue.join(" · ")}</div>)}</details>)}
      {first?.warnings.map((w,i)=><div key={i}>{w}</div>)}
      {result.recommendedOps.length?<button disabled={!canEdit} onClick={()=>commit(result.recommendedOps)}>
        <Check size={13}/> {result.recommendedOps.length} Änderungen übernehmen
      </button>:result.initial>0?<small>No measurable improvement found.</small>:null}
   </>}</div>
 </section>;
}

function Numeric({label,value,min,max,step=1,save}:{label:string;value:number;min?:number;max?:number;step?:number;save:(v:number)=>void}){
 return <label>{label}<input key={value} aria-label={label} type="number" step={step} min={min} max={max} defaultValue={value}
  onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur();}}
  onBlur={e=>{const el=e.currentTarget,v=el.valueAsNumber;if(el.value&&el.validity.valid&&v!==value)save(v);else el.value=String(value);}}/></label>;
}
type Key={ms:number;x?:number;y?:number;scale?:number;rotation?:number;opacity?:number};
function Timeline({id,value,save}:{id:string;value:Settings;save:(patch:Settings)=>void}){
 const frames=value.frames as Key[],curve=value.curve as number[];
 const [selected,select]=useState(0),[time,setTime]=useState(0);
 const index=Math.min(frames.length-1,selected),f=frames[index],end=frames.at(-1)!.ms;
 function seek(ms:number,play=false){
   const host=document.querySelector(".cv-host");
   if(host)window.SwissUIFx?.seek(host,id,ms,play);
   setTime(ms);
 }
 function change(patch:Partial<Key>){save({frames:frames.map((k,i)=>i===index?{...k,...patch}:k)});}
 function add(){
   const ms=time>0&&!frames.some(k=>k.ms===time)?time:end+400;
   if(ms>120000)return;
   const next=[...frames,{...f,ms}].sort((a,b)=>a.ms-b.ms);
   save({frames:next});select(next.findIndex(k=>k.ms===ms));setTime(ms);
 }
 const [x1,y1,x2,y2]=curve;
 return <div className="fx-motion">
   <div className="fx-track">{frames.map((k,i)=><button key={k.ms} aria-label={k.ms+" ms"} aria-pressed={i===index}
    style={{left:k.ms/end*100+"%"}} onClick={()=>{select(i);seek(k.ms);}}/>)}</div>
   <input aria-label="Playback position" type="range" min={0} max={end} value={Math.min(time,end)} onChange={e=>seek(+e.target.value)}/>
   <div className="fx-row">
     <button title="Play" onClick={()=>seek(0,true)}><Play size={12}/> {time} ms</button>
     <button title="Add keyframe" onClick={add} disabled={frames.length>=100}><Plus size={14}/></button>
     <button title="Remove keyframe" disabled={index===0||frames.length===2} onClick={()=>{save({frames:frames.filter((_,i)=>i!==index)});select(index-1);}}><Trash2 size={14}/></button>
   </div>
   <strong>Keyframe {index+1} / {frames.length}</strong>
   <div className="fx-grid">
    {index>0?<Numeric label="ms" value={f.ms} min={frames[index-1].ms+1} max={(frames[index+1]?.ms??120001)-1} save={ms=>change({ms})}/>:<span>0 ms</span>}
    <Numeric label="X" value={f.x??0} min={-16384} max={16384} step={.1} save={x=>change({x})}/>
    <Numeric label="Y" value={f.y??0} min={-16384} max={16384} step={.1} save={y=>change({y})}/>
    <Numeric label="Zoom" value={f.scale??1} min={0} max={20} step={.01} save={scale=>change({scale})}/>
    <Numeric label="Degrees" value={f.rotation??0} min={-3600} max={3600} step={.1} save={rotation=>change({rotation})}/>
    <Numeric label="Alpha" value={f.opacity??1} min={0} max={1} step={.01} save={opacity=>change({opacity})}/>
   </div>
   <strong>Easing</strong>
   <svg viewBox="-6 -30 212 160" aria-label="Bézier curve">
      <path d="M0 100V0H200V100Z M0 100 L200 0" stroke="var(--cv-border)" fill="none"/>
      <path d={`M0 100L${x1*200} ${100-y1*100} M200 0L${x2*200} ${100-y2*100}`} stroke="var(--cv-dim)" fill="none"/>
      <path d={`M0 100 C${x1*200} ${100-y1*100} ${x2*200} ${100-y2*100} 200 0`} stroke="var(--cv-accent)" strokeWidth="3" fill="none"/>
      {[0,2].map(i=><circle key={i} cx={curve[i]*200} cy={100-curve[i+1]*100} r={5} fill="currentColor"/>)}
   </svg>
   <div className="fx-grid">{curve.map((n,i)=><Numeric key={i} label={["X1","Y1","X2","Y2"][i]} min={i%2?-4:0} max={i%2?4:1} step={.01} value={n} save={v=>save({curve:curve.map((x,j)=>i===j?v:x)})}/>)}</div>
 </div>;
}

type ClipReport={name:string;creator:string;plan:string;keyframes:number;animationId?:string;rbxmx:string;filename:string};
function ClipExport({ws,layer,value,save,clipName}:{clipName:string;ws:Workspace;layer:string;value:Settings;save:(patch:Settings)=>void}){
 const [busy,setBusy]=useState(false),[status,message]=useState("");
 const [name,setName]=useState(clipName);
 const [review,setReview]=useState<ClipReport>();
 const [uri,update]=useState(String(value.animationId??""));
 const valid=!uri||/^rbxassetid:\/\/[1-9]\d{0,18}$/.test(uri);
 async function run(operation:"export"|"plan"|"upload"){
   if(busy)return;
   setBusy(true);message("");
   try{
     const res=await canvasApi("animation",{id:ws.id,layer,pageId:ws.pageId,revision:ws.revision,operation,name,clip:Number(value.clip??0),
       ...(operation==="upload"?{confirmUpload:true,plan:review?.plan}:{})}) as unknown as {animation:ClipReport};
     const r=res.animation;
     if(operation==="export"){
       const bytes=Uint8Array.from(atob(r.rbxmx),c=>c.charCodeAt(0));
       const a=document.createElement("a");
       a.href=URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));
       a.download=r.filename;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
       message(r.keyframes+" Keyframes exportiert.");
     }else if(r.animationId){
       setReview(undefined);update(r.animationId);
       message(operation==="plan"?"Vorhandene Animation gefunden.":"Animation veröffentlicht.");
     }else setReview(r);
   }catch(e){message(String(e));setReview(undefined);}finally{setBusy(false);}
 }
 return <div className="fx-publish">
   <strong>Roblox animation</strong>
   <input type="text" aria-label="Animation name" value={name} maxLength={80} disabled={busy}
     onChange={e=>{setReview(undefined);setName(e.target.value);message("");}}/>
   <div className="fx-row"><button disabled={busy} onClick={()=>void run("export")}>Load RBXMX</button>
   <button disabled={busy} onClick={()=>void run("plan")}>Check ID</button></div>
   {review&&<>
     <small>«{review.name}» mit {review.keyframes} Posen dauerhaft als {review.creator} hochladen?</small>
     <div className="fx-row"><button disabled={busy} onClick={()=>void run("upload")}>Publish</button>
       <button disabled={busy} onClick={()=>setReview(undefined)}>Cancel</button></div>
   </>}
   <input type="text" value={uri} disabled={busy} aria-label="Roblox AnimationId" placeholder="rbxassetid://…" aria-invalid={!valid}
     onChange={e=>update(e.target.value.trim())}/>
   <button disabled={busy||!valid||uri===String(value.animationId??"")} onClick={()=>save({animationId:uri})}>
     {uri?(uri===value.animationId?"ID verbunden":"ID mit Clip verbinden"):"Eingebettete Posen nutzen"}</button>
   <small role="status">{busy?"Bitte warten …":status}</small>
 </div>;
}
type Mesh={points:unknown[];faces:unknown[];pbr?:Record<string,{names:string[]}>;texture?:{names:string[]};rig?:{bind?:number[][];bones:string[];clips:{name:string;duration:number}[]}};
const readFile=(file:File)=>new Promise<string>((resolve,reject)=>{
       const reader=new FileReader();
       reader.onload=()=>resolve(String(reader.result).split(",")[1]);
       reader.onerror=()=>reject(new Error("Datei nicht lesbar"));reader.readAsDataURL(file);
     });
const mapNames:Record<string,string>={normal:"Normalen",ao:"Verdeckung",roughness:"Rauheit",metalness:"Metallanteil",emissive:"Leuchtmaske",orm:"ORM-Karte"};
function MapControls({ws,mesh,save}:{ws:Workspace;mesh:Mesh;save:(patch:Settings)=>void}){
 const [busy,setBusy]=useState(false),[status,tell]=useState("");
 const active=useRef(false);
 useEffect(()=>{active.current=true;return ()=>{active.current=false;};},[]);
 async function change(mapRole:string,file:File){
   if(file.size>8*1024*1024){tell("Maximal 8 MiB pro Karte.");return;}
   setBusy(true);tell("");
   try{
     const r=await canvasApi("model",{mapRole,id:ws.id,revision:ws.revision,name:file.name,data:await readFile(file)});
     if(active.current)save({materialMaps:(r as unknown as {materialMaps:Settings}).materialMaps});
   }catch(e){tell(String(e));}finally{setBusy(false);}
 }
 return <details className="fx-maps">
   <summary>PBR-Karten · {Object.keys(mesh.pbr??{}).length} aktiv</summary>
   <small>OpenGL normals and grayscale maps. ORM combines occlusion, roughness and metallic maps.</small>
   {Object.entries(mapNames).map(([k,title])=>{
     const file=mesh.pbr?.[k]?.names[0];
     return <div className="fx-map" key={k}>
       <label><span>{title}{file&&<small title={file}>{file}</small>}</span>
         <span className="fx-map-input">{file?"Ersetzen":"Load"}
           <input type="file" aria-label={title+" laden"} accept=".png,.jpg,.jpeg,.webp" disabled={busy}
             onChange={e=>{const f=e.target.files?.[0];e.target.value="";if(f)void change(k,f);}}/>
         </span>
       </label>
       {file&&<button disabled={busy} aria-label={title+" entfernen"} onClick={()=>save({materialMaps:{[k]:null}})}><Trash2 size={13}/></button>}
     </div>;
   })}
   <small role="status">{busy?"Karte wird geladen …":status}</small>
 </details>;
}
function ModelImport({layer,ws,value,save}:{layer:string;ws?:Workspace;value:Settings;save:(patch:Settings)=>void}){
 const [busy,setBusy]=useState(false),[status,setStatus]=useState("");
 const generation=useRef(0);
 useEffect(()=>()=>{generation.current++;},[]);
 const mesh=value.mesh as Mesh|undefined;
 const rig=mesh?.rig;
 const current=rig?.clips[Number(value.clip??0)];
 const [scrub,setScrub]=useState<number>();
 const applyPose=()=>{
   if(scrub!==undefined){save({startMs:scrub,playing:false});setScrub(undefined);}
 };
 async function load(selected:File[]){
   if(!ws||!selected.length)return;
   const models=selected.filter(f=>!/\.(bin|mtl|png|jpe?g|webp)$/i.test(f.name));
   if(models.length!==1){setStatus("Ein Modell zusammen mit seinen Bildern und Begleitdateien wählen.");return;}
   const file=models[0];
   if(selected.reduce((n,f)=>n+f.size,0)>8*1024*1024){setStatus("Zusammen maximal 8 MiB.");return;}
   const token=++generation.current;
   setBusy(true);setStatus("");
   try{
     const files=await Promise.all(selected.filter(f=>f!==file).map(async f=>({name:f.name,data:await readFile(f)})));
     const images=files.filter(f=>/\.(png|jpe?g|webp)$/i.test(f.name)&&
       !/(?:^|[ ._-])(?:normalgl|normal|nrm|roughness|rough|metallic|metalness|metal|ao|occlusion|emission|emissive|orm)\.[^.]+$/i.test(f.name));
     const r=await canvasApi("model",{id:ws.id,revision:ws.revision,name:file.name,data:await readFile(file),files,
       texture:images.length===1?images[0].name:undefined}) as unknown as
       {model:Settings;stats:{sourceFaces:number;simplified:boolean;missingTextures:string[]}};
     if(token!==generation.current)return;
     if(r.stats.missingTextures.some(t=>!t.startsWith("*"))){setStatus("Farbtextur fehlt. Bitte Modell und Bild gemeinsam auswählen.");return;}
     save(r.model);
     setStatus(r.stats.simplified?"Vereinfacht aus "+r.stats.sourceFaces+" Dreiecken.":"");
   }catch(e){setStatus(String(e));}finally{setBusy(false);}
 }
 return <>
   <label className="fx-import">Modell importieren
     <input type="file" accept=".glb,.gltf,.fbx,.obj,.stl,.ply,.dae,.3ds,.3mf,.off,.x,.blend,.ase,.lwo,.bin,.mtl,.png,.jpg,.jpeg,.webp" multiple disabled={busy||!ws}
       onChange={e=>{const files=Array.from(e.target.files??[]);e.target.value="";void load(files);}}/>
   </label>
   <small>Modell und zugehörige BIN-, MTL- und Bilddateien gemeinsam wählen. Zusammen bis 8 MiB. Karten über _normal, _metalness, _roughness, _ao, _orm und _emissive zuordnen.</small>
   {mesh&&<strong>{mesh.points.length} Punkte · {mesh.faces.length} Dreiecke</strong>}
   {mesh?.texture&&<small>Textur · {mesh.texture.names.join(", ")}</small>}
   {ws&&mesh&&<MapControls ws={ws} mesh={mesh} save={save}/>}
   {rig&&current&&<>
     <strong>{rig.bones.length} Gelenke · {rig.clips.length} Clips</strong>
     <label>Animation<select aria-label="Animation" value={Number(value.clip??0)}
       onChange={e=>save({clip:Number(e.target.value),startMs:0})}>
       {rig.clips.map((c,i)=><option key={i} value={i}>{c.name}</option>)}</select></label>
     <label>Pose · {scrub??Number(value.startMs??0)} ms
       <input aria-label="Pose in milliseconds" type="range" min="0" max={current.duration} value={scrub??Number(value.startMs??0)}
        onPointerDown={e=>e.currentTarget.setPointerCapture(e.pointerId)} onPointerUp={applyPose}
        onPointerCancel={()=>setScrub(undefined)} onKeyUp={applyPose} onBlur={applyPose}
        onChange={e=>setScrub(Number(e.target.value))}/></label>
     {(["playing","loop","speed"] as const).map(k=>{
       const spec=catalog.model.fields[k];
       return k==="speed"?<Numeric key={k} {...spec} value={Number(value[k]??1)} save={v=>save({speed:v})}/>:
         <label key={k}>{spec.label}<input type="checkbox" checked={value[k]!==false} onChange={e=>save({[k]:e.target.checked})}/></label>;
     })}
     {ws&&rig.bind?<ClipExport clipName={current.name} ws={ws} layer={layer} value={value} save={save}/>:<small>Import the model again to export animations.</small>}
   </>}
   <small role="status">{busy?"Modell wird eingelesen …":status}</small>
 </>;
}

function DataInputs({value,save}:{value:Settings;save:(s:Settings)=>void}){
 const [error,warn]=useState("");
 const [numbers,setNumbers]=useState((value.values as number[]).join(", "));
 const [names,setNames]=useState((value.labels as string[]).join(", "));
 function update(){
   const values=numbers.split(",").map(s=>s.trim()?Number(s):NaN);
   const labels=names.trim()?names.split(",").map(s=>s.trim()):[];
   if(values.length>96||values.length<(value.type==="line"?2:1)||values.some(v=>!Number.isFinite(v)||v<0||v>Number(value.max)))return warn("Werte zwischen 0 und Maximum eingeben.");
   if(labels.length&&labels.length!==values.length)return warn("Gleich viele Werte und Namen angeben.");
   warn("");save({values,labels});
 }
 return <><small>Separate values with commas. Bars and rings use the first value.</small>
   <input aria-label="Values" value={numbers} onChange={e=>setNumbers(e.target.value)}/>
   <input aria-label="Labels" placeholder="Labels" value={names} onChange={e=>setNames(e.target.value)}/>
   <button onClick={update}>Update data</button>{error&&<small>{error}</small>}</>;
}

export default function StudioFx(props:Props){
 const {node,ws,doc,disabled,commit}=props,id=node?.id;
 const [open,toggle]=useState("");
 const map=meta(doc).fx?.[id??""]??{};
 return <div className="fx-panel">
   <Critic {...props} key={ws?.revision}/>
   {!node?<p>Select a layer for effects or a ScreenGui for sounds.</p>:<>
    <header><strong>{node.name||node.id}</strong><small>Canvas and Roblox · Play in prototype</small></header>
    {(Object.keys(catalog) as (keyof typeof catalog)[]).map(kind=>{
      if(node.className==="ScreenGui"&&kind!=="sound")return null;
      const {title,fields}=catalog[kind],Icon=icons[kind],value=map[kind];
      const save=(patch:Settings|null)=>commit([{op:"fx",id,kind,value:patch}]);
      return <section key={kind} className={value?"fx-on":""}>
        <div className="fx-row">
          <button aria-expanded={kind===open} disabled={!value&&disabled} onClick={()=>{if(!value)save({});toggle(open===kind&&value?"":kind);}}>
            <Icon size={15}/>{title}{value?<ChevronDown size={14}/>:<Plus size={14}/>}
          </button>
          {value&&<button disabled={disabled} title={title+" entfernen"} onClick={()=>save(null)}><Trash2 size={14}/></button>}
        </div>
        {open===kind&&value&&<fieldset disabled={disabled}>
          {kind==="model"&&<ModelImport layer={node.id} key={JSON.stringify([ws?.id,ws?.revision,id])} ws={ws} value={value} save={save}/>}
          {kind==="timeline"&&<Timeline id={node.id} value={value} save={save}/>}
          {Object.entries(fields).map(([k,s]:[string,Field])=>{
            const v=value[k];
            if(Array.isArray(v)||(kind==="model"&&["animationId","clip","speed","startMs","playing","loop"].includes(k)))return null;
            const update=(next:unknown)=>save({[k]:next});
            if(typeof v==="number")return <Numeric key={k} {...s} value={v} save={update}/>;
            return <label key={k}>{s.label}
             {s.choices?<select aria-label={s.label} value={String(v)} onChange={e=>update(e.target.value)}>{s.choices.filter(a=>a!=="custom"||value.mesh).map(a=><option key={a} value={a}>{names[a]}</option>)}</select>:
              typeof v==="boolean"?<input type="checkbox" checked={v} onChange={e=>update(e.target.checked)}/>:
              <input key={String(v)} type="color" defaultValue={String(v)} onBlur={e=>{if(e.target.value!==String(v).toLowerCase())update(e.target.value);}}/>}
            </label>;
          })}
          {kind==="chart"&&<DataInputs key={JSON.stringify([value.values,value.labels])} value={value} save={save}/>}
          {kind==="sound"&&<div className="fx-row">{["hover","click","menu"].map((k,i)=><button disabled={!value[k]} key={k} onClick={()=>window.SwissUIFx?.sound(value,k)}>{["Hover","Klick","Menü"][i]}</button>)}</div>}
        </fieldset>}
      </section>;
    })}
   </>}
 </div>;
}
