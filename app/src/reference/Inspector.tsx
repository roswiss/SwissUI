import { useLayoutEffect, useRef, useState, type PointerEvent } from "react";
import { bound, clean, cut, hexAt, palette, trim, smartMask, type Mask, type Stroke } from "./pixels";
import { isSurface } from "./layout";
import { png, raster, type Slice, type Source } from "./model";
import { download } from "../lib/zip";

export function Range({ name, value, min, max, change }: {
  name: string; value: number; min: number; max: number; change: (n: number) => void;
}) {
  return <label className="rs-range"><span>{name}</span><input type="range" min={min} max={max} value={value}
    onChange={e => change(+e.target.value)} /><output>{value}</output></label>;
}

function MaskPreview({ source, b, change }: { source: Source; b: Slice; change: (m: Partial<Mask>) => void }) {
  const [tool, setTool] = useState<"pick" | "erase" | "restore">("pick");
  const [brush, setBrush] = useState(8);
  const [zoom, setZoom] = useState(1);
  const ref = useRef<HTMLCanvasElement>(null);
  const stroke = useRef<Stroke | null>(null);
  const [live, setLive] = useState<Stroke | null>(null);
  useLayoutEffect(() => {
    const mask = live ? { ...b.mask, strokes: [...b.mask.strokes, live] } : b.mask;
    ref.current!.getContext("2d")!.putImageData(new ImageData(cut(source, b, mask), b.w, b.h), 0, 0);
  }, [source, b, live]);
  function move(e: PointerEvent<HTMLCanvasElement>) {
    const line = stroke.current;
    if (!line || !e.isPrimary) return;
    const r = e.currentTarget.getBoundingClientRect();
    const x = Math.floor((e.clientX - r.left) * b.w / r.width), y = Math.floor((e.clientY - r.top) * b.h / r.height);
    if (x < 0 || y < 0 || x >= b.w || y >= b.h) return;
    if (tool === "pick") {
      change({ key: hexAt(source.data, ((y + b.y) * source.width + x + b.x) * 4) });
      stroke.current = null;
      return;
    }
    line.points.push([x + b.x, y + b.y]);
    setLive({ ...line });
  }
  return <>
    <div className="rs-checks rs-cutout">
      <div style={{ width: zoom * 100 + "%", height: zoom * 100 + "%" }}>
        <canvas width={b.w} height={b.h} ref={ref} aria-label="Edit cutout"
          style={{ imageRendering: zoom > 1 ? "pixelated" : "auto", width: "min(100cqw, " + (100 * b.w / b.h) + "cqh)", height: "auto" }}
          onPointerDown={e => {
            if (!e.isPrimary || e.button !== 0) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            stroke.current = { restore: tool === "restore", size: brush, points: [] };
            move(e);
          }} onPointerMove={move} onPointerUp={() => {
            if (stroke.current) change({ strokes: [...b.mask.strokes, stroke.current] });
            stroke.current = null;
            setLive(null);
          }} onPointerCancel={() => { stroke.current = null; setLive(null); }} />
      </div>
    </div>
    <div className="rs-tools">
      <button aria-pressed={tool === "pick"} onClick={() => setTool("pick")}>Eyedropper</button>
      <button aria-pressed={tool === "erase"} onClick={() => setTool("erase")}>Eraser</button>
      <button aria-pressed={tool === "restore"} onClick={() => setTool("restore")}>Restore brush</button>
      <select value={zoom} aria-label="Mask zoom" onChange={e => setZoom(+e.target.value)}>
        {[1, 2, 4, 8].map(v => <option key={v} value={v}>{v}×</option>)}
      </select>
    </div>
    {tool === "pick" ? <small>Tap the color to remove in the preview.</small> :
      <Range name="Pinsel in px" min={1} max={80} value={brush} change={setBrush} />}
  </>;
}

export function Inspector({ source, b, edit, remove, search, apply, message, geometry, parts }: {
  parts: Slice[];
  source: Source; b: Slice; edit: (data: Partial<Slice>) => void; remove: () => void;
  search: () => void; apply: () => void; message: (text: string) => void; geometry: boolean;
}) {
  const mask = b.mask;
  const change = (next: Partial<Mask>) => edit({ mask: { ...mask, ...("key" in next?{matte:undefined}:{}), ...next } });
  return <>
    <section>
      <div className="rs-line">
        <input aria-label="Name and label" type="text" maxLength={100} value={b.name} placeholder="Label"
          onChange={e => edit({ name: e.target.value, origin:"manual" })} />
        <button title="Delete element" aria-label="Delete element" onClick={remove}>×</button>
      </div>
      <label className="rs-line">Typ
        <select value={b.kind} disabled={b.locked} onChange={e => edit({ kind: e.target.value as Slice["kind"], origin:"manual" })}>
          <option value="image">Image</option><option value="button">Image button</option>
          <option value="text">Text</option><option value="label">Text button</option>
          <option value="panel">Solid</option><option value="action">Content button</option>
        </select>
      </label>
      <label className="rs-line">Gehört zu
        <select value={b.parent??""} onChange={e=>edit({parent:e.target.value||undefined})}>
          <option value="">Root layer</option>
          {parts.filter(p=>p.id!==b.id && isSurface(p)).map(p=><option value={p.id} key={p.id}>{p.name}</option>)}
        </select>
      </label>
      <label className="rs-line">Role<input type="text" value={b.role??""} maxLength={50} placeholder="e.g. Icon" onChange={e=>edit({role:e.target.value})} /></label>
      {b.origin==="ocr" && <small>OCR suggestion · Check the text and role.</small>}
      {b.locked && <small>Placeholder for a protected design. Describe an original subject in the brief.</small>}
      {isSurface(b) && <>
        <label>Solid <input type="color" value={b.color} onChange={e=>edit({color:e.target.value})} /></label>
        <Range name="Ecken" min={0} max={100} value={b.radius} change={radius=>edit({radius})} />
        {b.gradient && <label className="rs-line">Gradient <input type="color" value={b.gradient.end}
          onChange={e=>edit({gradient:{axis:b.gradient!.axis,end:e.target.value}})}/>
          <button onClick={()=>edit({gradient:undefined})}>Off</button></label>}
        {b.outline && <label className="rs-line">Kontur {b.outline.width} px
          <input type="color" value={b.outline.color} onChange={e=>edit({outline:{width:b.outline!.width,color:e.target.value}})}/>
          <button onClick={()=>edit({outline:undefined})}>Off</button></label>}
      </>}
      {(b.kind === "label" || b.kind === "text") && <>
        <div className="rs-line">
          <label>Font <input type="color" value={b.ink} onChange={e => edit({ ink: e.target.value })} /></label>
        </div>
        <Range name="Schrift" min={8} max={96} value={b.fontSize??16} change={fontSize=>edit({fontSize})} />
        <select aria-label="Font family" value={b.family??"system-ui"} onChange={e=>edit({family:e.target.value as Slice["family"]})}>
          <option>system-ui</option><option>Arial</option><option>Georgia</option>
        </select>
        <small>The name replaces the image content as editable text.</small>
      </>}
      {geometry && <div className="rs-coords">
        {(["x", "y", "w", "h"] as const).map((k, i) => <label key={k}>{["X", "Y", "Breite", "Höhe"][i]}
          <input type="number" key={b.id + k + b[k]} defaultValue={b[k]} min={i < 2 ? 0 : 1}
            onKeyDown={e => { if (e.key === "Enter") e.currentTarget.blur(); }}
            onBlur={e => {
              if (e.target.value) edit(bound({ ...b, [k]: +e.target.value }, source));
              e.target.value = String(b[k]);
            }} /></label>)}
      </div>}
      {b.group > 0 && <button onClick={apply}>Stil auf Gruppe {b.group} anwenden</button>}
    </section>
    {b.replacement && <section>
      <strong>Replacement artwork</strong>
      <img className="rs-checks" alt={b.name} src={raster(source,b).toDataURL()} style={{width:"100%",maxHeight:220,objectFit:"contain"}}/>
      <button onClick={()=>edit({replacement:undefined})}>Back to crop</button>
    </section>}
    {geometry && !b.locked && !b.replacement && <>
      <section>
        <div className="rs-line"><strong>Cut out</strong>
          <button onClick={() => edit({ mask: clean })}>Reset</button></div>
        <MaskPreview key={b.id} source={source} b={b} change={change} />
        <button onClick={()=>edit({mask:{...smartMask(source,b),strokes:mask.strokes}})}>Isolate gradient and shadow</button>
        {mask.matte && <small>Background estimated from four corners. Leave some margin around the subject.</small>}
        <div className="rs-line">
          <label><input type="checkbox" checked={!!mask.key} onChange={e =>
            change({ key: e.target.checked ? palette(source, b, true)[0] ?? "#ffffff" : null })} /> Remove border</label>
          <input type="color" aria-label="Remove background color" value={mask.key ?? "#ffffff"} onChange={e => change({ key: e.target.value })} />
        </div>
        {mask.key && <>
          <Range name="Toleranz" min={0} max={150} value={mask.tolerance} change={tolerance => change({ tolerance })} />
          <Range name="Weiche Kante" min={0} max={120} value={mask.soft} change={soft => change({ soft })} />
          <label><input type="checkbox" checked={mask.holes} onChange={e => change({ holes: e.target.checked })} /> Include inner areas</label>
        </>}
        <div className="rs-line">
          <button onClick={() => {
            const box = trim(cut(source, b, mask), b);
            if (box) edit(box);
            else message("Die Maske ist leer. Toleranz reduzieren oder Farbe ändern.");
          }}>Trim tightly</button>
          <button onClick={async () => download(b.id + ".png", await png(raster(source, b)))}>PNG ↓</button>
        </div>
      </section>
      <section>
        <button onClick={search}>Find similar items</button>
        <small>Searches for the same size. Set the tolerance under Detection.</small>
      </section>
    </>}
  </>;
}
