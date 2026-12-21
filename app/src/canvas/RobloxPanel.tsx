import {useEffect, useMemo, useRef, useState} from "react";
import {createPortal} from "react-dom";
import {ArrowLeft, Box, Check, ChevronDown, CodeXml, Download, Image as ImageIcon, Monitor, RefreshCw, Send, ScanLine, Sparkles, X} from "lucide-react";
import {BrandMark} from "../components/BrandMark";
import {ExportDialog, type CodeBundle} from "../components/ExportDialog";
import {Preview} from "../components/Preview";
import {DEVICES, findNode, type RuiDoc} from "../lib/rui";
import {download} from "../lib/zip";
import {designSize,meta} from "./model";
import {canvasApi,type Workspace} from "./useWorkspace";
import "./robloxPanel.css";

type Mode = "native"|"hybrid";
type Task = "check"|"export"|"import"|"compare"|"assetPlan"|"upload";
type UploadPlan={owner:string;plan:string;new:string[];known:string[];uploaded:string[];reused:string[];pending:string[]};
type Mapping = Record<string,string>;
type StateValue = string | number | boolean;
type TestState = Record<string,StateValue>;
type Delivery = {
  preview:RuiDoc; warnings:string[]; approximations:Record<string,string[]>;
  assets:{id:string;file:string;exists:boolean;uri:string;sha256:string|null}[];
  baked:{id:string;asset:string}[]; skipped:{id:string;reason:string}[];
  studio:{online:boolean;place?:string;reason:string;sameTarget:boolean;liveSync:boolean;session?:string;localImages:boolean;stateDeltas:boolean};
  stateOptions:Record<string, StateValue[]>; localPreview:boolean;
  upload?:UploadPlan;
  snapshot:boolean; canCompare:boolean; canImport:boolean;
  result?:{message:string;update?:{mode:string;changed:number}};
  comparison?:{status:string;compared:number;differenceCount:number;reason:string;differences:unknown[]};
  comparisonImage?:string; zip:string; filename:string; bundle:CodeBundle;
};
type Props={ws:Workspace;initialDevice:string;theme?:string;onClose:()=>void};
const noop=()=>{};
const idPattern=/^(?:rbxassetid:\/\/)?[1-9][0-9]{0,19}$/;
const pageName=(ws:Workspace)=>ws.pages.find(p=>p.id===ws.pageId)?.name??ws.pageId;

export function RobloxPanel({ws,initialDevice,theme,onClose}:Props){
  const modal=useRef<HTMLDialogElement>(null);
  const [deviceId,setDevice]=useState(initialDevice);
  const devices=useMemo(()=>[{id:"design",label:"Entwurf",hint:"Originalgrösse",touch:false,...designSize(ws.document)},...DEVICES],[ws.document]);
  const device=devices.find(d=>d.id===deviceId)??devices[0];
  const [play,setPlay]=useState(false), [zones,setZones]=useState(false);
  const [original,setOriginal]=useState(false);
  const [picked,pick]=useState<string|null>(null);
  const [mode,setMode]=useState<Mode>(()=>{
    const m=meta(ws.resolved);
    return Object.values(m.paints??{}).some(g=>g.nativeApproximation)||Object.keys(m.stacks??{}).length?"hybrid":"native";
  });
  const [scale,setScale]=useState(1);
  const [report,setReport]=useState<Delivery>();
  const [busy,setBusy]=useState<Task|null>("check");
  const [notice,setNotice]=useState(""),[error,setError]=useState("");
  const [code,setCode]=useState<CodeBundle>();
  const [ids,setIds]=useState<Mapping>({});
  const [upload,setUpload]=useState<UploadPlan>();
  const sending=busy==="import"||busy==="upload";
  const [previewState,setPreviewState]=useState<TestState>({});
  const [syncSession,setSyncSession]=useState<string>();
  const [measurement,setMeasurement]=useState<Delivery["comparison"]>();
  const [image,setImage]=useState<string>();
  const sequence=useRef(0);
  const assets=report?.assets??[];
  const valid=(key:string)=>idPattern.test(ids[key]??"");
  const remaining=assets.filter(a=>!valid(a.id)&&!a.uri).length;
  const invalid=assets.some(a=>ids[a.id]&&!valid(a.id));
  const warnings=report?.warnings??[];
  const plugin=report?.studio;
  const local=remaining>0&&!!plugin?.localImages&&!!plugin.session;
  const ready=!!report&&!plugin?.reason&&!invalid&&(!remaining||local&&assets.every(a=>a.exists||a.uri||valid(a.id)));
  const variants=Object.entries(report?.stateOptions??{});
  const canSync=ready&&ws.editable&&plugin?.sameTarget&&plugin?.stateDeltas&&!!plugin.session;
  const live=canSync&&syncSession===plugin?.session;
  function changeTestState(next:TestState){
    setOriginal(false);
    void run(live?"import":"check",false,false,next,!!live);
  }
  const selected=picked&&findNode(original?ws.resolved:report?.preview??null,picked);
  const storageKey="swissui.roblox."+ws.path+"."+ws.pageId;
  const assetKey=(a:Delivery["assets"][number])=>a.sha256??a.file;
  function argumentsForPage(){
    const assetMap=Object.fromEntries(assets.filter(a=>valid(a.id)).map(a=>[a.id,ids[a.id]]));
    return {pageId:ws.pageId,revision:ws.revision,mode,scale,assetMap};
  }
  async function copyTask(){
    const request={action:"check",path:ws.path,...argumentsForPage(),localPreview:!!remaining,previewState,session:plugin?.session};
    try{
      await navigator.clipboard.writeText("Prüfe diese Seite mit rui_deploy. Nur bei einem beauftragten Testimport in dieselbe leere Test-Place dieselbe Revision und Sitzung sowie verify=true verwenden. Zeige den Messbericht. Fehlende Bild-IDs nur lokal testen. Kein Upload. ZIP ohne previewState und localPreview exportieren.\n"+JSON.stringify(request,null,2));
      setError("");setNotice("MCP-Auftrag kopiert");
    }catch{setError("Zwischenablage nicht verfügbar.");}
  }
  async function run(task:Task,showCode=false,reset=false,state=previewState,quick=false){
    const ticket=++sequence.current;
    setUpload(undefined);
    setBusy(task);setNotice("");setError("");setMeasurement(undefined);setImage(undefined);
    const args=argumentsForPage();
    if(reset)args.assetMap={};
    try{
      const options=task==="assetPlan"?{session:plugin?.session}:
        task==="upload"?{session:plugin?.session,plan:upload?.plan,confirmUpload:true}:
        task==="export"?{}:task==="check"?{previewState:state,localPreview:local&&!reset}:
        {previewState:state,session:plugin?.session,localPreview:local,verify:!quick};
      const answer=await canvasApi("deploy",{id:ws.id,operation:task,...args,...options});
      if(ticket!==sequence.current)return;
      const data=(answer as typeof answer & {delivery:Delivery}).delivery;
      if(task==="assetPlan"||task==="upload"){
        const info=data.upload;
        if(!info)throw new Error("Bildprüfung unvollständig.");
        setSyncSession(undefined);
        if(task==="assetPlan")setUpload(info);
        else{
          setReport(prev=>prev?{...prev,assets:data.assets,canCompare:false,studio:data.studio}:data);
          setNotice(info.uploaded.length+" hochgeladen · "+info.reused.length+" wiederverwendet");
          if(info.pending.length)setError("Noch nicht bestätigt · "+info.pending.join(", ")+". Später erneut prüfen.");
        }
        return;
      }
      if(task!=="export"){setReport(data);setPreviewState(state);}
      else setReport(prev=>prev?{...prev,bundle:data.bundle}:data);
      if(reset){
        let saved:Mapping={};
        try{saved=JSON.parse(localStorage.getItem(storageKey)??"{}")??{};}catch{/* optional */}
        setIds(Object.fromEntries(data.assets.map(a=>[a.id,saved[assetKey(a)]??""])));
      }
      if(task==="export"){
        if(showCode)setCode(data.bundle);
        else{
          const bytes=Uint8Array.from(atob(data.zip),ch=>ch.charCodeAt(0));
          download(data.filename,new Blob([bytes],{type:"application/zip"}));
          setNotice("Paket heruntergeladen · "+data.filename);
        }
      }else if(data.result){
        const update=data.result.update;
        setNotice(quick&&update?.mode==="delta"?"Studio · "+update.changed+" Eigenschaften aktualisiert":
          data.localPreview?"Lokale Testansicht in Studio · kein Upload":data.result.message||"An Studio gesendet");
        setReport({...data,studio:{...data.studio,sameTarget:true}});
      }
      if(data.comparison){
        setMeasurement(data.comparison);setImage(data.comparisonImage);
        requestAnimationFrame(()=>modal.current?.querySelector(".rb-measure")?.scrollIntoView({block:"nearest"}));
      }
    }catch(e){if(ticket===sequence.current){setSyncSession(undefined);setError((e as Error).message);}}
    finally{if(ticket===sequence.current)setBusy(null);}
  }
  function changeId(id:string,value:string){
    setUpload(undefined);
    setSyncSession(undefined);
    setReport(prev=>prev?{...prev,canCompare:false}:prev);
    const next={...ids,[id]:value.trim()};
    setIds(next);setError("");setNotice("");setMeasurement(undefined);
    try{
      const saved=JSON.parse(localStorage.getItem(storageKey)??"{}")??{};
      for(const a of assets)if(a.id===id)saved[assetKey(a)]=idPattern.test(next[id])?next[id]:"";
      localStorage.setItem(storageKey,JSON.stringify(saved));
    }catch{/* The current session still has the IDs. */}
  }
  useEffect(()=>{
    const el=modal.current!;
    el.showModal();
    return ()=>{el.close();++sequence.current;};
  },[]);
  useEffect(()=>{
    setSyncSession(undefined);setUpload(undefined);setReport(undefined);setBusy("check");
    const handle=setTimeout(()=>void run("check",false,true),0);
    return ()=>{clearTimeout(handle);++sequence.current;};
  },[mode,scale]); // eslint-disable-line react-hooks/exhaustive-deps

  return createPortal(<dialog ref={modal} className="rb-panel" aria-label="Roblox preview and export"
    onCancel={e=>{e.preventDefault();if(code)setCode(undefined);else if(!sending)onClose();}}>
    <header className="rb-bar">
      <button className="rb-back" disabled={sending} onClick={onClose}><ArrowLeft/>Canvas</button>
      <div className="rb-title"><BrandMark size={24} alt="SwissUI"/><strong>{ws.projectName}</strong><span>/</span><span>{pageName(ws)}</span></div>
      <button aria-label="Back to canvas" disabled={sending} className="rb-icon" onClick={onClose}><X/></button>
    </header>
    <main className="rb-work">
      <section className="rb-preview" data-playing={play}>
        <div className="rb-toolbar">
          <label className="rb-device"><Monitor/><select aria-label="Preview device" value={device.id} onChange={e=>setDevice(e.target.value)}>
            {devices.map(d=><option key={d.id} value={d.id}>{d.label} · {d.w} × {d.h}</option>)}
          </select><ChevronDown/></label>
          <div className="rb-switch">
            <button aria-pressed={original} onClick={()=>setOriginal(true)}>Canvas</button>
            <button aria-pressed={!original} onClick={()=>setOriginal(false)}>Roblox</button>
          </div>
          <label><input type="checkbox" checked={play} onChange={e=>{setPlay(e.target.checked);if(!e.target.checked)setZones(false);}}/>Game view</label>
          <label><input type="checkbox" checked={zones} onChange={e=>{setZones(e.target.checked);if(e.target.checked)setPlay(true);}}/>CoreGui areas</label>
        </div>
        {original||report?<Preview doc={original?ws.resolved:report!.preview} device={device} theme={theme??null}
          play={play} zones={zones} selected={picked} hovered={null} flash={0} onSelect={pick} onResult={noop}/>:
          <div className="rb-empty">{busy?"Seite wird geprüft …":"Keine Vorschau verfügbar"}</div>}
        <div className="rb-foot">{selected?<><strong>{selected.name||selected.id}</strong> · {selected.className}</>:
          original?"Original aus dem Canvas":"Lokale Vorschau der Roblox-Ebenen"+(assets.length?" · Bilder aus dem Projekt":"")}</div>
      </section>
      <aside className="rb-side">
        <div className="rb-scroller">
          <section>
            <div className="rb-row"><h2>Roblox Studio</h2>
              <button className="rb-icon" title="Check connection and page" aria-label="Check again" disabled={!!busy||invalid} onClick={()=>void run("check")}><RefreshCw/></button>
            </div>
            <div className="rb-status"><i className={plugin?.online?"online":""}/>{plugin?.online?plugin.place||"Verbunden":plugin?"Plugin offline":"Verbindung wird geprüft …"}</div>
            {plugin?.reason&&<p>{plugin.reason}</p>}
            {plugin?.online&&!plugin.reason&&<p>{live?"Die nächsten Testwerte gehen direkt an diese Sitzung.":report?.snapshot||assets.length?"Für Designänderungen diese Seite erneut senden.":plugin.liveSync?"Live-Sync ist aktiv.":"Live-Sync ist ausgeschaltet."}</p>}
          </section>
          {!!variants.length&&<section>
            <div className="rb-row"><h3>Test view</h3>
              <button className="rb-icon" disabled={!!busy||invalid||!Object.keys(previewState).length} onClick={()=>changeTestState({})}>Reset</button>
            </div>
            {variants.map(([key,values])=><label className="rb-variant" key={key}>
              <span>{key}</span>
              <select aria-label={"Testwert "+key} disabled={!!busy||invalid} value={values.indexOf(previewState[key]??values[0])}
                onChange={e=>{
                  const i=Number(e.target.value),next={...previewState};
                  if(i===0)delete next[key];else next[key]=values[i];
                  changeTestState(next);
                }}>
                {values.map((value,i)=><option value={i} key={i}>{typeof value==="boolean"?(value?"Ein":"Aus"):String(value)}</option>)}
              </select>
            </label>)}
            {canSync&&<label className="rb-live"><input type="checkbox" disabled={!!busy} checked={!!live}
              onChange={e=>setSyncSession(e.target.checked?plugin?.session:undefined)}/>Sync menu changes to Studio</label>}
            <p>Only affects preview and Studio testing. The package keeps its initial values.</p>
          </section>}
          <section>
            <h3>Appearance</h3>
            <div className="rb-switch wide">
              <button disabled={!!busy} aria-pressed={mode==="native"} onClick={()=>setMode("native")}><Box/>Native</button>
              <button disabled={!!busy} aria-pressed={mode==="hybrid"} onClick={()=>setMode("hybrid")}><ImageIcon/>Effects as PNG</button>
            </div>
            {mode==="hybrid"?<>
              <p>Supported effects are baked into an image. Buttons and text remain separate layers.</p>
              <label className="rb-row">Image resolution<select aria-label="Image resolution" disabled={!!busy} value={scale} onChange={e=>setScale(Number(e.target.value))}>{[1,2,3,4].map(s=><option key={s} value={s}>{s}×</option>)}</select></label>
              {!!report?.baked.length&&<p className="rb-good"><Check/>{report.baked.length} Ebenen · {new Set(report.baked.map(x=>x.asset)).size} PNG</p>}
            </>:<p>Use native Roblox properties. Gradients and shadows may vary.</p>}
            {!!report&&Object.entries(report.approximations).map(([key,why])=><p className="rb-warn" key={key}>{findNode(ws.resolved,key)?.name||key} · {why.join(" ")}</p>)}
          </section>
          {!!assets.length&&<section>
            <div className="rb-row"><h3>Image assets</h3><span className={remaining?"rb-warn":"rb-good"}>{remaining===1?"1 ID fehlt":remaining?remaining+" IDs fehlen":"IDs eingetragen"}</span></div>
            <p>Bekannte Bilder erhalten ihre Roblox-ID automatisch. Neue Bilder werden erst nach Bestätigung hochgeladen.</p>
            {upload?<div className="rb-upload">
              <strong>Roblox-Konto {upload.owner}</strong>
              <p>{upload.known.length} bekannt · {upload.new.length} neu</p>
              {!!upload.new.length&&<p>Diese Bilder werden dauerhaft bei Roblox angelegt. {upload.new.join(", ")}</p>}
              <button disabled={!!busy} className="rb-primary" onClick={()=>void run("upload")}>
                {upload.new.length?upload.new.length+" dauerhaft hochladen":"Bestehende IDs übernehmen"}
              </button>
              <button disabled={!!busy} className="rb-icon" onClick={()=>setUpload(undefined)}>Cancel</button>
            </div>:<button className="rb-plan" disabled={!!busy||invalid||!ws.editable||!plugin?.session||!!plugin.reason}
              onClick={()=>void run("assetPlan")}><ImageIcon/>Check Roblox IDs</button>}
            {assets.map(a=><label className="rb-asset" key={a.id}>
              {a.exists?<img src={"/rui/asset?file="+encodeURIComponent(a.file)} alt=""/>:<ImageIcon/>}
              <span title={a.file}>{a.exists?a.id:"Datei fehlt · "+a.id}</span>
              <input aria-label={"Roblox-ID "+a.id} inputMode="numeric" autoComplete="off" title={ids[a.id]||a.uri||"Asset-ID"}
                placeholder={a.uri?.replace("rbxassetid://","")||"Asset-ID"} disabled={!!busy}
                value={ids[a.id]??""} aria-invalid={!!ids[a.id]&&!valid(a.id)} onChange={e=>changeId(a.id,e.target.value)}/>
            </label>)}
            {invalid&&<p className="rb-warn">Enter a positive Roblox ID.</p>}
          </section>}
          {!!warnings.length&&<details><summary>{warnings.length} Exporthinweise</summary>{warnings.map((w,i)=><p key={i}>{String(w)}</p>)}</details>}
          {measurement&&<section className="rb-measure" role="status">
            <h3>Measurement comparison</h3><p>{measurement.reason}</p>
            <p>{measurement.compared} Ebenen · {measurement.differenceCount} Abweichungen</p>
            {image&&<img className="rb-check" alt="Local browser preview while measuring" src={image}/>}
            {!!measurement.differences.length&&<details><summary>Measurements</summary><pre>{JSON.stringify(measurement.differences,null,2)}</pre></details>}
          </section>}
        </div>
        <footer>
          <div role="status">{error?<p className="rb-warn">{error}</p>:busy?<p>{({check:"Seite wird geprüft …",export:"Export läuft …",import:"Studio übernimmt die Seite …",compare:"Messwerte werden verglichen …",assetPlan:"Konto und Bilder prüfen …",upload:"Roblox-IDs zuordnen …"})[busy]}</p>:notice&&<p className="rb-good">{notice}</p>}</div>
          <div className="rb-actions"><button disabled={!!busy||!report||invalid} onClick={()=>void run("export",true)}><CodeXml/>Code</button>
            <button disabled={!!busy||!ready||!plugin?.sameTarget||!report?.canCompare} onClick={()=>void run("compare")}><ScanLine/>Compare</button></div>
          {local&&<small>Images without IDs are visible only in this Studio session. Limit each image to 1024 × 1024 px.</small>}
          <button className="rb-fill" title="Import into the blank test place and check measurements" disabled={!!busy||!ready||!ws.editable} onClick={()=>void run("import")}><Send/>{local?"Lokal in Studio testen":plugin?.sameTarget?"In Studio aktualisieren":"An Studio senden"}</button>
          <button className="rb-fill rb-primary" disabled={!!busy||!report||invalid} onClick={()=>void run("export")}><Download/>Download package</button>
          <small>{report?.bundle&&!report.bundle.react.ok?"ZIP ohne React Luau · Exporthinweise prüfen":"ZIP mit Instanzen, React Luau und Bildern"}</small>
          <button className="rb-icon" disabled={!!busy||!report||invalid} onClick={copyTask}><Sparkles/>Copy MCP task</button>
        </footer>
      </aside>
    </main>
    {code&&<ExportDialog docId={ws.id} docName={ws.projectName} bundle={code} onClose={()=>setCode(undefined)}/>}
  </dialog>,document.body);
}
