import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent } from "react";
import { createPortal } from "react-dom";
import { ArrowDown, ArrowUp, Brush, Circle, Eye, EyeOff, Lasso, Plus, RotateCcw, SlidersHorizontal, SquareDashed, Trash2, X } from "lucide-react";
import type { RuiDoc, RuiNode } from "../lib/rui";
import { clamp, meta, prop, simulate, type Box, type Op } from "./model";
import "./adjustments.css";

const controls = {
  exposure:["Belichtung",-4,4,.05,.5], brightness:["Helligkeit",-100,100,1,10],
  contrast:["Kontrast",-100,100,1,20], saturation:["Sättigung",-100,100,1,20],
  hue:["Farbton",-180,180,1,35], temperature:["Farbtemperatur",-100,100,1,25],
  sharpen:["Scharfzeichnen",0,100,1,30], blur:["Weichzeichnen",0,64,.1,3], threshold:["Schwellenwert",0,255,1,128],
  curves:["Gradationskurven"], levels:["Tonwertkorrektur"], grayscale:["Schwarzweiss"], invert:["Invert"]
} as const;
type Kind = keyof typeof controls;
type Pair = [number,number];
type MaskKind = "rectangle"|"ellipse"|"brush"|"lasso";
type Mask = {type:MaskKind; bounds?:number[]; points?:Pair[]; feather:number; invert:boolean; size?:number};
type Layer = {type:Kind; opacity:number; visible:boolean; selection?:Mask; amount?:number;
  channel?:string; points?:Pair[]; black?:number; white?:number; gamma?:number};
type Props = {node:RuiNode; doc:RuiDoc; box:Box; commit:(ops:Op[])=>void};
const tools = [["rectangle","Rechteck",SquareDashed],["ellipse","Ellipse",Circle],["brush","Pinsel",Brush],["lasso","Lasso",Lasso]] as const;
const make = (type:Kind):Layer => ({type,opacity:1,visible:true,
  ...(type==="curves"?{channel:"rgb",points:[[0,0],[.25,.18],[.75,.83],[1,1]] as Pair[]}:
     type==="levels"?{channel:"rgb",black:8,gamma:1,white:245}:controls[type].length>1?{amount:controls[type][4]}:{})});
const pct = (v:number) => Math.round(v*100);
function position(e:PointerEvent<SVGSVGElement>):Pair {
  const r=e.currentTarget.getBoundingClientRect();
  return [clamp((e.clientX-r.left)/r.width,0,1),clamp((e.clientY-r.top)/r.height,0,1)];
}
function Slider({name,value,min,max,step=1,set}:{name:string;value:number;min:number;max:number;step?:number;set:(v:number)=>void}) {
  return <label className="adj-slider">{name}
    <input type="number" aria-label={name} key={value} defaultValue={value} min={min} max={max} step={step}
      onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur();}}
      onBlur={e=>{const n=e.target.valueAsNumber; if(Number.isFinite(n))set(clamp(n,min,max));else e.target.value=String(value);}}/>
    <input aria-label={name+" einstellen"} type="range" min={min} max={max} step={step} value={value} onChange={e=>set(e.target.valueAsNumber)}/>
  </label>;
}
function Curve({points,set}:{points:Pair[];set:(points:Pair[])=>void}) {
  const active=useRef(-1);
  const target=(x:number,y:number)=>points.findIndex(p=>Math.hypot(x-p[0],y-p[1])<.06);
  function move(e:PointerEvent<SVGSVGElement>) {
    const i=active.current;
    if(i<0||!e.currentTarget.hasPointerCapture(e.pointerId))return;
    const [x,y]=position(e);
    const t=i===0?0:i===points.length-1?1:clamp(x,points[i-1][0]+.001,points[i+1][0]-.001);
    set(points.map((p,j)=>i===j?[t,1-y]:p));
  }
  return <><svg className="adj-curve" viewBox="0 0 240 144" aria-label="Curves" onPointerDown={e=>{
    const [x,y]=position(e);let i=target(x,1-y);
    if(i<0){
      if(points.length>=32||points.some(p=>Math.abs(p[0]-x)<.002))return;
      i=points.findIndex(p=>p[0]>x);
      const next=points.slice();next.splice(i,0,[x,1-y]);set(next);
    }
    active.current=i;e.currentTarget.setPointerCapture(e.pointerId);
  }} onPointerMove={move} onLostPointerCapture={()=>{active.current=-1;}}
    onDoubleClick={e=>{
      const r=e.currentTarget.getBoundingClientRect();
      const i=target((e.clientX-r.left)/r.width,1-(e.clientY-r.top)/r.height);
      if(i>0&&i<points.length-1)set(points.filter((_,j)=>i!==j));
    }}>
    <path d="M0 144L240 0" fill="none" stroke="#636575" strokeDasharray="4 4"/>
    <polyline fill="none" stroke="var(--accent-2)" strokeWidth="2" points={points.map(([x,y])=>[240*x,144*(1-y)].join(",")).join(" ")}/>
    {points.map(([x,y],i)=><circle key={i} cx={240*x} cy={144*(1-y)} r="4" fill="#fff" stroke="#7c55dc"/>)}
  </svg><small>Click or drag to place a point. Double-click to remove it.</small></>;
}

function Preview({doc,node,box,layers,tool,mask,setMask,brush}:{doc:RuiDoc;node:RuiNode;box:Box;layers:Layer[];
  tool?:MaskKind;mask?:Mask;setMask:(m:Mask)=>void;brush:number}) {
  const area=useRef<HTMLDivElement>(null), host=useRef<HTMLDivElement>(null);
  const [scale,zoom]=useState(1);
  const start=useRef<Pair[]>([]);
  const w=Math.max(1,box.w),h=Math.max(1,box.h);
  useLayoutEffect(()=>{
    const ro=new ResizeObserver(([{contentRect:r}])=>zoom(Math.min(r.width/w,r.height/h,6)));
    ro.observe(area.current!);return ()=>ro.disconnect();
  },[w,h]);
  useLayoutEffect(()=>{
    const el=host.current!, stage=document.querySelector<HTMLElement>(".cv-host");
    const width=stage?.offsetWidth||1920,height=stage?.offsetHeight||1080;
    Object.assign(el.style,{width:width+"px",height:height+"px"});
    const draft=simulate(doc,[{op:"paintStack",id:node.id,adjustments:layers}]);
    window.RobloxUIRenderer?.render(draft,el,{width,height,manualInput:true,useFontMetrics:true,assetBase:"/rui/asset?file="});
  },[doc,layers,node.id]);
  function trace(e:PointerEvent<SVGSVGElement>) {
    if(!tool||!start.current.length||!e.currentTarget.hasPointerCapture(e.pointerId))return;
    const [x,y]=position(e), [x0,y0]=start.current[0];
    const base={type:tool,invert:mask?.invert??false,feather:mask?.feather??0};
    if(tool==="lasso"||tool==="brush"){
      const pts=start.current;
      if(pts.length<512 && (pts.length===1||Math.hypot(x-pts.at(-1)![0],y-pts.at(-1)![1])>.002))pts.push([x,y]);
      if(tool==="brush"||pts.length>=3)setMask({...base,points:pts.slice(),...(tool==="brush"?{size:brush}:{})});
    } else if(x!==x0 && y!==y0) setMask({...base,bounds:[Math.min(x,x0),Math.min(y,y0),Math.abs(x-x0),Math.abs(y-y0)]});
  }
  const [x,y,b,d]=mask?.bounds??[0,0,0,0];
  const pts=mask?.points?.map(([u,v])=>[u*w,v*h].join(",")).join(" ");
  return <div className="adj-area" ref={area}><div className="adj-window" style={{width:w*scale,height:h*scale}}>
    <div style={{width:w,height:h,transformOrigin:"0 0",transform:"scale("+scale+") rotate("+(-prop(node,"Rotation",0))+"deg)",position:"absolute",
      left:0,top:0,...(prop(node,"Rotation",0)?{transformOrigin:"50% 50%",left:(scale-1)*w/2,top:(scale-1)*h/2}:{})}}>
      <div ref={host} style={{position:"absolute",left:-box.x,top:-box.y,pointerEvents:"none"}}/>
    </div>
    {tool&&<svg className="adj-selection" viewBox={`0 0 ${w} ${h}`} onPointerDown={e=>{
      if(!e.isPrimary||e.button!==0)return;
      e.currentTarget.setPointerCapture(e.pointerId);start.current=[position(e)];
      if(tool==="brush")setMask({type:tool,invert:mask?.invert??false,feather:mask?.feather??0,points:start.current.slice(),size:brush});
    }} onPointerMove={trace} onLostPointerCapture={()=>{start.current=[];}}>
      <g fill="none" stroke="white" strokeWidth={1.5/scale} strokeDasharray={4/scale} style={{filter:"drop-shadow(0 0 1px black)"}}>
        {mask?.type==="rectangle"&&<rect x={x*w} y={y*h} width={b*w} height={d*h}/>}
        {mask?.type==="ellipse"&&<ellipse cx={(x+b/2)*w} cy={(y+d/2)*h} rx={b*w/2} ry={d*h/2}/>}
        {mask?.type==="lasso"&&<polygon points={pts}/>}
        {mask?.type==="brush"&&<polyline points={pts} strokeWidth={brush*Math.min(w,h)} strokeLinecap="round" strokeLinejoin="round" opacity=".14" strokeDasharray="none"/>}
      </g>
    </svg>}
  </div></div>;
}
const empty:Layer[]=[];
function Editor({node,doc,box,commit,close,initial}:Props & {close:()=>void;initial:Layer[]}) {
  const dialog=useRef<HTMLDialogElement>(null);
  const [layers,update]=useState(initial),[index,select]=useState(Math.max(0,initial.length-1));
  const [kind,choose]=useState<Kind>("curves"),[before,compare]=useState(false);
  const [tool,setTool]=useState<MaskKind>(),[size,setSize]=useState(.15);
  const layer=layers[index],mask=layer?.selection;
  const brush=mask?.size??size;
  const controlsForLayer=layer&&controls[layer.type];
  const [original]=useState(()=>JSON.stringify(initial));
  const conflict=original!==JSON.stringify(initial);
  const dirty=original!==JSON.stringify(layers);
  useEffect(()=>{const d=dialog.current!;d.showModal();return ()=>d.close();},[]);
  function patch(fields:Partial<Layer>){
    update(layers.map((a,i)=>i===index?{...a,...fields}:a));compare(false);
  }
  function move(delta:number){
    const next=layers.slice(); next.splice(index+delta,0,...next.splice(index,1));update(next);select(index+delta);
  }
  function focus(i:number){select(i);setTool(undefined);compare(false);}
  return <dialog ref={dialog} className="sui-adj" aria-label="Adjustments" onCancel={close} onKeyDown={e=>e.stopPropagation()}
    onPaste={e=>e.stopPropagation()}>
    <header><SlidersHorizontal size={18}/><strong>Adjustments</strong><span>{node.name}</span>
      <button aria-label="Close" onClick={close}><X size={17}/></button></header>
    <div className="adj-body">
      <div className="adj-preview">
        <div className="adj-row">
          {tools.map(([key,title,Icon])=><button title={title} aria-label={title} key={key} aria-pressed={tool===key}
            disabled={!layer} onClick={()=>{setTool(tool===key?undefined:key);compare(false);}}><Icon size={16}/></button>)}
          <button className="adj-compare" aria-pressed={before} onClick={()=>compare(!before)}>{before?"Korrekturen anzeigen":"Original anzeigen"}</button>
        </div>
        <Preview {...{doc,node,box,brush,mask}} layers={before?empty:layers} tool={before?undefined:tool} setMask={selection=>patch({selection})}/>
        <div className="adj-caption">{before?"Original ohne Korrekturen":tool?"In der Vorschau ziehen, um die Auswahl zu ersetzen.":mask?"Auswahl aktiv · Werkzeug wählen, um die Kontur anzuzeigen.":"Korrekturen auf der gesamten Ebene"}
          <span>{Math.round(box.w)} × {Math.round(box.h)}</span></div>
      </div>
      <aside>
        <div className="adj-row"><select value={kind} aria-label="Select adjustment" onChange={e=>choose(e.target.value as Kind)}>
          {(Object.keys(controls) as Kind[]).map(k=><option value={k} key={k}>{controls[k][0]}</option>)}
        </select><button className="adj-primary" aria-label="Add adjustment layer" disabled={layers.length>=12} onClick={()=>{
          update([...layers,make(kind)]);focus(layers.length);
        }}><Plus size={17}/></button></div>
        <div className="adj-stack">
          {!layers.length&&<small>Choose an adjustment and press +. The original stays intact.</small>}
          {layers.map((l,i)=><div key={i} className="adj-row" data-selected={index===i}>
            <button title={l.visible?"Hide":"Show"} onClick={()=>{update(layers.map((a,j)=>i===j?{...l,visible:!l.visible}:a));compare(false);}}>
              {l.visible?<Eye size={15}/>:<EyeOff size={15}/>}</button>
            <button onClick={()=>focus(i)}>{controls[l.type][0]}{l.selection?" ◩":""}<small>{pct(l.opacity)} %</small></button>
          </div>)}
        </div>
        {layer&&<>
          <div className="adj-row adj-order">
            <button title="Apply earlier" disabled={!index} onClick={()=>move(-1)}><ArrowUp size={15}/></button>
            <button title="Apply later" disabled={index===layers.length-1} onClick={()=>move(1)}><ArrowDown size={15}/></button>
            <button title="Reset values" onClick={()=>patch({...make(layer.type),selection:mask})}><RotateCcw size={15}/></button>
            <button title="Delete adjustment" onClick={()=>{update(layers.filter((_,i)=>i!==index));focus(Math.max(0,index-1));}}><Trash2 size={15}/></button>
          </div>
          <section>
            <Slider name="Deckkraft %" min={0} max={100} value={pct(layer.opacity)} set={v=>patch({opacity:v/100})}/>
            {controlsForLayer.length===5&&<Slider name={controlsForLayer[0]} min={controlsForLayer[1]} max={controlsForLayer[2]} step={controlsForLayer[3]}
              value={layer.amount!} set={amount=>patch({amount})}/>}
            {layer.channel&&<select aria-label="Channel" value={layer.channel} onChange={e=>patch({channel:e.target.value})}>
              <option value="rgb">RGB</option><option value="red">Red</option><option value="green">Green</option><option value="blue">Blue</option>
            </select>}
            {layer.type==="curves"&&<Curve points={layer.points!} set={points=>patch({points})}/>}
            {layer.type==="levels"&&<>
              <Slider name="Schwarzpunkt" min={0} max={layer.white!-1} value={layer.black!} set={black=>patch({black})}/>
              <Slider name="Gamma" min={.1} max={4} step={.01} value={layer.gamma!} set={gamma=>patch({gamma})}/>
              <Slider name="Weisspunkt" min={layer.black!+1} max={255} value={layer.white!} set={white=>patch({white})}/>
            </>}
          </section>
          {(mask||tool==="brush")&&<section>
            <strong>Selection</strong>
            {tool==="brush"&&<Slider name="Pinselgrösse %" value={pct(brush)} min={1} max={200} set={v=>{
              setSize(v/100);if(mask?.type==="brush")patch({selection:{...mask,size:v/100}});
            }}/>}
            {mask&&<>
              <Slider name="Weiche Kante (px)" value={mask.feather} min={0} max={128} step={.5} set={feather=>patch({selection:{...mask,feather}})}/>
              <div className="adj-row"><button aria-pressed={mask.invert} onClick={()=>patch({selection:{...mask,invert:!mask.invert}})}>Invert</button>
                <button onClick={()=>{patch({selection:undefined});setTool(undefined);}}>Clear</button></div>
            </>}
          </section>}
        </>}
      </aside>
    </div>
    <footer>{conflict?<small role="alert">Adjustments changed elsewhere. Reopen the panel.</small>:
      <small>Canvas and PNG show the adjustments. Roblox uses the base appearance.</small>}
      <button onClick={close}>Cancel</button><button className="adj-primary" disabled={!dirty||conflict} onClick={()=>{
        commit([{op:"paintStack",id:node.id,adjustments:layers}]);close();
      }}>Apply</button></footer>
  </dialog>;
}
export default function Adjustments(props:Props) {
  const [open,setOpen]=useState(false);
  const layers=(meta(props.doc).stacks?.[props.node.id]?.adjustments??empty) as Layer[];
  return <div className="cv-extra"><button className="adj-open" onClick={()=>setOpen(true)} title="Adjustments">
    <SlidersHorizontal size={15}/>Adjustments<span>{layers.length||"+"}</span></button>
    {open&&createPortal(<Editor {...props} initial={layers} close={()=>setOpen(false)}/>,document.body)}
  </div>;
}
