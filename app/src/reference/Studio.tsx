import { useEffect, useMemo, useRef, useState } from "react";
import { download } from "../lib/zip";
import { BrandMark } from "../components/BrandMark";
import { Comparison } from "./Comparison";
import { defaults, limit, type Settings } from "./detect";
import { ScreenImport } from "./ScreenImport";
import { batchProject, linkScreens, scanScreen, type Batch, type Screen } from "./linkScreens";
import { recognizeIcons } from "./semantics";
import { AnalyzeControls, readAnalysis, BriefPanel, GuideBoard } from "./Analysis";
import { addControl, combine, example, linkChange, routes, submenu, withoutMenu, type Project, type Workspace } from "./menus";
import { readProject, writeProject } from "./project";
import { repair } from "./brief";
import { fit } from "./fit";
import { bundle, code, mockPNG, playable, saveStudio } from "./export";
import { Inspector, Range } from "./Inspector";
import { Library } from "./ComponentLibrary";
import { arrange, home, interactive, inspectLayout, navigate, page, restKey, validateTree, type Box } from "./layout";
import { Mockup } from "./Mockup";
import { decode, presets, raster, remainder, sampleColors, slice, type Slice, type Source } from "./model";
import { clamp, clean } from "./pixels";
import { Board, Stage, Zoom } from "./Stage";
import "./studio.css";

const tabs = ["Zuschnitt", "Mockup", "Export", "Analyse"];
type Props = { close: () => void; open: (id: string, size: typeof presets[number]) => Promise<void> };
type Detection = { boxes: Box[]; colors: string[]; bg: string | null; error?: string; mode: Settings["mode"] };

function useHistory(initial: Project | undefined, message: (s:string)=>void) {
  const [workspace, set] = useState<Workspace>(()=> initial
    ? {sheets:initial.sheets,current:initial.current}
    : {sheets:[{...home,items:[]}],current:home.id});
  const {sheets,current} = workspace;
  const sheet = sheets.find(s=>s.id===current)!;
  const past = useRef<Workspace[]>([]), future = useRef<Workspace[]>([]);
  function commit(next: Workspace) {
    if (next.sheets.length>32 || next.sheets.reduce((n,s)=>n+s.items.length,0)>limit) {
      message("Bis zu 32 Menüs und insgesamt "+limit+" Elemente sind möglich.");
      return false;
    }
    past.current = [...past.current.slice(-59), workspace];
    future.current = [];
    set(next);
    return true;
  }
  function update(items: Slice[]) {
    return commit({current,sheets:sheets.map(s=>s===sheet?{...s,items}:s)});
  }
  function undo() {
    const prev = past.current.pop();
    if (prev) { future.current.push(workspace); set(prev); }
  }
  function redo() {
    const next = future.current.pop();
    if (next) { past.current.push(workspace); set(next); }
  }
  return {workspace,sheet,slices:sheet.items,update,commit,undo,redo,
    switchTo:(id:string)=>set({sheets,current:id}),canUndo:!!past.current.length,canRedo:!!future.current.length};
}

function Options({ value, set, run }: { value: Settings; set: (o: Settings) => void; run: () => void }) {
  return <section>
    <strong>Detection</strong>
    <select aria-label="Detection" value={value.mode} onChange={e => set({ ...value, mode: e.target.value as Settings["mode"] })}>
      <option value="objects">Motive &amp; Transparenz</option>
      <option value="edges">Karten &amp; Tasten</option>
      <option value="panels">Solid areas</option>
      <option value="grid">Fixed grid</option>
    </select>
    {value.mode === "grid" ? <>
      <Range name="Spalten" value={value.cols} min={1} max={16} change={cols => set({ ...value, cols })} />
      <Range name="Zeilen" value={value.rows} min={1} max={16} change={rows => set({ ...value, rows })} />
    </> : <>
      <Range name="Schwelle" value={value.threshold} min={0} max={96} change={threshold => set({ ...value, threshold })} />
      <Range name="Minimum" value={value.min} min={4} max={160} change={min => set({ ...value, min })} />
    </>}
    <button onClick={run} title="Replaces the previous selection. You can undo it.">Detect again</button>
  </section>;
}

function Editor({ source:base, initial, choose, close, open, visible }: Props & { source: Source; initial?: Project; choose: () => void; visible: boolean }) {
  const [notice, message] = useState("");
  const {workspace,sheet,slices,update,commit,switchTo,undo,redo,canUndo,canRedo} = useHistory(initial,message);
  const source=sheet.source ?? base;
  const ownSource=sheet.id===home.id || !!sheet.source;
  const [id, pick] = useState("");
  const [tab, selectTab] = useState(initial ? 1 : 0);
  const [playing,setPlaying] = useState<string[] | null>(null);
  const [settings, setSettings] = useState(defaults);
  const [colors, setColors] = useState<string[]>(initial?.colors ?? []);
  const [bg, background] = useState(initial?.background ?? "#161922");
  const [gap, setGap] = useState(initial?.gap ?? 12);
  const [adaptive, adapt] = useState(initial?.adaptive ?? true);
  const [rest, setRest] = useState(initial?.rest ?? false);
  const [compare, setCompare] = useState(false);
  const [device, setDevice] = useState(initial?.device ?? 0);
  const [zoom, setZoom] = useState(0);
  const [busy, setBusy] = useState("");
  const [showIssues, toggleIssues] = useState(false);
  const job = useRef<Worker | null>(null);
  const sizes = [...presets, { name: "Vorlage", w: source.width, h: source.height }];
  const size = sizes[device];
  const project = useMemo<Project>(()=>({...workspace,source:base,colors,device,background:bg,gap,adaptive,rest}),
    [workspace,base,colors,device,bg,gap,adaptive,rest]);
  const {parts:allParts,design:allDesign,sources} = useMemo(()=>combine(project),[project]);
  const {sheets,current} = workspace;
  const paths = useMemo(()=>routes(sheets),[sheets]);
  const parts = useMemo(()=>allParts.filter(b=>b.menu===current),[allParts,current]);
  const tooLarge = allParts.reduce((sum,b)=>sum+b.w*b.h,0)>33554432;
  const canExport = !tooLarge && sheets.every(s=>page(allDesign,s.id).items.length>0 || page(allDesign,s.id).rest);
  const active = parts.find(b=>b.id===id) ?? parts[0];
  const design = useMemo(()=>page(allDesign,current),[allDesign,current]);
  const viewing = playing?.at(-1) ?? current;
  const shown = sheets.find(s=>s.id===viewing)!;
  const images = useMemo(() => {
    if (tab !== 1 || compare || tooLarge) return {};
    const image=shown.source ?? base;
    const urls = Object.fromEntries(shown.items.filter(b => (b.kind === "image" || b.kind === "button") && allDesign.items.some(item=>item.id===b.id))
      .map(b => [b.id, raster(image, b).toDataURL()]));
    if (page(allDesign,viewing).rest) {
      const key=playing ? restKey(viewing) : "rest";
      urls[key]=remainder(image,shown.items).toDataURL();
    }
    return urls;
  }, [base,shown,viewing,tab,allDesign.rest,!!playing,compare,tooLarge]);
  const review = parts.filter(b=>b.tentative || b.origin==="ocr");
  function switchPage(key:string) {
    switchTo(key); setCompare(false); setPlaying(null); pick(""); selectTab(1); setZoom(0); message("");
  }
  function createMenu() {
    if (!active || active.locked) return;
    const title = window.prompt("Name des neuen Untermenüs",active.name.slice(0,64));
    if (title===null) return;
    const next = submenu(base,workspace,active,title);
    if (commit(next)) {
      pick(next.sheets.at(-1)!.items[0].id); selectTab(1); setCompare(false); setZoom(0);
      message("„"+active.name+"“ öffnet jetzt „"+next.sheets.at(-1)!.name+"“. Zurück ist bereits eingerichtet.");
    }
  }
  function renameMenu() {
    const title=window.prompt("Menü umbenennen",sheet.name)?.trim().slice(0,64);
    if (title && title!==sheet.name) commit({current,sheets:sheets.map(s=>s===sheet ? {...s,name:title} : s)});
  }
  function deleteMenu() {
    if (current===home.id || !window.confirm("„"+sheet.name+"“ und alle Links dorthin entfernen? Andere Menüs bleiben erhalten.")) return;
    commit(withoutMenu(workspace,current)); pick(""); setCompare(false); selectTab(1);
  }
  function play() {
    selectTab(1); setZoom(0); setCompare(false); message("");
    setPlaying((paths.get(current) ?? [home.id,current]).slice(1).reduce(navigate,[home.id]));
  }
  function addButton() {
    const b = addControl(source,slices,"Neue Taste");
    if (update([...slices,b])) {pick(b.id); selectTab(1); setCompare(false);}
  }
  const checks = useMemo(() => sizes.map(s => inspectLayout(arrange(design, s.w, s.h), bg)), [design, bg]);
  const issues = checks[device];
  function edit(key: string, change: Partial<Slice>) {
    const old=slices.find(b=>b.id===key);
    if(old && (change.x!==undefined || change.y!==undefined) &&
      (change.w??old.w)===old.w && (change.h??old.h)===old.h && slices.some(b=>b.parent===key)){
      const family=new Set([key]);
      for(const id of family)for(const b of slices)if(b.parent===id)family.add(b.id);
      const members=slices.filter(b=>family.has(b.id));
      const dx=clamp((change.x??old.x)-old.x,-Math.min(...members.map(b=>b.x)),source.width-Math.max(...members.map(b=>b.x+b.w)));
      const dy=clamp((change.y??old.y)-old.y,-Math.min(...members.map(b=>b.y)),source.height-Math.max(...members.map(b=>b.y+b.h)));
      update(slices.map(b=>!family.has(b.id)?b:{...b,x:b.x+dx,y:b.y+dy}));
      return;
    }
    const next = slices.map(s => {
      if (s.id!==key) return s;
      const b={...s,...change};
      if (!interactive(b)) b.link=undefined;
      if (!b.replacement && (b.x!==s.x || b.y!==s.y || b.w!==s.w || b.h!==s.h || b.mask.key!==s.mask.key))
        b.swatches=sampleColors(source,b,b.mask.key).swatches;
      return b;
    });
    try { validateTree(next); } catch { message("Diese Zuordnung würde einen Kreis bilden."); return; }
    update(next);
  }
  function loadStructure(next:Slice[], name:string) {
    if (!next.length) throw new Error("Keine Elemente gefunden. Die aktuelle Auswahl bleibt erhalten.");
    if (!update(next)) return;
    pick(next[0].id);
    adapt(false); setRest(false); setCompare(false); setDevice(presets.length);
    selectTab(3); setZoom(0);
    message(name+" · "+next.length+" Elemente. Beschriftungen und Zuordnungen prüfen.");
  }
  function remove() {
    if (!active) return;
    const i = parts.indexOf(active);
    pick((parts[i + 1] ?? parts[i - 1])?.id ?? "");
    update(slices.filter(b => b.id !== active.id).map(b=>b.parent===active.id?{...b,parent:active.parent}:b));
  }
  function apply() {
    if (!active?.group) return;
    const { kind, ink, color, radius, mask, gradient, outline, weight, family } = active;
    update(parts.map(b => b.group !== active.group || b.locked ? b : { ...b, kind, link:interactive(active)?b.link:undefined, ink, color, radius, fontSize:active.fontSize,
      gradient,outline,weight,family,mask: { ...mask, strokes: b.mask.strokes } }));
    message("Typ, Farben, Rundung und Freistellung auf die Gruppe übertragen.");
  }
  function analyze(template?: Slice, auto = false) {
    job.current?.terminate();
    const worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
    job.current = worker;
    setBusy(template ? "Muster suchen …" : "Bild analysieren …");
    message("");
    const done = () => { worker.terminate(); job.current = null; setBusy(""); };
    worker.onerror = () => { done(); message("Analyse fehlgeschlagen. Manuelle Auswahl ist weiterhin möglich."); };
    worker.onmessage = ({ data }: MessageEvent<Detection>) => {
      done();
      if (data.error) { message(data.error); return; }
      if (template) {
        const matches = data.boxes.filter(b => !slices.some(s => Math.abs(s.x - b.x) < 3 && Math.abs(s.y - b.y) < 3 &&
          Math.abs(s.w - b.w) < 4 && Math.abs(s.h - b.h) < 4)).slice(0, limit - allParts.length);
        const next = matches.map(b => ({ ...template, ...b, id: slice(source, b).id, replacement:undefined, ref:undefined, parent:undefined, origin:"manual" as const,
          swatches:sampleColors(source,b,template.mask.key).swatches,
          mask: { ...template.mask, strokes: template.mask.strokes.map(stroke => ({ ...stroke,
            points: stroke.points.map(([x, y]): [number, number] => [x - template.x + b.x, y - template.y + b.y]) })) } }));
        if (allParts.length===limit) { message("Alle "+limit+" Plätze sind belegt."); return; }
        if (next.length && !update([...slices, ...next])) return;
        message(next.length ? next.length + " weitere Motive übernommen." : "Keine weiteren passenden Motive gefunden.");
        return;
      }
      setColors(data.colors);
      if (auto) setSettings({ ...settings, mode: data.mode });
      if (!slices.length) background(data.bg ?? "#161922");
      let items = data.boxes.map(b => slice(source, b, data.mode === "objects" ? data.bg : null, settings.threshold));
      if (!items.length) {
        if (!slices.length) items = [slice(source, { x: 0, y: 0, w: source.width, h: source.height })];
        message("Keine Einzelelemente erkannt. UI-Flächen wählen oder eine eigene Auswahl aufziehen.");
        if (!items.length) return;
      } else if (items.length === limit) message("Limit von 120 Elementen erreicht. Minimum erhöhen, um kleine Details auszublenden.");
      if (update(items)) pick(items[0].id);
    };
    const { width, height, data } = source;
    worker.postMessage({ pixels: { width, height, data }, options: settings, template, auto });
  }
  useEffect(() => {
    if (!initial) analyze(undefined, true);
    return () => job.current?.terminate();
  }, [base]);
  useEffect(() => {
    if (!visible || busy) return;
    function key(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase()==="s") {
        e.preventDefault(); save(); return;
      }
      if (playing) {
        if (e.key==="Escape") {
          e.preventDefault();
          if (playing.length>1) setPlaying(navigate(playing,"back")); else switchPage(viewing);
        }
        return;
      }
      if (e.target instanceof HTMLElement && e.target.matches("input,textarea,select,[contenteditable]")) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo(); else undo();
      } else if (active && !tab && e.key === "Delete") remove();
      else if (active && !tab && e.key.startsWith("Arrow")) {
        e.preventDefault();
        const step = e.shiftKey ? 10 : 1;
        edit(active.id, {
          x: clamp(active.x + (e.key === "ArrowRight" ? step : e.key === "ArrowLeft" ? -step : 0), 0, source.width - active.w),
          y: clamp(active.y + (e.key === "ArrowDown" ? step : e.key === "ArrowUp" ? -step : 0), 0, source.height - active.h),
        });
      }
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  async function run(title: string, task: () => Promise<void>) {
    setBusy(title);
    message("");
    try { await task(); } catch (error) { message((error as Error).message); }
    finally { setBusy(""); }
  }
  function save() {
    run("Projekt speichern …",async()=>download(fileName+".swissui",await writeProject(project)));
  }
  function html() {
    run("Spieltest erstellen …",async()=>download(fileName+"-Spieltest.html",await playable(base,allParts,allDesign,sources)));
  }
  function zip() {
    run("ZIP erstellen …", async () => download("Referenz-UI.zip", await bundle(base, allParts, allDesign, size, colors,sources)));
  }
  const ngroups = Math.max(0, ...parts.map(b => b.group));
  const fileName = base.name.replace(/\.[^.]+$/, "");
  return <>
    <header className="rs-head">
      <BrandMark alt="SwissUI"/>
      <button onClick={close}>‹ Studio</button>
      <strong>Image Studio</strong>
      <button onClick={() => { location.hash = "canvas"; }}>Design canvas</button>
      <div className="rs-tabs">
          {tabs.map((name, i) => <button key={i} aria-pressed={tab === i} disabled={i === 2 && !canExport}
          onClick={() => { setPlaying(null); selectTab(i); setCompare(false); setZoom(0); message(""); }}>
          <span>{i + 1}</span>{name}</button>)}
      </div>
      <button onClick={choose}>Open</button>
      <button title="Save project with original image (Ctrl+S)" onClick={save}>Save</button>
      <button className="primary" onClick={zip} disabled={!canExport}>React ZIP ↓</button>
    </header>
    <div className="rs-workspace">
      <aside className="rs-left">
        {playing ? <section>
          <strong>Playtest</strong>
          <small>Your path through the menus</small>
          {playing.map((key,i)=><button key={i} className="rs-step" aria-pressed={i===playing.length-1}
            onClick={()=>setPlaying(playing.slice(0,i+1))}>{i+1}　{sheets.find(m=>m.id===key)?.name}</button>)}
          <button onClick={()=>setPlaying([home.id])}>Restart</button>
        </section> : <>
        <section className="rs-menu">
          <div className="rs-line"><strong>Menüs · {sheets.length}</strong>
            <button onClick={renameMenu} title="Rename menu">Rename</button>
          </div>
          <select aria-label="Edit menu" value={current} onChange={e=>switchPage(e.target.value)}>
            {sheets.map((s,i)=><option key={s.id} value={s.id}>{i+1} · {s.name}{!paths.has(s.id)?" (ohne Weg)":""}</option>)}
          </select>
          <div className="rs-tools">
            <button onClick={addButton}>+ Button</button>
            {current!==home.id && <button onClick={deleteMenu}>Delete menu</button>}
          </div>
          {sheets.some(s=>!paths.has(s.id)) && <small>Vom Start aus fehlt ein Weg zu {sheets.filter(s=>!paths.has(s.id)).map(s=>s.name).join(", ")}. Wähle eine Taste und setze ihr Klickziel.</small>}
          {sheets.some(s=>!s.items.length && !page(allDesign,s.id).rest) && <small>Fill or delete empty menus before export.</small>}
        </section>
        {ownSource && (tab===0 || tab===3) && <AnalyzeControls source={source} run={run} load={loadStructure}/>}
        {tab === 0 && ownSource && <Options value={settings} set={setSettings} run={() => analyze()} />}
        {(tab===1 || tab===2) && <section>
          <strong>Layout</strong>
          <div className="rs-tools">
            <button aria-pressed={adaptive} onClick={() => { adapt(true); setCompare(false); }}>Responsive</button>
            <button aria-pressed={!adaptive} onClick={() => adapt(false)}>Original size</button>
          </div>
          {!adaptive && ownSource && <label><input type="checkbox" checked={rest} onChange={e => setRest(e.target.checked)} /> Keep the remainder of each screenshot</label>}
          {ownSource && <button disabled={!active || tooLarge} onClick={() => {
            selectTab(1); setDevice(presets.length); adapt(false); setRest(true); setCompare(true); setZoom(0);
          }}>Compare with reference at 1:1</button>}
          {design.rest && <small>Der Export enthält auch alle Bereiche ausserhalb der Ausschnitte. Im Vergleich sind abweichende Pixel rot markiert. Masken und Textänderungen bleiben aktiv.</small>}
          {compare && <button disabled={!canExport} onClick={()=>run("Stile messen und Rendering vergleichen …",async()=>{
            const result=await fit(source,parts,design);
            if(result.accept) update(result.items);
            message(result.accept?"Abweichende Pixel "+result.before.count+" → "+result.after.count+
              " · Farbfehler um "+Math.round((1-result.after.loss/result.before.loss)*100)+" % gesenkt.":"Keine messbare Verbesserung. Bisherige Fassung bleibt erhalten.");
          })}>Adjust styles automatically</button>}
          {compare && <button disabled={slices.some(b=>b.locked)} title={slices.some(b=>b.locked)?"Szene enthält geschützte Platzhalter.":undefined}
            onClick={() => update(slices.map(b => ({ ...b, mask: clean, replacement:undefined, origin:"manual",
            kind: ["label","button","action"].includes(b.kind) ? "button" : "image" })))}>
            Originalpixel in allen Ausschnitten
          </button>}
          {adaptive && <Range name="Abstand" min={0} max={40} value={gap} change={setGap} />}
          <label className="rs-line">Background <input type="color" value={bg} onChange={e => background(e.target.value)} /></label>
          <div className="rs-swatches">{colors.map(c => <button key={c} style={{ background: c }} title={c}
            aria-label={"Hintergrund " + c} onClick={() => background(c)} />)}</div>
          <small>{adaptive ? "Reihen umbrechen, Touch-Flächen vergrössern und lange Inhalte scrollen." :
            "Die Abstände und Proportionen der Vorlage beibehalten."}</small>
        </section>}
        {(tab===0 || tab===3) && <Library source={source} active={active} parts={parts} add={items=>{
          if (update([...slices,...items])) {pick(items[0].id);selectTab(0);}
        }}/>}
        <section>
          <div className="rs-line"><strong>Elemente · {parts.length}</strong><small>{ngroups} Gruppen</small></div>
          {review.length>0 && <button onClick={()=>{ pick(review[0].id);selectTab(0); }}>Erkennung prüfen · {review.length} offen</button>}
          {parts.map((b, i) => <button key={b.id} className="rs-item" aria-pressed={active === b}
            onClick={() => pick(b.id)}>
            <span>{i + 1}</span>
            {b.replacement?<img src={raster(source,b).toDataURL()} width="34" height="32" alt="" style={{objectFit:"contain"}}/>:<svg width="34" height="32" viewBox={[b.x, b.y, b.w, b.h].join(" ")}>
              <image href={source.url} width={source.width} height={source.height} />
            </svg>}
            <span>{b.parent?"↳ ":""}{b.name || b.id}<small>{b.tentative?"Prüfen · ":""}{b.link ? "→ "+(b.link==="back"?"Back":sheets.find(s=>s.id===b.link)?.name) : (b.role??b.kind)+" · "+b.w+" × "+b.h}</small></span>
            {b.group > 0 && <em>G{b.group}</em>}
          </button>)}
          {!parts.length && <small>Drag with a mouse or finger to select part of the image.</small>}
        </section></>}
      </aside>
      <main className="rs-center">
        <div className="rs-bar">
          {(!tab || tab===3) ? <><b title={source.name}>{fileName}</b><span>{source.width} × {source.height}</span></> :
            <><select aria-label="Device" value={device} onChange={e => { setDevice(+e.target.value); setCompare(false); }}>
              {sizes.map((s, i) => <option value={i} key={s.name}>{s.name} · {s.w} × {s.h}</option>)}
            </select></>}
          {compare && <button onClick={() => setCompare(false)}>Back</button>}
          <div className="spacer" />
          {playing ? <>
            <button disabled={playing.length===1} onClick={()=>setPlaying(navigate(playing,"back"))}>‹ Back</button>
            <button className="primary" onClick={()=>switchPage(viewing)}>End test</button>
          </> : <>
          {tab!==2 && <button className="primary" disabled={(!active && !design.rest) || tooLarge} onClick={play}>▶ Test</button>}
          <button disabled={!canUndo} onClick={undo} aria-label="Undo" title="Undo (Ctrl+Z)">↶</button>
          <button disabled={!canRedo} onClick={redo} aria-label="Redo" title="Redo (Ctrl+Shift+Z)">↷</button>
          {tab !== 2 && <Zoom value={zoom} change={setZoom} />}</>}
        </div>
        {tab===3 && <GuideBoard design={design} zoom={zoom}/>}
        {tab === 0 && <Stage source={source} slices={parts} active={active} pick={pick} zoom={zoom} commit={edit}
          add={b => { const s = slice(source, b); if(update([...slices, s])) pick(s.id); }} />}
        {tab === 1 && compare && !tooLarge && <Comparison source={source} parts={parts} design={design} zoom={zoom} />}
        {tab === 1 && !compare && !tooLarge && <>
          <Board w={size.w} h={size.h} zoom={zoom} phone>
            {playing ? <Mockup design={allDesign} images={images} path={playing}
              onPath={path=>{setPlaying(path); message("");}} onAction={key=>{
                const action=shown.items.find(b=>b.id===key);
                if (action && !action.link) message(action.name+" · Aktion "+key+" ausgelöst");
              }} /> :
              <Mockup design={design} images={images} onSelect={pick} active={active?.id} />}
          </Board>
          <div className="rs-bar rs-foot">
            <b aria-live="polite">{shown.name}</b>
            <span>{playing?"Spieltest":"Antippen zum Bearbeiten"}</span><div className="spacer" />
            <button disabled={!canExport} onClick={html}>Playtest HTML ↓</button>
            {playing ? <button onClick={()=>setPlaying([home.id])}>Home</button> :
            <button disabled={!active} onClick={() => run("PNG erstellen …", async () =>
              download("Mockup-" + size.name + ".png", await mockPNG(source, parts, design, size)))}>Mockup PNG ↓</button>}
          </div>
        </>}
        {tab === 2 && <>
          <pre className="rs-code">{code(allDesign)}</pre>
          <div className="rs-bar rs-foot"><b>ReferenceUI.tsx</b><div className="spacer" />
            <button onClick={() => run("Kopieren …", async () => {
              await navigator.clipboard.writeText(code(allDesign));
              message("Einstiegsdatei kopiert. Die weiteren Module und Bilder findest du im ZIP.");
            })}>Copy code</button>
          </div>
        </>}
      </main>
      <aside className="rs-right">
        {playing ? <section>
          <strong>{shown.name}</strong>
          <small>Tap a button or use Tab and Enter. Escape goes back one level.</small>
          {shown.items.filter(interactive).map(b=><span key={b.id} className="rs-event">{b.name}
            <small>→ {b.link==="back"?"Back":sheets.find(s=>s.id===b.link)?.name ?? "Aktion · "+b.id}</small>
          </span>)}
          {!shown.items.some(interactive) && <small>This menu has no buttons yet.</small>}
          <button onClick={()=>switchPage(viewing)}>Edit this menu</button>
        </section> : <>
        {tab!==2 && active && !active.locked && <section className="rs-menu">
          <strong>Klickziel · {active.name || active.id}</strong>
          <select aria-label="On tap" value={active.link??""}
            onChange={e=>edit(active.id,linkChange(active,e.target.value))}>
            <option value="">{interactive(active)?"Eigene Aktion (onAction)":"Keine Verknüpfung"}</option>
            {current!==home.id && <option value="back">‹ Back to previous menu</option>}
            {sheets.filter(s=>s.id!==current).map(s=><option key={s.id} value={s.id}>Öffnen · {s.name}</option>)}
          </select>
          <div className="rs-tools">
            <button onClick={createMenu}>+ Submenu</button>
            {active.link && active.link!=="back" && <button onClick={()=>switchPage(active.link!)}>Open destination</button>}
          </div>
          {!interactive(active) && <small>Set a click destination to turn this element into a button.</small>}
        </section>}
        {active && (active.tentative || active.origin==="ocr") && tab!==2 && <section>
          <strong>Erkennung prüfen · {review.length} offen</strong>
          <svg className="rs-original" viewBox={[active.x,active.y,active.w,active.h].join(" ")} aria-label="Original crop">
            <image href={source.url} width={source.width} height={source.height} />
          </svg>
          <input maxLength={100} aria-label="Correct detected text" value={active.name}
            onChange={e=>edit(active.id,{name:e.target.value,tentative:true,origin:"manual"})}/>
          <button onClick={()=>{
            const next=review[review.indexOf(active)+1] ?? review[0];
            edit(active.id,{tentative:false,origin:"manual"}); pick(next.id);
          }}>Bestätigen{review.length>1?" und weiter":""}</button>
        </section>}
        {(tab===1 || tab===2) && <section>
          <strong>Device check</strong>
          <div className="rs-devices">{presets.map((s, i) =>
            <button key={i} aria-pressed={i === device} onClick={() => { setDevice(i); setCompare(false); }}>
              {s.name} <em className={checks[i].length ? "bad" : ""}>{checks[i].length || "✓"}</em>
            </button>)}</div>
          <small>Checks buttons for 44 px size, 8 px spacing, text contrast and available space.</small>
          {issues.slice(0, showIssues ? undefined : 3).map(({ id: key, message: msg }, i) =>
            <button key={i} className="rs-issue" onClick={() => pick(key)}>{parts.find(b => b.id === key)?.name} · {msg}</button>)}
          {issues.length > 3 && <button onClick={() => toggleIssues(!showIssues)}>{showIssues ? "Weniger" : "Alle " + issues.length + " Hinweise"}</button>}
          {checks.slice(0,presets.length).some(a=>a.length>0) && <button onClick={() => {
            const result=repair(design,parts);
            if (result.best<result.before) {
              adapt(true); setCompare(false); setGap(result.gap); update(result.items);
              message("Auf fünf Geräten von "+result.before+" auf "+result.best+" Hinweise reduziert.");
            } else message("Keine Verbesserung durch automatischen Umbruch, Kontrast und Schriftanpassung.");
          }}>Optimize for five devices</button>}
        </section>}
        {tab===3 ? <BriefPanel source={source} design={design} active={active} edit={data=>active && edit(active.id,data)} run={run}/> : tab === 2 ? <section>
          <strong>Interactive prototype</strong>
          <p>All menus and visible artwork in one offline HTML file.</p>
          <button disabled={!canExport} onClick={html}>Playtest HTML ↓</button>
          <strong>React for web</strong>
          <p>Das ZIP enthält eine responsive React-Komponente, TypeScript, CSS, alle Ausschnitte, das Mockup und die Layoutdaten.</p>
          <button className="primary" onClick={zip} disabled={!canExport}>Download project</button>
          <strong>Roblox Studio</strong>
          <p>{adaptive?"Responsives UI mit automatischem Umbruch":"Ansicht „"+size.name+"“"} als neues Dokument mit lokalen PNGs speichern. Anschliessend kannst du React Luau exportieren.</p>
          <button onClick={() => run("Dokument speichern …", async () => open(await saveStudio(base, allParts, allDesign, size,sources), size))}
            disabled={!canExport}>Speichern &amp; im Studio öffnen</button>
          <small>Menu navigation is included. Upload the images separately and add your own actions.</small>
        </section> : active && <Inspector source={source} parts={parts} b={active} edit={data => edit(active.id, data)} geometry={!tab}
          message={message} remove={remove} search={() => analyze(active)} apply={apply} />}</>}
      </aside>
    </div>
    {tooLarge ? <button className="rs-toast" role="alert" onClick={() => selectTab(0)}>
      Ausschnitte zusammen über 32 Megapixel. Überlappende Bereiche verkleinern oder löschen.
    </button> : notice && <button className="rs-toast" role="status" onClick={() => message("")}>{notice}　×</button>}
    {busy && <div className="rs-busy" role="status"><strong>{busy}</strong>
      {job.current && <button onClick={() => { job.current?.terminate(); job.current = null; setBusy(""); }}>Cancel</button>}
    </div>}
  </>;
}

export default function Studio({ visible, ...props }: Props & { visible: boolean }) {
  const [loaded,setLoaded] = useState<{source:Source; initial?:Project} | null>(null);
  const source=loaded?.source;
  const [error, setError] = useState("");
  const [reading, setReading] = useState(false);
  const [batch,setBatch] = useState<Batch|null>(null);
  const [status,progress] = useState("");
  const controller=useRef<AbortController|null>(null);
  const pending=useRef<Screen[]>([]);
  function release() {
    pending.current.forEach(s=>URL.revokeObjectURL(s.source.url));
    pending.current=[];
  }
  function cancel() {
    generation.current++;controller.current?.abort();controller.current=null;
    release(); setBatch(null); setReading(false); setError("");
  }
  function accept() {
    if(!batch) return;
    try {
      const initial=batchProject(batch);
      pending.current=[];
      setLoaded({source:initial.source,initial}); setBatch(null); setError("");
    } catch(e){setError((e as Error).message);}
  }
  const input = useRef<HTMLInputElement>(null);
  const choose = () => input.current?.click();
  const generation = useRef(0);
  async function loadFiles(files:FileList) {
    const list=Array.from(files);
    if (!list.length || batch || reading) return;
    if(list.length===1) return load(list[0],list[0].name);
    if(list.length>32 || list.some(f=>/\.swissui$/i.test(f.name))) {
      setError("Bitte 2 bis 32 Screenshots oder ein einzelnes Projekt wählen.");return;
    }
    const n=++generation.current;
    const job=new AbortController();
    controller.current=job; setError(""); setReading(true);
    let area=0;
    const screens:Screen[]=[];
    pending.current=screens;
    try {
      for (const [i,file] of list.entries()) {
        progress("Menü "+(i+1)+" von "+list.length+" · "+file.name);
        const p=await decode(file,file.name);
        try {
          job.signal.throwIfAborted();
          area+=p.width*p.height;
          if(area>41943040) throw new Error("Zusammen maximal 40 Megapixel. Bitte kleinere Screenshots wählen.");
          const data=await readAnalysis(p,true,job.signal).catch(()=>({warning:"OCR nicht verfügbar. Formen und Symbole prüfen."}));
          job.signal.throwIfAborted();
          screens.push(scanScreen(p,data,i));
        } catch(e){ URL.revokeObjectURL(p.url);throw e; }
      }
      progress("Symbole und Menüinhalte lokal vergleichen …");
      try {
        await recognizeIcons(screens,job.signal);
      } catch {
        job.signal.throwIfAborted();
        for(const s of screens) {
          for(const b of s.buttons) delete b.prediction;
          s.warning="Bildmodell nicht verfügbar. Text- und Formvergleich bleiben aktiv. "+(s.warning??"");
        }
      }
      job.signal.throwIfAborted();
      if(n===generation.current) setBatch(linkScreens(screens));
    } catch(e) {
      if(n===generation.current) {release();setError((e as Error).message);}
    } finally {
      if(n===generation.current) {controller.current=null;setReading(false);}
    }
  }
  async function load(file: Blob, name: string, demo=false) {
    progress("Bild lesen …");
    const n = ++generation.current;
    setReading(true);
    setError("");
    try {
      const saved = /\.swissui$/i.test(name) ? await readProject(file) : undefined;
      const result = saved?.source ?? await decode(file, name);
      try {
        const initial = demo ? example(result) : saved;
        if (n === generation.current) setLoaded({source:result,initial});
        else URL.revokeObjectURL(result.url);
      } catch (e) { URL.revokeObjectURL(result.url); throw e; }
    } catch (err) { setError((err as Error).message); }
    finally { if (n === generation.current) setReading(false); }
  }
  useEffect(()=>()=>{generation.current++;controller.current?.abort();release();},[]);
  useEffect(() => () => {
    if(source) URL.revokeObjectURL(source.url);
    loaded?.initial?.sheets.forEach(s=>{if(s.source) URL.revokeObjectURL(s.source.url);});
  }, [source]);
  useEffect(() => {
    if (!visible) return;
    const paste = (e: ClipboardEvent) => {
      const files = e.clipboardData?.files;
      if (files?.length) { e.preventDefault(); loadFiles(files); }
    };
    window.addEventListener("paste", paste);
    return () => window.removeEventListener("paste", paste);
  }, [visible,batch,reading]);
  return <div className="rs" hidden={!visible} onDragOver={e => e.preventDefault()} onDrop={e => {
    e.preventDefault();
    loadFiles(e.dataTransfer.files);
  }}>
    <input type="file" multiple hidden ref={input} accept=".swissui,image/png,image/jpeg,image/webp,image/avif,image/bmp" onChange={e => {
      if (e.target.files) loadFiles(e.target.files);
      e.target.value = "";
    }} />
    <div style={{display:"contents"}} inert={!!batch || reading}>
    {source ? <Editor {...props} initial={loaded?.initial} key={source.url} visible={visible && !batch && !reading} source={source} choose={choose} /> : <>
      <header className="rs-head"><BrandMark alt="SwissUI"/><button onClick={props.close}>‹ Studio</button><strong>Image Studio</strong><button onClick={()=>{location.hash="canvas";}}>Design canvas</button></header>
      <main className="rs-start">
        <div>
          <div className="rs-example" aria-hidden="true">
            {["capacity", "currency", "feed"].map(name =>
              <span key={name}><img src={"/rui/asset?file=assets/icons/icon-" + name + "@256.png"} alt="" /></span>)}
          </div>
          <h1>Image to component</h1>
          <p>Drag menu screenshots here. Image Studio detects buttons and links matching menus.<br />Paste individual images and icon sheets with Ctrl+V.</p>
          <button className="primary" onClick={choose}>Open images or project</button>
          <button onClick={async () => {
            try {
              const res=await fetch("/rui/asset?file=assets/preview.png");
              if (!res.ok) throw new Error();
              await load(await res.blob(),"Abenteuer.png",true);
            } catch { setError("Menü-Beispiel konnte nicht geladen werden."); }
          }}>Menu example</button>
          <button onClick={async () => {
            try {
              const res = await fetch("/rui/asset?file=assets/preview.png");
              if (!res.ok) throw new Error();
              await load(await res.blob(), "Icon-Bogen.png");
            } catch { setError("Beispiel konnte nicht geladen werden."); }
          }}>Icon sheet</button>
          <small>PNG, JPG, WebP, AVIF, BMP or .swissui · Processed locally</small>
        </div>
      </main>
    </>}
    </div>
    {batch && <ScreenImport batch={batch} change={setBatch} cancel={cancel} accept={accept}/>}
    {reading && <div className="rs-busy" role="status"><strong>{status}</strong>
      {controller.current && <button onClick={cancel}>Cancel</button>}</div>}
    {error && <button role="alert" className="rs-toast" style={{zIndex:150}} onClick={() => setError("")}>{error}　×</button>}
  </div>;
}
