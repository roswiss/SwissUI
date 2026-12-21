import { useRef, useState } from "react";
import { download } from "../lib/zip";
import { decode, raster, sampleColors, type Slice, type Source } from "./model";

type Report={warnings:string[];ocr:number|null;alpha:number;width:number;height:number;png?:string;error?:string};
type Run=(name:string, task:()=>Promise<void>)=>void;

export function Artwork({source,b,run,edit,prompt}:{
  source:Source;b:Slice;run:Run;edit:(v:Partial<Slice>)=>void;prompt:string;
}){
  const [send,permit]=useState(false);
  const [report,show]=useState<Report>();
  const [candidate,preview]=useState("");
  const [light,toggle]=useState(false);
  const input=useRef<HTMLInputElement>(null);
  const modal=useRef<HTMLDialogElement>(null);
  const original=raster(source,b).toDataURL();
  const crop=raster(source,{...b,replacement:undefined}).toDataURL();
  function request(mode:"generate"|"check",file?:File){
    run(mode==="generate"?"Codex zeichnet und prüft das Motiv …":"Prüfe Transparenz, Schrift und Streifen …",async()=>{
      let data=original;
      if(file){
        const image=await decode(file,file.name);
        try {
          const bytes=await fetch(image.url).then(r=>r.blob());
          data=await new Promise<string>((resolve,reject)=>{
            const reader=new FileReader();
            reader.onload=()=>resolve(String(reader.result));
            reader.onerror=()=>reject(new Error("Datei konnte nicht gelesen werden."));
            reader.readAsDataURL(bytes);
          });
        } finally {URL.revokeObjectURL(image.url);}
      }
      const image=mode==="generate"?(send?crop:undefined):data;
      if(image && image.length>15*1024*1024) throw new Error("Bild für die Prüfung zu gross.");
      const res=await fetch("/api/reference/artwork",{method:"POST",
        headers:{"Content-Type":"application/json","X-RUI-Client":"reference"},
        body:JSON.stringify({mode,prompt,confirm:mode==="generate",image:image?.split(",")[1]})});
      const info:Report=await res.json();
      if(!res.ok || info.error) throw new Error(info.error||"Bildauftrag fehlgeschlagen.");
      if(mode==="generate" && !info.png) throw new Error("Codex lieferte kein Bild.");
      preview(info.png?"data:image/png;base64,"+info.png:file?data:"");
      show(info);
    });
  }
  const blob=()=>fetch(candidate).then(r=>r.blob());
  function adopt(){
    run("Motiv einsetzen …",async()=>{
      const image=await decode(await blob(),b.name);
      const {width,height,data}=image;
      URL.revokeObjectURL(image.url);
      edit({replacement:{width,height,data},tentative:false,
        ...sampleColors(image,{x:0,y:0,w:width,h:height},null)});
      preview("");show(undefined);
    });
  }
  return <section>
    <strong>Redraw subject</strong>
    <small>Nur der Klick auf «Mit Codex erzeugen» startet einen Auftrag mit deinem angemeldeten ChatGPT-Konto. Das verbraucht Codex-Kontingent. Es erfolgt kein Wechsel zur Bild-API.</small>
    <label><input type="checkbox" checked={send} onChange={e=>permit(e.target.checked)}/> Send this crop to Codex as a reference</label>
    {send && <img className="rs-checks" alt="Sending to Codex" src={crop} style={{height:120,objectFit:"contain"}}/>}
    <button className="primary" disabled={!send && !b.description?.trim()} onClick={()=>request("generate")}>Generate with Codex</button>
    {!send && !b.description?.trim() && <small>Describe a subject above or authorize the crop.</small>}
    <div className="rs-tools">
      <button onClick={()=>request("check")}>Check locally</button>
      <button onClick={()=>input.current?.click()}>Load PNG</button>
      <input hidden ref={input} type="file" accept="image/png" onChange={e=>{
        const file=e.target.files?.[0];e.target.value="";if(file) request("check",file);
      }}/>
    </div>
    {report && <>
      <div className="rs-pair rs-checks" style={light?{background:"#eee"}:{}}>
        <img src={original} alt="Before"/><img src={candidate||original} alt="Reviewed version"/>
      </div>
      <small>{report.width} × {report.height} px · {report.alpha} % transparent · {report.ocr===null?"OCR fehlt":report.ocr+" mögliche Textstellen"}</small>
      {report.warnings.map(w=><b key={w}>{w}</b>)}
      <small>Bitte Ränder, feine Streifen und fremde Schrift selbst kontrollieren. Die Prüfung kann Details übersehen.</small>
      <button onClick={()=>modal.current?.showModal()}>Compare full size</button>
      <dialog className="rs-review" ref={modal}>
        <div className="rs-pair rs-checks" style={light?{background:"#eee"}:{}}>
          <img src={original} alt="Before"/><img src={candidate||original} alt="Reviewed version"/>
        </div>
        <button onClick={()=>toggle(!light)}>Switch background</button>
        <button onClick={()=>modal.current?.close()}>Close</button>
      </dialog>
      {candidate && <>
        <button className="primary" onClick={adopt}>Accept reviewed version</button>
        <button onClick={async()=>download(b.id+"-neu.png",await blob())}>Original resolution ↓</button>
      </>}
    </>}
  </section>;
}
