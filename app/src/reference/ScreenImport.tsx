import { useRef, useState, type PointerEvent } from "react";
import { bound } from "./pixels";
import type { Box } from "./layout";
import type { Source } from "./model";
import { targetFor, type Batch, type Candidate } from "./linkScreens";
import { motifName } from "./semantics";
import { limit } from "./detect";
import "./screen-import.css";

function Preview({image,box,label}:{image:Source;box:Box;label:string}) {
  return <svg viewBox={[box.x,box.y,box.w,box.h].join(" ")} width="48" height="48" role="img" aria-label={label}>
    <image href={image.url} width={image.width} height={image.height}/>
  </svg>;
}

type Props={batch:Batch; change:(next:Batch)=>void; cancel:()=>void; accept:()=>void};
export function ScreenImport({batch,change,cancel,accept}:Props) {
  const {screens,start}=batch;
  const [index,select]=useState(start);
  const [focus,highlight]=useState("");
  const current=screens[index], p=current.source;
  const active=current.buttons.find(b=>b.key===focus);
  const [expanded,expand]=useState(false);
  const priority=current.buttons.filter(b=>b.options.length || b.value!=="skip" || b===active);
  const compact=current.buttons.length>14 && priority.length>0 && priority.length<current.buttons.length;
  const visible=compact && !expanded?priority:current.buttons;
  const [draw,drawing]=useState(false);
  const [preview,show]=useState<Box|null>(null);
  const anchor=useRef<{x:number;y:number;pointer:number}|null>(null);
  function point(e:PointerEvent<HTMLDivElement>) {
    const r=e.currentTarget.getBoundingClientRect();
    return {x:Math.max(0,Math.min(p.width,(e.clientX-r.left)*p.width/r.width)),
      y:Math.max(0,Math.min(p.height,(e.clientY-r.top)*p.height/r.height))};
  }
  function rect(e:PointerEvent<HTMLDivElement>) {
    const a=anchor.current;
    if(!a || a.pointer!==e.pointerId) return null;
    const b=point(e);
    return bound({x:Math.min(a.x,b.x),y:Math.min(a.y,b.y),w:Math.abs(a.x-b.x),h:Math.abs(a.y-b.y)},p);
  }
  function resetDrawing() {
    anchor.current=null; show(null); drawing(false);
  }
  function position(b:Box) {
    return {left:b.x/p.width*100+"%",top:b.y/p.height*100+"%",width:b.w/p.width*100+"%",height:b.h/p.height*100+"%"};
  }
  function finish(e:PointerEvent<HTMLDivElement>) {
    const b=rect(e);
    if(!b) return;
    anchor.current=null;show(null);
    if(b.w<4 || b.h<4) return;
    const key=index+"-custom-"+current.buttons.length;
    const button:Candidate={...b,key,name:"Taste "+(current.buttons.length+1),manual:true,value:"action",options:[]};
    edit({buttons:[...current.buttons,button]});
    drawing(false);highlight(key);
    requestAnimationFrame(()=>document.getElementById("target-"+key)?.focus());
  }
  const incoming=new Set([start]);
  for (const i of incoming) for(const b of screens[i].buttons)
    if(/^\d+$/.test(b.value) && screens[Number(b.value)]) incoming.add(Number(b.value));
  const count=screens.reduce((n,s,i)=>n+s.buttons.filter(b=>targetFor(batch,i,b)).length,0);
  const total=screens.reduce((n,s)=>n+s.buttons.filter(b=>b.value!=="skip").length,0);
  const label=(i:number)=>(i+1)+" · "+(screens[i].title || "Menü "+(i+1));
  const target=(b:Candidate)=>b.options.filter(o=>/^\d+$/.test(o.target)).map(o=>label(Number(o.target))).join(" oder ");
  function edit(patch:Partial<typeof current>) {
    change({...batch,screens:screens.map((s,i)=>i===index ? {...s,...patch} : s)});
  }
  function option(button:Candidate,value:string) {
    edit({buttons:current.buttons.map(b=>b===button?{...b,value}:b)});
  }
  function reveal(b:Candidate) {
    highlight(b.key);
    document.getElementById("target-"+b.key)?.focus();
  }
  return <div className="rs-import" role="dialog" aria-modal="true" aria-label="Link menus"
    onKeyDown={e=>{if(e.key==="Escape"){if(draw)resetDrawing();else cancel();}}}>
    <header>
      <button autoFocus onClick={cancel}>Cancel</button>
      <div><strong>Link menus</strong><small>{screens.length} Screenshots · {count} Verknüpfungen</small></div>
      <button className="primary" onClick={accept} disabled={total>limit}>Apply project</button>
    </header>
    <nav aria-label="Screenshots">
      {screens.map((s,i)=>{
        const open=s.buttons.filter(b=>b.options.length && b.value==="skip").length;
        return <button key={i} aria-pressed={index===i} onClick={()=>{resetDrawing();select(i);highlight("");expand(false);}}>
          <img src={s.source.url} alt=""/>
          <span>{label(i)}<small>{i===start?"Startmenü":incoming.has(i)?"Erreichbar":"Kein Weg vom Start"}
            {open ? " · "+open+" prüfen" : ""}</small></span>
        </button>;
      })}
    </nav>
    <main>
      <div className="rs-screen-shot" data-draw={draw} style={{width:"min(100%, "+p.width/p.height*100+"cqh)"}}
        onPointerDown={e=>{
          if(!draw || e.button!==0 || anchor.current) return;
          e.preventDefault();e.currentTarget.setPointerCapture(e.pointerId);
          anchor.current={...point(e),pointer:e.pointerId};
        }}
        onPointerMove={e=>{if(anchor.current)show(rect(e));}} onPointerUp={finish} onPointerCancel={resetDrawing}>
        <img src={p.url} alt={current.title} draggable={false}/>
        {preview && <div className="rs-new-link" style={position(preview)}/>}
        {visible.map((b,n)=><button key={b.key} aria-label={"Ziel für "+b.name} title={b.name}
          data-linked={!!targetFor(batch,index,b)} data-focus={active===b} onClick={()=>reveal(b)}
          style={position(b)}>
          <span>{n+1}</span>
        </button>)}
      </div>
    </main>
    <aside>
      <section>
        <strong>{p.name}</strong>
        <small>{p.width} × {p.height} px · Originalbild im Export enthalten</small>
        <input type="text" aria-label="Menu name" value={current.title} maxLength={64} onChange={e=>edit({title:e.target.value})}/>
        <button aria-pressed={start===index} onClick={()=>change({...batch,start:index})}>
          {start===index?"✓ Startmenü":"Als Startmenü wählen"}</button>
        {current.warning && <small className="rs-amber">{current.warning}</small>}
        {total>limit && <small className="rs-amber">{total} von {limit} Tasten. Unnötige Flächen ignorieren.</small>}
        {compact && <button onClick={()=>{expand(!expanded);highlight("");}}>
          {expanded ? "Auf Vorschläge begrenzen" : "Alle "+current.buttons.length+" Flächen zeigen"}</button>}
        <button aria-pressed={draw} onClick={()=>draw?resetDrawing():drawing(true)}>
          {draw?"Zeichnen beenden":"+ Klickfläche"}</button>
        <small>{draw?"Zieh im Screenshot ein Rechteck über die fehlende Taste. Wähle danach ihr Klickziel.":
          "Grüne Flächen sind verknüpft. Gelbe bleiben ohne Menüwechsel."}</small>
      </section>
      {visible.map((b,n)=>{
        const linked=targetFor(batch,index,b);
        const guess=b.value==="skip" ? b.options[0] : b.options.find(o=>o.target===b.value);
        return <section key={b.key} data-selected={active===b} onFocus={()=>highlight(b.key)} onClick={()=>highlight(b.key)}>
          <strong>{n+1}　{b.name}</strong>
          {(b.icon || b.prediction) && <div className="rs-symbol-pair">
            <Preview image={p} box={b} label="Detected icon"/>
            {guess?.match && <><span title={label(Number(guess.target))}>{linked?"→":"?"}</span><Preview image={screens[Number(guess.target)].source}
              box={guess.match} label="Matching icon on destination page"/></>}
          </div>}
          <select aria-label={"Klickziel "+b.name} id={"target-"+b.key} value={b.value}
            onChange={e=>option(b,e.target.value)}>
            <option value="skip">Ignore</option><option value="action">Custom action</option>
            <option value="back" disabled={index===start}>‹ Back</option>
            <option value="home" disabled={index===start}>Home menu</option>
            {screens.map((_,i)=>i!==index && <option key={i} value={String(i)}>{label(i)}</option>)}
          </select>
          {guess?.semantic && !linked && <small>{guess.reason}</small>}
          {b.prediction && !guess && <small>Mögliches Motiv · {motifName(b.prediction)}</small>}
          <small className={linked?"rs-green":"rs-amber"}>{linked ? guess?.reason ?? "Manuell verknüpft" :
            b.value==="action"?"Klick ohne Menüwechsel":target(b)?"Vorschlag prüfen · "+target(b):"Kein eindeutiges Ziel"}</small>
        </section>;
      })}
      {!current.buttons.length && <section>No buttons detected. The screenshot remains as a menu.</section>}
    </aside>
  </div>;
}
