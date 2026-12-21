import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ArrowRight, FileUp, Layers, LoaderCircle, X } from "lucide-react";
import { canvasApi, type Workspace } from "./useWorkspace";
import { meta, tree, uid, type Op } from "./model";
import "./fig-import.css";

type Choice = {id:string; page:string; name:string; width:number; height:number; count:number; nested:boolean};
type FileData = {data:string; name:string; choices:Choice[]; format:string; omitted:number};
type Plan = {ops:Op[]; review:[string,string][]; mapping:Record<string,string>};
type Props = {ws:Workspace;parent:string; commit:(ops:Op[],selection?:string[])=>void; disabled?:boolean};
type Link = {root:string; mapping:Record<string,string>};
type Change = {source:string;field:string};
type Conflict = Change & {key:string;id:string;name:string;local:string;sourceValue:string};
type Report = {root:string;mapping:Record<string,string>;created:string[];updated:Change[];removed:string[];
  conflicts:Conflict[];kept:(Change & {reason:string})[]};
type Answer = "local"|"source";
type Decisions = Record<string,Answer>;
type Review = {operation:Op; revision:string; pageId:string; id:string; report?:Report; error?:string};
const names:Record<string,string> = {
  layer:"Ebene",class:"Ebenentyp",name:"Name",parent:"Übergeordnete Ebene",corner:"Ecken",
  fill:"Füllung",stroke:"Kontur",layout:"Layout",effects:"Effekte",lock:"Sperre",TextSize:"Schriftgrad",
  Size:"Grösse",Rotation:"Drehung",FontFace:"Schrift",TextColor3:"Textfarbe",Visible:"Sichtbar"
};
const fieldName = (key:string) => Object.hasOwn(names,key) ? names[key] : key;

function preview(text:string) {
  try {
    const parsed = JSON.parse(text);
    if (typeof parsed === "string") return parsed || "Leerer Text";
    if (typeof parsed === "boolean") return parsed ? "Wahr" : "Falsch";
    if (Array.isArray(parsed)) return parsed.join(" · ");
  } catch { /* Der lokale Importdienst kürzt lange Werte. */ }
  return text;
}

function Changes({report,label,decisions,decide}:{
  report:Report; label:(sid:string)=>string; decisions:Decisions; decide:(value:Decisions)=>void;
}) {
  const {created,updated,removed,kept,conflicts} = report;
  const open = conflicts.filter(c => !decisions[c.key]).length;
  const sourceCount = conflicts.filter(c => decisions[c.key] === "source").length;
  return <section className="sui-fig-changes" aria-label="Preview update">
    <strong>Frame changes</strong>
    <div className="sui-fig-totals">
      <div><b>{created.length}</b> New layers</div>
      <div><b>{updated.length+sourceCount}</b> Field changes</div>
      <div><b>{removed.length}</b> Removed layers</div>
    </div>
    {created.length>0 && <details><summary>New layers</summary>
      {created.map(s => <p key={s}>{label(s)}</p>)}</details>}
    {updated.length>0 && <details><summary>Automatic changes</summary>
      {updated.map(c => <p key={JSON.stringify(c)}>{label(c.source)} · {fieldName(c.field)}</p>)}</details>}
    {removed.length>0 && <details open><summary>Layers to remove</summary>
      {removed.map(s => <p key={s}>{label(s)}</p>)}</details>}
    {kept.length>0 && <details open><summary>Lokal behalten · {kept.length}</summary>
      {kept.map(c => <p key={JSON.stringify(c)}>{label(c.source)} · {fieldName(c.field)}<br/>{c.reason}</p>)}</details>}
    {conflicts.length>0 && <section className="sui-fig-conflicts">
      <strong aria-live="polite">{open ? open+" von "+conflicts.length+" Konflikten offen" : "Alle Konflikte gelöst"}</strong>
      <small>Choose a value for each field with changes on both sides.</small>
      {conflicts.length>1 && <div className="sui-fig-bulk">
        {(["local","source"] as const).map(side => <button type="button" key={side} disabled={!open}
          onClick={() => decide({...Object.fromEntries(conflicts.map(c => [c.key,side])),...decisions})}>
          {side==="local" ? "Offene lokal behalten" : "Offene aus Figma"}</button>)}
      </div>}
      {conflicts.map(c => <fieldset key={c.key}>
        <legend title={c.id}>{c.name} · {fieldName(c.field)} <small>{c.source}</small></legend>
        {(["local","source"] as const).map(side => <label key={side} data-active={decisions[c.key]===side}>
          <input type="radio" name={"fig-"+c.key} value={side} checked={decisions[c.key]===side}
            onChange={() => decide({...decisions,[c.key]:side})}/>
          <b>{side==="local" ? "Lokal" : "Figma"}</b>
          <span>{preview(side==="local" ? c.local : c.sourceValue)}</span>
        </label>)}
      </fieldset>)}
    </section>}
  </section>;
}

function readFile(file:File) {
  return new Promise<string>((resolve,reject) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => resolve(String(reader.result).split(",")[1]));
    reader.addEventListener("error", () => reject(new Error("Die Datei konnte nicht gelesen werden.")));
    reader.readAsDataURL(file);
  });
}

async function request<T>(fields:Record<string,unknown>) {
  return await canvasApi("fig", fields) as unknown as T;
}

function ImportDialog({ws,parent, commit, disabled, close}:Props & {close:()=>void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [file, setFile] = useState<FileData>();
  const [selection, setSelection] = useState("");
  const [auto, setAuto] = useState(true);
  const [error, setError] = useState("");
  const [reading, setReading] = useState(false);
  const [drag, setDrag] = useState(false);
  const [plan, setPlan] = useState<Plan>();
  const [updateId,setUpdateId] = useState("");
  const [review,setReview] = useState<Review>();
  const [decisions,setDecisions] = useState<Decisions>({});
  const [prefix] = useState(() => uid("fig"));
  const selected = file?.choices.find(c => c.id === selection);
  const layers = useMemo(() => tree(ws.document), [ws.document]);
  const links = (meta(ws.document) as {figImports?:Record<string,Link>}).figImports || {};
  const candidates = Object.entries(links).filter(([id,v]) => v.root===selected?.id && layers.has(id));
  const missing = !!updateId && !candidates.some(([id]) => id===updateId);
  const operation = useMemo<Op|undefined>(() => plan && !missing ? {
    op:"figSync", steps:plan.ops, mapping:plan.mapping, ...(updateId ? {updateId} : {})
  } : undefined, [plan,updateId,missing]);
  const valid = review && review.operation === operation && review.revision === ws.revision &&
    review.id===ws.id && review.pageId===ws.pageId ? review : undefined;
  const report = valid?.report;
  const unresolved = report?.conflicts.some(c => !decisions[c.key]);

  useEffect(() => {
    const target = dialog.current!;
    target.showModal();
    return () => target.close();
  }, []);

  async function choose(source?:File) {
    if (!source || reading) return;
    setFile(undefined);
    setPlan(undefined);
    setUpdateId("");
    setError("");
    setReading(true);
    try {
      if (!/\.(fig|json)$/i.test(source.name) || !source.size || source.size > 8 * 1024 ** 2)
        throw new Error("Eine .fig- oder JSON-Datei bis 8 MiB auswählen.");
      const data = await readFile(source);
      const summary = await request<Pick<FileData,"choices"|"format"|"omitted">>({data});
      if (!summary.choices.length) throw new Error("Keine importierbaren Ebenen gefunden.");
      setSelection((summary.choices.find(c => c.count <= 480) ?? summary.choices[0]).id);
      setFile({...summary, data, name:source.name});
    } catch (e) { setError((e as Error).message); }
    finally { setReading(false); }
  }

  useEffect(() => {
    if (!file || !selected) return;
    let stale = false;
    setPlan(undefined);
    setError("");
    if (selected.count > 480) { setError("Maximal 480 Ebenen. Einen kleineren Rahmen auswählen."); return; }
    request<Plan>({data:file.data, nodeId:selected.id, parent, prefix, autoLayout:auto})
      .then(p => { if (!stale) setPlan(p); })
      .catch(e => { if (!stale) setError(e.message); });
    return () => { stale = true; };
  }, [file,selected,auto,parent,prefix]);

  useEffect(() => {
    setReview(undefined);
    setDecisions({});
    if (!operation) return;
    let stale = false;
    const {id,revision,pageId} = ws;
    const base = {id,revision,pageId,operation};
    canvasApi("save",{id,revision,pageId,dryRun:true,ops:[operation]}).then(answer => {
      if (stale) return;
      const report = (answer as unknown as {sync?:Report}).sync;
      if (!report) throw new Error("Vergleich nicht verfügbar. Bitte den lokalen Editor aktualisieren.");
      setReview({...base,report});
    }).catch(e => { if (!stale) setReview({...base,error:(e as Error).message}); });
    return () => { stale = true; };
  },[operation,ws.id,ws.revision,ws.pageId]);

  const issue = error || (missing ? "Der gewählte Rahmen fehlt. Bitte das Ziel erneut auswählen." : valid?.error);
  const busy = reading || (!!file && !valid && !issue);
  const notes = new Map<string, number>();
  for (const [,message] of plan?.review ?? []) notes.set(message,(notes.get(message) ?? 0) + 1);
  const palette = [...new Set((plan?.ops ?? []).flatMap(o => [o.fill, o.ink])
    .filter((c):c is string => typeof c === "string" && /^#[0-9a-f]{6}$/i.test(c)))].slice(0,8);
  const titles = new Map(plan?.ops.filter(o => o.op==="create").map(o => [o.id, String(o.name || o.id)]));
  function label(sid:string) {
    const id = report?.mapping[sid] || links[updateId]?.mapping[sid];
    const name = (id && layers.get(id)?.node.name) || titles.get(plan?.mapping[sid]);
    return name ? name+" · "+sid : sid;
  }

  return <dialog ref={dialog} className="sui-fig" aria-label="Import Figma file"
    onKeyDown={e => e.stopPropagation()} onCancel={close} onPaste={e => e.stopPropagation()}>
    <header><FileUp size={18}/><strong>Import Figma file</strong>
      <button type="button" aria-label="Close" onClick={close}><X size={17}/></button></header>
    <div className="sui-fig-body">
      <label className="sui-fig-file" data-drag={drag} onDragOver={e => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)} onDrop={e => { e.preventDefault(); setDrag(false); void choose(e.dataTransfer.files[0]); }}>
        <input type="file" accept=".fig,.json" disabled={reading} aria-label="Choose Figma file"
          onChange={e => {void choose(e.target.files?.[0]); e.target.value="";}} />
        <FileUp size={23} />
        <strong>{file?.name || "Datei ablegen oder auswählen"}</strong>
        <small>{file?.format || ".fig oder Figma REST JSON · bis 8 MiB"}</small>
      </label>
      {!file && !reading && <small>Save a local copy in Figma. SwissUI reads the file on this computer.</small>}
      {file && selected && <>
        <label>Rahmen oder Ebene
          <select value={selection} onChange={e => {setPlan(undefined);setSelection(e.target.value);setUpdateId("");}}>
            {file.choices.map(c => <option key={c.id} value={c.id}>
              {c.page ? c.page+" / " : ""}{c.nested ? "↳ " : ""}{c.name} · {c.width} × {c.height}
            </option>)}
          </select>
        </label>
        {file.omitted > 0 && <small>Only the first 1,000 entries are shown. Use a smaller file to see other layers.</small>}
        {(candidates.length>0 || missing) && <label>Importziel
          <select value={updateId} onChange={e => setUpdateId(e.target.value)}>
            <option value="">Create frame</option>
            {missing && <option disabled value={updateId}>Target missing</option>}
            {candidates.map(([id]) => <option key={id} value={id}>Aktualisieren · {layers.get(id)?.node.name} · {id}</option>)}
          </select>
          <small>Nur Rahmen mit derselben Figma-ID {selection} auf dieser Seite. Vor dem Aktualisieren die Ausgangsdatei prüfen.</small>
        </label>}
        <label className="sui-fig-check"><input type="checkbox" checked={auto}
          onChange={e => {setPlan(undefined);setAuto(e.target.checked);}}/> Apply auto layout</label>
      </>}
      {busy && <div role="status"><LoaderCircle size={15}/> Checking file …</div>}
      {issue && <p role="alert">{issue}</p>}
      {report && !!updateId && <Changes report={report} label={label} decisions={decisions} decide={setDecisions}/>}
      {plan && <div className="sui-fig-report">
        <div><Layers size={15}/><strong>{Object.keys(plan.mapping).length} Ebenen</strong>
          <span>{palette.map(c => <i title={c} style={{background:c}} key={c}/>)}</span></div>
        {notes.size > 0 && <details open><summary>{plan.review.length} Hinweise zur Übernahme</summary>
          {Array.from(notes,([msg,n]) => <p key={msg}>{n > 1 && n+" × "}{msg}</p>)}
        </details>}
        <small>Schriften und Layout prüfen. Bilder und Vektorpfade können Platzhalter sein. Prototyp-Verknüpfungen separat ergänzen.</small>
      </div>}
    </div>
    <footer><button type="button" onClick={close}>Cancel</button>
      <button type="button" className="sui-fig-submit" disabled={!report || busy || disabled || !!issue || unresolved}
        onClick={() => {
          if (!report || !operation || unresolved) return;
          commit([{...operation,...(updateId ? {decisions} : {})}], [report.root]);
          close();
        }}>{updateId ? "Refresh" : "Importieren"} <ArrowRight size={15}/></button></footer>
  </dialog>;
}

export default function FigImport(props:Props) {
  const [open,setOpen] = useState(false);
  return <>
    <button type="button" title="Import Figma file" aria-label="Import Figma file"
      disabled={props.disabled || !props.parent} onClick={() => setOpen(true)}><FileUp/></button>
    {open && props.ws && createPortal(<ImportDialog {...props} close={() => setOpen(false)}/>,document.body)}
  </>;
}
