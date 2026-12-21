import { useMemo, useRef, useState } from "react";
import { download } from "../lib/zip";
import { compareViews, guide, guides, prompt, specification, tokens, type Guide } from "./brief";
import { importScene, infer, structuralScore, toScene, type Analysis } from "./scene";
import { isAsset, isText, type Design } from "./layout";
import { decode, png, type Slice, type Source } from "./model";
import { Board } from "./Stage";
import { Artwork } from "./Artwork";

type Run = (title: string, task: () => Promise<void>) => void;

export async function readAnalysis(source: Source, fresh = false, signal?:AbortSignal) {
  const png = await fetch(source.url).then(r => r.blob());
  const encoded = await new Promise<string>((resolve, reject)=>{
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("PNG konnte nicht gelesen werden."));
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.readAsDataURL(png);
  });
  if (encoded.length > 47*1024*1024) throw new Error("PNG ist zu gross für die lokale Analyse. Bitte die Vorlage verkleinern.");
  const response = await fetch("/api/reference/scene", { method:"POST", headers:{"Content-Type":"application/json","X-RUI-Client":"reference"},
    signal,body:JSON.stringify({image:encoded,fresh}) });
  if (!response.headers.get("content-type")?.includes("application/json")) throw new Error("Lokalen SwissUI-Server neu starten.");
  const data: Analysis = await response.json();
  if (!response.ok || data.error) throw new Error(data.error || "Bildanalyse fehlgeschlagen.");
  return data;
}

export async function readStructure(source: Source, fresh = false) {
  const data=await readAnalysis(source,fresh);
  if (data.warning) throw new Error(data.warning);
  return { items:data.scene ? importScene(source,data.scene) : infer(source,data.words??[],undefined,data.regions),
    name:data.scene ? "Gespeicherte ref2ui-Szene" : "Lokale OCR und Geometrie" };
}

export function AnalyzeControls({source,run,load}:{
  source:Source; run:Run; load:(items:Slice[],name:string)=>void;
}) {
  const input=useRef<HTMLInputElement>(null);
  function start(fresh:boolean) {
    run("Struktur und Texte analysieren …", async()=>{
      const {items,name}=await readStructure(source,fresh);
      load(items,name);
    });
  }
  return <section>
    <strong>Struktur &amp; Text</strong>
    <button className="primary" onClick={()=>start(true)}>Detect without reference</button>
    <div className="rs-tools">
      <button onClick={()=>start(false)}>Search scenes</button>
      <button onClick={()=>input.current?.click()}>Load scene</button>
    </div>
    <input hidden ref={input} type="file" accept=".json" onChange={e=>{
      const file=e.target.files?.[0];e.target.value="";
      if (file) run("Szene lesen …",async()=>{
        if (file.size>2*1024*1024) throw new Error("Szene zu gross.");
        load(importScene(source,JSON.parse(await file.text())),"Importierte ref2ui-Szene");
      });
    }}/>
    <small>Lokale OCR und Formanalyse. Nur «Mit Szenensuche» prüft zuerst gespeicherte Szenen. Strg+Z stellt die vorherigen Elemente wieder her.</small>
  </section>;
}

export function GuideBoard({design,zoom}:{ design:Design; zoom:number }) {
  const [mode,setMode]=useState<Guide>("Komponenten");
  const preview=useMemo(()=>guide(design,mode),[design,mode]);
  const url=useMemo(()=>preview.toDataURL(),[preview]);
  return <>
    <Board w={design.width} h={design.height} zoom={zoom}>
      <img src={url} alt={mode} width={design.width} height={design.height} />
    </Board>
    <div className="rs-bar rs-foot">
      {guides.map(name=><button key={name} aria-pressed={mode===name} onClick={()=>setMode(name)}>{name}</button>)}
      <button onClick={async()=>download(mode+".png",await png(preview))}>PNG ↓</button>
    </div>
  </>;
}

export function BriefPanel({source,design,active,edit,run}: {
  source:Source; design:Design; active?:Slice;edit:(data:Partial<Slice>)=>void;run:Run;
}) {
  const input=useRef<HTMLInputElement>(null);
  const [other,setOther]=useState<Slice[]>();
  const reference=useRef<HTMLInputElement>(null);
  const [expected,setExpected]=useState<Slice[]>();
  const score=useMemo(()=>expected && structuralScore(design.items,expected),[design.items,expected]);
  const links=other ? compareViews(design.items,other) : [];
  const [all,setAll]=useState(false);
  const stats=tokens(design);
  const selected=active && (isAsset(active)||active.locked);
  const shown=selected && !all ? prompt(design,active) : specification(design);
  return <>
    <section>
      <strong>Aufbau &amp; Bildaufträge</strong>
      <small>{design.items.filter(isText).length} Texte · {design.items.filter(isAsset).length} Bilder · {stats.components.length} Vorlagengruppen</small>
      <small>{design.items.filter(b=>b.parent).length} zugeordnete Kinder · {design.items.filter(b=>b.origin==="ocr").length} OCR-Vorschläge</small>
      {active && <><b>{active.name}</b>
        {selected && <>
          <textarea aria-label="Subject" rows={3} placeholder="Subject, perspective and material" value={active.description??""}
            maxLength={350} onChange={e=>edit({description:e.target.value})}/>
          <label><input type="checkbox" checked={all} onChange={e=>setAll(e.target.checked)}/> Show full layout</label>
        </>}
      </>}
      <textarea aria-label="Image brief" readOnly rows={8} value={shown}/>
      <button onClick={()=>download(selected&&!all ? active.id+".txt":"aufbau.txt",shown)}>Download brief ↓</button>
      <button onClick={()=>download("szene.json",JSON.stringify(toScene(source,design.items),null,2))}>ref2ui scene ↓</button>
      <button onClick={()=>download("tokens.json",JSON.stringify(stats,null,2))}>Design tokens ↓</button>
      <small>Choose an image on the left to describe it.</small>
    </section>
    {selected && !active.locked && <Artwork key={active.id} b={active} source={source} run={run} edit={edit} prompt={prompt(design,active)}/>}
    <section>
      <strong>Check structure</strong>
      <button onClick={()=>reference.current?.click()}>Measure against reference scene</button>
      <input type="file" hidden ref={reference} accept=".json" onChange={e=>{
        const file=e.target.files?.[0];e.target.value="";
        if(file) run("Referenz prüfen …",async()=>{
          if(file.size>2*1024*1024) throw new Error("Szene zu gross.");
          setExpected(importScene(source,JSON.parse(await file.text())));
        });
      }}/>
      <small>Choose a reviewed ref2ui scene for the same image. Your crops are preserved.</small>
      {score && <>
        <small>{score.geometry.hits} von {score.geometry.expected} Bereichen getroffen · {score.additional.length} zusätzliche Vorschläge</small>
        <small>{score.texts.hits} von {score.texts.expected} Texten mit passender Position und Schreibweise</small>
        <small>{score.parents.hits} von {score.parents.expected} Elternbeziehungen · {score.editable} editierbare Texte und Flächen</small>
        <small>At least 50% intersection over union. The remainder layer is excluded.</small>
        <button onClick={()=>download("messung.json",JSON.stringify(score,null,2))}>Measurement report ↓</button>
      </>}
    </section>
    <section>
      <strong>Second view</strong>
      <button onClick={()=>input.current?.click()}>Compare screenshot</button>
      <input type="file" hidden ref={input} accept="image/png,image/jpeg,image/webp" onChange={e=>{
        const file=e.target.files?.[0];e.target.value="";
        if (file) run("Zweite Ansicht lesen …",async()=>{
          const second=await decode(file,file.name);
          try { setOther((await readStructure(second,true)).items); }
          finally { URL.revokeObjectURL(second.url); }
        });
      }}/>
      {other && <>
        <small>{links.length} eindeutige Zuordnungen über Namen oder Szenen-ID. Positionen und Grössen in Pixeln.</small>
        {links.slice(0,6).map(l=><small key={l.id}>{l.name} · {l.first.join(", ")} → {l.second.join(", ")}</small>)}
        <button onClick={()=>download("vergleich.json",JSON.stringify(links,null,2))}>Comparison ↓</button>
      </>}
    </section>
  </>;
}
