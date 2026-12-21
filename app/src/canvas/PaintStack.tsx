import { useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight, ChevronUp, Copy, Eye, EyeOff, Layers3, Plus, Trash2 } from "lucide-react";
import type { RuiDoc, RuiNode } from "../lib/rui.ts";
import { defaultPaint, meta, type Op } from "./model.ts";
import PaintEditor, { type Gradient } from "./PaintEditor.tsx";
import "./paintStack.css";

type Props = { node: RuiNode; doc: RuiDoc; commit: (ops: Op[]) => void; preview?: (ops: Op[]) => void };
type Pair = [number, number];
type Asset = { id: string; kind: string; name?: string };
type Picture = { asset: string; fit: string; position: Pair; tileSize: Pair };
type Common = { visible: boolean };
type Fill = Common & { opacity: number; blend: string } & (
  { type: "solid"; color: string } | { type: "gradient"; gradient: Gradient } | ({ type: "image" } & Picture)
);
type Effect = Common & (
  { type: "shadow" | "innerShadow"; color: string; opacity: number; blur: number; x: number; y: number; spread: number }
  | { type: "blur" | "backdropBlur"; radius: number }
  | { type: "brightness" | "contrast" | "saturate"; amount: number }
);
type Mask = Common & { invert: boolean } & (
  { type: "rectangle" | "ellipse"; center: Pair; scale: Pair; radius?: number }
  | { type: "polygon"; points: Pair[] }
  | { type: "gradient"; gradient: Gradient; mode: string }
  | ({ type: "image"; mode: string } & Picture)
);
type Stack = { fills?: Fill[]; effects?: Effect[]; mask?: Mask | null; opacity?: number; blend?: string };
const blends: Record<string, string> = { normal: "Normal", multiply: "Multiplizieren", screen: "Negativ multiplizieren",
  overlay: "Ineinanderkopieren", darken: "Abdunkeln", lighten: "Aufhellen", "color-dodge": "Farbig abwedeln",
  "color-burn": "Farbig nachbelichten", "hard-light": "Hartes Licht", "soft-light": "Weiches Licht",
  difference: "Differenz", exclusion: "Ausschluss", hue: "Farbton", saturation: "Sättigung", color: "Farbe", luminosity: "Luminanz" };
const types = { solid: "Farbe", gradient: "Verlauf", image: "Bild" };
const filters = { shadow: "Schatten", innerShadow: "Innenschatten", blur: "Ebenenunschärfe", backdropBlur: "Hintergrundunschärfe",
  brightness: "Helligkeit", contrast: "Kontrast", saturate: "Sättigung" };
const masks = { ellipse: "Ellipse", rectangle: "Rechteck", polygon: "Polygon", gradient: "Verlauf", image: "Bild" };
const imageDefaults = (asset: string): Picture => ({ asset, fit: "cover", position: [.5, .5], tileSize: [64, 64] });
const percent = (v: number) => Math.round(v * 1000) / 10;
const labelOf = (entry: Fill | Effect) => "blend" in entry ? types[entry.type] : filters[entry.type];

function Metric({ name, label, value, min = 0, max = 100, set }: {
  name: string; label: string; value: number; min?: number; max?: number; set: (value: number) => void;
}) {
  return <label className="ps-metric" title={name}><span>{label}</span>
    <input key={value} type="number" min={min} max={max} step="any" aria-label={name} defaultValue={value}
      onKeyDown={e => {
        if (e.key === "Escape") { e.currentTarget.value = String(value); e.currentTarget.blur(); }
        if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); }
      }}
      onBlur={e => {
        const input = e.currentTarget;
        const next = Number.isFinite(input.valueAsNumber) ? Math.max(min, Math.min(max, input.valueAsNumber)) : value;
        input.value = String(next);
        if (next !== value) set(next);
      }} /></label>;
}

function Blend({ value, set, label }: { value: string; set: (v: string) => void; label: string }) {
  return <select className="ps-select" aria-label={label} value={value} onChange={e => set(e.target.value)}>
    {Object.entries(blends).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
  </select>;
}

function PictureEditor({ data, assets, set }: { data: Picture; assets: Asset[]; set: (patch: Partial<Picture>) => void }) {
  const [x, y] = data.position ?? [.5, .5], [w, h] = data.tileSize ?? [64, 64];
  return <>
    <select className="ps-select" aria-label="Image source" value={data.asset} onChange={e => set({ asset: e.target.value })}>
      {assets.map(a => <option key={a.id} value={a.id}>{a.name ? a.name + " · " : ""}{a.id}</option>)}
    </select>
    <select className="ps-select" aria-label="Image mode" value={data.fit} onChange={e => set({ fit: e.target.value })}>
      <option value="cover">Fill</option><option value="contain">Fit</option>
      <option value="stretch">Stretch</option><option value="tile">Tile</option>
    </select>
    <div className="ps-grid">
      <Metric name="Bildposition X" label="X %" value={percent(x)} set={v => set({ position: [v/100, y] })}/>
      <Metric name="Bildposition Y" label="Y %" value={percent(y)} set={v => set({ position: [x, v/100] })}/>
      {data.fit === "tile" && <>
        <Metric name="Kachelbreite" label="W" value={w} min={1} max={8192} set={v => set({ tileSize: [v, h] })}/>
        <Metric name="Kachelhöhe" label="H" value={h} min={1} max={8192} set={v => set({ tileSize: [w, v] })}/>
      </>}
    </div>
  </>;
}

function ColourEditor({ value, change, gradientOnly }: { value: Gradient | string; gradientOnly?: boolean;
  change: (v: Gradient | string | null, final: boolean) => void }) {
  const [stop, pick] = useState(0);
  const [draft, setDraft] = useState<Gradient | string | null>(null);
  const paint = draft ?? value;
  return <PaintEditor selected={stop} select={pick} gradientOnly={gradientOnly} gradient={typeof paint === "string" ? null : paint}
    fill={typeof paint === "string" ? paint : null} onChange={(v, final) => { setDraft(final ? null : v); change(v, final); }}/>;
}

function IconButton({ label, click, disabled, children }: { label: string; click: () => void; disabled?: boolean; children: ReactNode }) {
  return <button type="button" className="sui-ps-btn" title={label} aria-label={label} disabled={disabled} onClick={click}>{children}</button>;
}

function Entries<T extends Fill | Effect>({ title, items, choices, limit, set, make, editor, noImage }: {
  title: string; items: T[]; choices: Record<string, string>; limit: number; noImage?: boolean;
  set: (items: T[], final?: boolean) => void; make: (kind: T["type"]) => T;
  editor: (item: T, replace: (item: T | null, final?: boolean) => void) => ReactNode;
}) {
  const [focus, select] = useState(-1);
  const selected = Math.min(items.length-1, focus);
  const [type, choose] = useState<T["type"]>(Object.keys(choices)[0] as T["type"]);
  function move(i: number, j: number) {
    const next = items.slice();
    next.splice(j, 0, ...next.splice(i, 1));
    set(next); select(j);
  }
  function replace(i: number, v: T | null, final = true) {
    const next = items.slice();
    if (v) next[i] = v;
    else { next.splice(i, 1); select(i - 1); }
    set(next, final);
  }
  return <section className="ps-section">
    <h4>{title}<small>{items.length} / {limit}</small></h4>
    <div className="ps-add">
      <select className="ps-select" aria-label={title + " · Typ"} value={type} onChange={e => choose(e.target.value as T["type"])}>
        {Object.entries(choices).map(([key, name]) => <option key={key} value={key} disabled={key === "image" && noImage}>{name}</option>)}
      </select>
      <IconButton label={title + " · Hinzufügen"} disabled={items.length >= limit || (type === "image" && noImage)}
        click={() => { set([...items, make(type)]); select(items.length); }}><Plus/></IconButton>
    </div>
    {items.map((item, i) => {
      const label = labelOf(item) + " " + (i+1);
      return <div className="ps-entry" key={i} data-active={selected === i}>
        <IconButton label={label + (item.visible === false ? " zeigen" : " ausblenden")}
          click={() => replace(i, { ...item, visible: item.visible === false })}>{item.visible === false ? <EyeOff/> : <Eye/>}</IconButton>
        <button type="button" className="sui-ps-name" title={label} aria-pressed={selected === i}
          onClick={() => select(selected === i ? -1 : i)}>
          {"blend" in item && <span style={{ background: item.type === "solid" ? item.color :
            item.type === "gradient" ? window.RobloxUIRenderer?.paintCss?.(item.gradient, 14, 14) : "#686982" }}/>}
          <b>{labelOf(item)}</b></button>
        <IconButton label={label + " nach oben"} disabled={i === items.length - 1} click={() => move(i, i+1)}><ChevronUp/></IconButton>
        <IconButton label={label + " nach unten"} disabled={!i} click={() => move(i, i-1)}><ChevronDown/></IconButton>
        <IconButton label={label + " duplizieren"} disabled={items.length >= limit} click={() => {
          const copy = items.slice(); copy.splice(i + 1, 0, structuredClone(item)); set(copy); select(i + 1);
        }}><Copy/></IconButton>
        <IconButton label={label + " entfernen"} click={() => replace(i, null)}><Trash2/></IconButton>
      </div>;
    }).reverse()}
    {items[selected] && <div className="ps-controls" key={selected + items[selected].type}>
      {editor(items[selected], (v, final) => replace(selected, v, final))}
    </div>}
  </section>;
}

function newEffect(type: Effect["type"]): Effect {
  if (type === "shadow" || type === "innerShadow") return { type, visible: true, color: "#000000", opacity: .25, x: 0, y: 4, blur: 12, spread: 0 };
  if (type === "blur" || type === "backdropBlur") return { type, visible: true, radius: 8 };
  return { type, visible: true, amount: 1.2 };
}
function EffectEditor({ effect: e, set }: { effect: Effect; set: (v: Effect) => void }) {
  if ("radius" in e) return <Metric name="Unschärferadius" label="Radius" value={e.radius} max={128} set={v => set({ ...e, radius: v })}/>;
  if ("amount" in e) return <Metric name="Stärke" label="Strength %" value={percent(e.amount)} max={500} set={v => set({ ...e, amount: v/100 })}/>;
  return <div className="ps-grid">
    <input type="color" aria-label="Effect color" key={e.color} defaultValue={e.color}
      onBlur={ev => { if (ev.target.value.toUpperCase() !== e.color) set({ ...e, color: ev.target.value }); }}/>
    <Metric name="Schatten-Deckkraft" label="α %" value={percent(e.opacity)} set={v => set({ ...e, opacity: v/100 })}/>
    <Metric name="Schatten X" label="X" value={e.x} min={-2048} max={2048} set={v => set({ ...e, x: v })}/>
    <Metric name="Schatten Y" label="Y" value={e.y} min={-2048} max={2048} set={v => set({ ...e, y: v })}/>
    <Metric name="Schattenunschärfe" label="Softness" value={e.blur} max={256} set={v => set({ ...e, blur: v })}/>
    <Metric name="Ausdehnung" label="Size" value={e.spread} min={-512} max={512} set={v => set({ ...e, spread: v })}/>
  </div>;
}

function newMask(type: Mask["type"], asset: string): Mask {
  const base = { visible: true, invert: false };
  if (type === "polygon") return { ...base, type, points: [[.5,0],[1,.5],[.5,1],[0,.5]] };
  if (type === "image") return { ...base, type, ...imageDefaults(asset), mode: "alpha" };
  if (type === "gradient") return { ...base, type, mode: "alpha", gradient: { ...defaultPaint("#FFFFFF"), angle: 90,
    stops: [{ at: 0, opacity: 1, color: "#FFFFFF" }, { at: 1, opacity: 0, color: "#000000" }] } };
  return { ...base, type, center: [.5,.5], scale: [1,1], ...(type === "rectangle" ? { radius: 20 } : {}) };
}

function MaskEditor({ mask: m, assets, set }: { mask?: Mask | null; assets: Asset[]; set: (v: Mask | null, final?: boolean) => void }) {
  return <section className="ps-section">
    <h4>Maske{m && <IconButton label="Remove mask" click={() => set(null)}><Trash2/></IconButton>}</h4>
    <select className="ps-select" aria-label="Mask type" value={m?.type || ""} onChange={e =>
      set(e.target.value ? newMask(e.target.value as Mask["type"], assets[0]?.id) : null)}>
      <option value="">No mask</option>
      {Object.entries(masks).map(([key, name]) => <option key={key} value={key} disabled={key === "image" && !assets.length}>{name}</option>)}
    </select>
    {m && <>
      <div className="ps-grid">
        <label><input type="checkbox" checked={m.visible !== false} onChange={e => set({ ...m, visible: e.target.checked })}/> Active</label>
        <label><input type="checkbox" checked={!!m.invert} onChange={e => set({ ...m, invert: e.target.checked })}/> Invert</label>
      </div>
      {"mode" in m && <select className="ps-select" aria-label="Mask channel" value={m.mode} onChange={e => set({ ...m, mode: e.target.value })}>
        <option value="alpha">Alpha</option><option value="luminance">Luminance</option>
      </select>}
      {"center" in m && <div className="ps-grid">
        {(["X","Y"] as const).map((axis,i) => <Metric key={axis} name={"Maskenzentrum " + axis} label={axis+" %"}
          value={percent(m.center[i])} min={-100} max={200} set={v => { const center: Pair = [...m.center]; center[i] = v/100; set({ ...m, center }); }}/>)}
        {(["B","H"] as const).map((axis,i) => <Metric key={axis} name={"Maskengrösse " + axis} label={axis+" %"}
          value={percent(m.scale[i])} min={.1} max={500} set={v => { const scale: Pair = [...m.scale]; scale[i] = v/100; set({ ...m, scale }); }}/>)}
        {m.type === "rectangle" && <Metric name="Maskenradius" label="Radius" value={m.radius || 0} max={8192}
          set={v => set({ ...m, radius: v })}/>}
      </div>}
      {m.type === "image" && <PictureEditor data={m} assets={assets} set={patch => set({ ...m, ...patch })}/>}
      {m.type === "gradient" && <ColourEditor gradientOnly value={m.gradient} change={(v, final) =>
        set(v && typeof v !== "string" ? { ...m, gradient: v } : null, final)}/>}
      {m.type === "polygon" && <>
        {m.points.map((p, i) => <div className="ps-point" key={i}>
          {["X","Y"].map((axis,j) => <Metric key={axis} name={`Punkt ${i+1} ${axis}`} label={axis+" %"}
            value={percent(p[j])} min={-100} max={200} set={v => {
              const points = structuredClone(m.points); points[i][j] = v/100; set({ ...m, points });
            }}/>)}
          <IconButton label={`Punkt ${i+1} entfernen`} disabled={m.points.length <= 3}
            click={() => set({ ...m, points: m.points.filter((_,j) => j !== i) })}><Trash2/></IconButton>
        </div>)}
        <button type="button" className="sui-ps-btn" disabled={m.points.length >= 64} onClick={() => {
          const a = m.points[0], b = m.points[m.points.length-1];
          set({ ...m, points: [...m.points, [(a[0]+b[0])/2, (a[1]+b[1])/2]] });
        }}><Plus/>Add point</button>
      </>}
      <p>The mask also affects child layers.</p>
    </>}
  </section>;
}

export default function PaintStack({ node, doc, commit, preview }: Props) {
  if (!/^(Frame|CanvasGroup|ScrollingFrame|TextLabel|TextButton|TextBox|ImageLabel|ImageButton|ViewportFrame)$/.test(node.className)
      || "component" in node) return null;
  const data = (meta(doc) as { stacks?: Record<string, Stack> }).stacks?.[node.id] ?? {};
  const fills = data.fills ?? [], effects = data.effects ?? [];
  const assets = ((doc.assets ?? []) as Asset[]).filter(a => ["image","spritesheet","animatedImage"].includes(a.kind));
  const count = fills.length + effects.length + Number(!!data.mask);
  function save(patch: Stack, final = true) {
    const ops: Op[] = [{ op: "paintStack", id: node.id, ...patch }];
    if (final) commit(ops); else preview?.(ops);
  }
  function newFill(type: Fill["type"]): Fill {
    const base = { visible: true, blend: "normal", opacity: .65 };
    if (type === "image") return { ...base, type, ...imageDefaults(assets[0]?.id), opacity: 1 };
    if (type === "gradient") return { ...base, type, gradient: defaultPaint("#8956FF") };
    return { ...base, type, color: "#9D87FF" };
  }
  return <details className="cv-extra sui-stack">
    <summary><ChevronRight size={14}/><Layers3 size={14}/>Füllstapel und Effekte{count > 0 && <small>{count}</small>}</summary>
    <section className="ps-section">
      <h4>Whole layer</h4>
      <div className="ps-mix">
        <Blend label="Layer blend mode" value={data.blend ?? "normal"} set={blend => save({ blend })}/>
        <Metric name="Ebenendeckkraft" label="%" value={percent(data.opacity ?? 1)} set={v => save({ opacity: v/100 })}/>
      </div>
      <p>Preview and PNG include all effects. Roblox uses the native base fill.</p>
    </section>
    <Entries<Fill> title="Fills" items={fills} choices={types} noImage={!assets.length} make={newFill}
      limit={16} set={(fills, final) => save({ fills }, final)} editor={(item, replace) => <>
        <div className="ps-mix">
          <Blend label="Fill blend mode" value={item.blend} set={blend => replace({ ...item, blend })}/>
          <Metric name="Fülldeckkraft" label="%" value={percent(item.opacity)} set={v => replace({ ...item, opacity: v/100 })}/>
        </div>
        {item.type === "image" ? <PictureEditor data={item} assets={assets} set={patch => replace({ ...item, ...patch })}/> :
          <ColourEditor value={item.type === "solid" ? item.color : item.gradient} change={(v, final) => {
            const base = { visible:item.visible, opacity:item.opacity, blend:item.blend };
            replace(v === null ? null : typeof v === "string" ? { ...base, type: "solid", color: v }
              : { ...base, type: "gradient", gradient: v }, final);
          }}/>}
      </>}/>
    {!assets.length && <p>Import an image first to use it as a fill or mask.</p>}
    <MaskEditor mask={data.mask} assets={assets} set={(mask, final) => save({ mask }, final)}/>
    <Entries<Effect> title="Effects" items={effects} choices={filters} make={newEffect}
      limit={12} set={(effects, final) => save({ effects }, final)}
      editor={(item, replace) => <EffectEditor effect={item} set={v => replace(v)}/>}/>
  </details>;
}
