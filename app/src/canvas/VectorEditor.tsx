import { useLayoutEffect, useMemo, useRef, useState, type PointerEvent, type MouseEvent } from "react";
import { Minus, Plus, Trash2, Expand, Minimize2, Unlink, RotateCcw, GitBranch, PenLine, Link, Merge, Scissors, X } from "lucide-react";
import type { RuiDoc, RuiNode } from "../lib/rui";
import { clamp, round, type Op, type Point } from "./model";
import { editScene, parseVector, nearestSegment, type Subpath, type VectorAction } from "./vectorGeometry.mjs";
import { renderVector } from "./vectorRender.mjs";
import "./vector.css";

type Brush = string | { type: "linear" | "radial"; points: number[]; stops: [number, string][] };
type Shape = {
  type: "path" | "polygon" | "star" | "line" | "ellipse" | "rect";
  box?: [number, number, number, number]; d?: string; sides?: number; inner?: number; radius?: number;
};
type Layer = Shape & {
  name?: string; opacity?: number; angle?: number; clipSource?: number; clip?: Shape; blend?: string; blur?: number;
  shadow?: { color: string; x?: number; y?: number; blur?: number };
  fill?: Brush | null; rule?: CanvasFillRule;
  stroke?: { color: Brush; width: number; cap?: CanvasLineCap; join?: CanvasLineJoin; dash?: number[] } | null;
};
type Scene = { width: number; height: number; layers: Layer[] };
type Props = { doc: RuiDoc; node: RuiNode; commit: (ops: Op[]) => void };
const names = { path: "Pfad", polygon: "Polygon", star: "Stern", line: "Linie", ellipse: "Ellipse", rect: "Rechteck" };

function rotate(p: Point, angle: number): Point {
  return { x: p.x * Math.cos(angle) - p.y * Math.sin(angle), y: p.x * Math.sin(angle) + p.y * Math.cos(angle) };
}

function Numeric({ name, value, set, min = -1e6, max = 1e6, integer = false }: {
  name: string; value: number; set: (v: number) => void; min?: number; max?: number; integer?: boolean;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  return <label className="sui-vector-number">{name}
    <input aria-label={name === "X" || name === "Y" ? "Punkt " + name : name} inputMode="decimal" value={draft ?? round(value)}
      onFocus={e => e.currentTarget.select()} onChange={e => setDraft(e.target.value)}
      onKeyDown={e => {
        e.stopPropagation();
        if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); }
        if (e.key === "Escape") setDraft(null);
      }}
      onBlur={() => {
        if (draft?.trim()) {
          const n = Number(draft.replace(",", "."));
          const next = clamp(integer ? Math.round(n) : round(n), min, max);
          if (Number.isFinite(n) && next !== value) set(next);
        }
        setDraft(null);
      }} />
  </label>;
}

function ColorRow({ name, value, change, removable }: {
  name: string; value: Brush | null; change: (v: string | null) => void; removable: boolean;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const action = name + (value === null ? " hinzufügen" : " entfernen");
  const hex = typeof value === "string" && /^#[a-f\d]{6}([a-f\d]{2})?$/i.test(value) ? value : "";
  return <div className="sui-vector-row">
    <span>{name}</span>
    {typeof value === "string" ? <div className="sui-vector-color">
      <input type="color" key={value} defaultValue={hex.slice(0, 7) || "#FFFFFF"} aria-label={name + " wählen"}
        ref={el => {
          if (!el) return;
          const finish = () => change(el.value + hex.slice(7));
          el.addEventListener("change", finish);
          return () => el.removeEventListener("change", finish);
        }} />
      <input aria-label={name + " als Hexwert"} spellCheck={false} value={draft ?? value} onChange={e => setDraft(e.target.value)}
        onFocus={e => e.currentTarget.select()} onKeyDown={e => {
          e.stopPropagation();
          if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); }
          if (e.key === "Escape") setDraft(null);
        }} onBlur={() => {
          const raw = draft?.trim().replace(/^#/, "");
          if (raw && /^(?:[a-f\d]{3}|[a-f\d]{6}|[a-f\d]{8})$/i.test(raw))
            change("#" + (raw.length === 3 ? raw.replace(/./g, "$&$&") : raw).toUpperCase());
          setDraft(null);
        }} />
    </div> : <small>{value === null ? "Keine" : "Verlauf"}</small>}
    <button type="button" title={action} aria-label={action} disabled={value !== null && !removable}
      onClick={() => change(value === null ? "#9D87FF" : null)}>
      {value === null ? <Plus /> : <Minus />}
    </button>
  </div>;
}

type Grip = "in" | "out";
type Tool = "connect" | "weld" | "branch" | "append" | "subpath";
type Address = { path: number; index: number; side?: Grip };
type Gesture = Address & { id: number; start: Point; origin: Point; current: Point };
const tools = {
  connect: "Zweiten Knoten für eine Verbindung anklicken",
  weld: "Zielknoten anklicken, um ihn hier zu verschweissen",
  branch: "Endpunkt der Abzweigung in die Vorschau setzen",
  append: "Nächsten Punkt in die Vorschau setzen",
  subpath: "Startpunkt des Teilpfads setzen",
};
const blends = { union: "Vereinigen", subtract: "Abziehen", intersect: "Schnittmenge", exclude: "Ausschliessen" };

function pathsOf(layer: Layer): Subpath[] {
  if (layer.type !== "path") return [];
  try { return parseVector(layer); } catch { return []; }
}

function Editor({ scene, save }: { scene: Scene; save: (next: Scene) => void }) {
  const [selected, select] = useState(0);
  const [cursor, setCursor] = useState<Address>({path: 0, index: 0});
  const [drag, setDrag] = useState<Gesture | null>(null);
  const [tool, setTool] = useState<Tool>();
  const [start, setStart] = useState<Point>();
  const [error, setError] = useState("");
  const [previewError, setPreviewError] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const canvas = useRef<HTMLCanvasElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const index = Math.min(selected, scene.layers.length - 1);
  const layer = scene.layers[index];
  const paths = useMemo(() => pathsOf(layer), [layer]);
  const part = clamp(cursor.path, 0, Math.max(0, paths.length - 1));
  const path = paths[part];
  const at = clamp(cursor.index, 0, Math.max(0, (path?.points.length ?? 1) - 1));
  const point = path?.points[at];
  const side = cursor.side && point?.[cursor.side] ? cursor.side : undefined;
  const grip = side ? point[side] : point;
  const angle = (layer.angle ?? 0) * Math.PI / 180;
  const { width, height } = scene;
  const [x, y, w, h] = layer.box ?? [0, 0, width, height];
  const cx = x + w / 2, cy = y + h / 2;
  const stroke = layer.stroke;
  const fill = layer.fill === undefined ? "#FFFFFF" : layer.fill;
  const star = layer.type === "star";
  const masked = scene.layers.some(l => l.clipSource === index);
  const last = path && at === path.points.length - 1;
  const edge = path && last && !path.closed ? at - 1 : at;
  const next = path?.points[(edge + 1) % path.points.length];
  const curved = path && !!(path.points[edge].out || next.in);
  const active = { path: part, index: at };
  const connecting = tool === "connect" || tool === "weld";
  const layerName = (l: Layer, i: number) => (i + 1) + " · " + (l.name || names[l.type]);
  function cancel() { setTool(undefined); setStart(undefined); setDrag(null); }
  function reset(i: number) { select(i); cancel(); setCursor({ path: 0, index: 0 }); setError(""); }
  function edit(values: Partial<Layer>) {
    const layers = scene.layers.slice();
    layers[index] = { ...layer, ...values };
    save({ ...scene, layers });
  }
  function run(action: VectorAction, focus?: Address) {
    try {
      const changed = editScene(scene, [{ layer: index, ...active, ...action }]);
      save(changed);
      if (focus) setCursor(focus);
      setError("");
      cancel();
      return true;
    } catch (e) { setError((e as Error).message); return false; }
  }
  function choose(t: Tool) {
    cancel();
    if (tool !== t) setTool(t);
  }
  function motion(ref: Address, p: Point): VectorAction {
    return { action: ref.side ? "handle" : "move", layer: index, path: ref.path,
      index: ref.index, side: ref.side, x: p.x, y: p.y };
  }
  function world(p: Point) {
    const q = rotate({ x: p.x - cx, y: p.y - cy }, angle);
    return { x: q.x + cx, y: q.y + cy };
  }
  const current = useMemo(() => {
    if (!drag) return scene;
    try { return editScene(scene, [motion(drag, drag.current)]); }
    catch { return scene; }
  }, [scene, drag, index]);
  const visible = useMemo(() => current === scene ? paths : pathsOf(current.layers[index]), [current, scene, paths, index]);
  const anchor = visible[part]?.points[at];
  const coordinates = drag?.current ?? grip;
  // Das Koordinatensystem bleibt während des Ziehens fest. Auch ausserhalb des
  // Zeichenrahmens liegende Griffe sind nach dem Loslassen wieder erreichbar.
  const extents = [point, point?.in, point?.out].filter((p): p is Point => !!p).map(world);
  const left = Math.min(0, ...extents.map(p => p.x)), top = Math.min(0, ...extents.map(p => p.y));
  const frameW = Math.max(width, ...extents.map(p => p.x)) - left;
  const frameH = Math.max(height, ...extents.map(p => p.y)) - top;
  const zoom = Math.min(216 / frameW, 158 / frameH);
  const pos = (p: Point) => ({ left: (p.x - left) * 100 / frameW + "%", top: (p.y - top) * 100 / frameH + "%" });
  function position(e: PointerEvent<HTMLButtonElement>, gesture: Gesture) {
    const bounds = canvas.current!.getBoundingClientRect();
    const delta = rotate({ x: (e.clientX - gesture.start.x) * width / bounds.width,
      y: (e.clientY - gesture.start.y) * height / bounds.height }, -angle);
    return { x: round(gesture.origin.x + delta.x), y: round(gesture.origin.y + delta.y) };
  }
  function local(e: MouseEvent) {
    const r = canvas.current!.getBoundingClientRect();
    const p = rotate({x:(e.clientX - r.left) * width / r.width - cx, y:(e.clientY - r.top) * height / r.height - cy}, -angle);
    return {x:round(p.x+cx), y:round(p.y+cy)};
  }
  useLayoutEffect(() => {
    if (expanded) dialog.current?.showModal();
  }, [expanded]);
  useLayoutEffect(() => {
    try { renderVector(current, canvas.current!); setPreviewError(false); }
    catch { setPreviewError(true); }
  }, [current, expanded]);
  function place(e: MouseEvent) {
    const p = local(e);
    if (tool === "subpath") {
      if (!start) { setStart(p); return; }
      if (start.x === p.x && start.y === p.y) return;
      run({action:"subpath", d:"M " + start.x + " " + start.y + " L " + p.x + " " + p.y},
        {path:paths.length,index:1});
    } else if (tool === "branch") run({action:"branch",...p}, {path:paths.length,index:1});
    else if (tool === "append") run({action:"append",...p}, {path:part,index:path.points.length});
    else if (e.detail === 2 && !tool) {
      const hit = nearestSegment(paths,p);
      if (!hit || hit.t <= .001 || hit.t >= .999 ||
        hit.distance * canvas.current!.getBoundingClientRect().width / width > 10) return;
      run({action:"split", path:hit.path, index:hit.index, t:hit.t}, {path:hit.path,index:hit.index+1});
    }
  }
  function handle(ref: Address, p: Point) {
    const i = ref.index, k = ref.path, q = world(p);
    const chosen = k === part && i === at && ref.side === side;
    const held = drag && drag.path === k && drag.index === i && drag.side === ref.side;
    if (ref.side && !held && anchor && anchor.x === p.x && anchor.y === p.y) return null;
    if (!held && (q.x < left-.001 || q.y < top-.001 || q.x > left+frameW+.001 || q.y > top+frameH+.001)) return null;
    const label = ref.side ? (ref.side === "in" ? "Eingehender Griff" : "Ausgehender Griff") :
      "Pfadpunkt " + (i+1) + (paths.length > 1 ? " · Teilpfad " + (k+1) : "");
    function activate() {
      if (connecting && !ref.side) {
        run({action:tool!, targetPath:k, targetIndex:i});
      } else setCursor(ref);
    }
    return <button key={k + "-" + i + "-" + ref.side} type="button" aria-label={label} title={label}
      aria-pressed={chosen} className="sui-vector-handle" data-grip={ref.side} data-part={k === part ? "current" : "other"}
      data-linked={!ref.side && visible[k].points[i].link ? "true" : undefined} style={pos(q)}
      onClick={e => { e.stopPropagation(); if (e.detail === 0) activate(); }}
      onPointerDown={e => {
        if (!e.isPrimary || e.button !== 0) return;
        e.stopPropagation();
        activate();
        if (connecting) return;
        cancel();
        e.currentTarget.setPointerCapture(e.pointerId);
        setDrag({...ref, start:{x:e.clientX,y:e.clientY}, current:p, origin:p, id:e.pointerId});
      }}
      onPointerMove={e => {
        if (held && drag.id === e.pointerId) setDrag({...drag,current:position(e,drag)});
      }}
      onPointerUp={e => {
        if (!held || drag.id !== e.pointerId) return;
        setDrag(null);
        if (e.clientX !== drag.start.x || e.clientY !== drag.start.y) run(motion(ref,position(e,drag)));
      }}
      onLostPointerCapture={() => setDrag(null)}
      onKeyDown={e => {
        const step = e.shiftKey ? 10 : 1;
        const dx = e.key === "ArrowRight" ? step : e.key === "ArrowLeft" ? -step : 0;
        const dy = e.key === "ArrowDown" ? step : e.key === "ArrowUp" ? -step : 0;
        if (e.key === "Escape") cancel();
        else if (dx || dy) run(motion(ref,{x:round(p.x+dx),y:round(p.y+dy)}),ref);
        else return;
        e.preventDefault();
        e.stopPropagation();
      }} />;
  }
  function addShape(type: string) {
    if (!type) return;
    const shape = {type, box:[width*.18,height*.18,width*.64,height*.64],fill:"#9D87FF"};
    if (run({action:"addLayer",shape})) reset(scene.layers.length);
  }
  const body = <>
    <div className="sui-vector-title">Vektor
      <small>{width} × {height}</small>
      <button type="button" title={expanded ? "Verkleinern" : "Vergrössern"} aria-label={expanded ? "Verkleinern" : "Vergrössern"}
        onClick={() => {cancel(); setExpanded(!expanded);}}>{expanded ? <Minimize2 /> : <Expand />}</button>
    </div>
    <div className="sui-vector-preview" data-draw={tool ? "true" : undefined}>
      <div style={{width:expanded ? "min(100cqw, " + (100*frameW/frameH) + "cqh)" : frameW * zoom,
        maxWidth:"100%",aspectRatio:frameW + "/" + frameH}}
        onClick={place} title={path ? "Segment durch Doppelklick teilen" : undefined}>
        <canvas ref={canvas} width={width} height={height} aria-label="Vector preview"
          style={{ ...pos({x:0,y:0}),width:width*100/frameW+"%",height:height*100/frameH+"%" }} />
        {path && <svg className="sui-vector-curves" viewBox={[left,top,frameW,frameH].join(" ")} aria-hidden="true">
          <path d={current.layers[index].d} transform={"rotate(" + (layer.angle ?? 0) + " " + cx + " " + cy + ")"}
            fill="none" vectorEffect="non-scaling-stroke" stroke="#b2a6ff" strokeWidth=".85" />
          {anchor && [anchor.in,anchor.out].map((g,i)=>g && <line key={i} x1={world(anchor).x} y1={world(anchor).y}
            x2={world(g).x} y2={world(g).y} stroke="#d5c9ff" strokeWidth="1.3" vectorEffect="non-scaling-stroke"/>)}
        </svg>}
        {start && <i className="sui-vector-start" style={pos(world(start))} />}
        {visible.map((s,k) => s.points.length > 512 && k === part
          ? s.points[at] && handle({path:k,index:at},s.points[at])
          : s.points.length <= 512 && s.points.map((p,i)=>handle({path:k,index:i},p)))}
        {!connecting && anchor?.in && handle({...active,side:"in"},anchor.in)}
        {!connecting && anchor?.out && handle({...active,side:"out"},anchor.out)}
      </div>
    </div>
    <div className="sui-vector-options">
      {previewError && <small role="alert">Preview unavailable.</small>}
      {error && <small role="alert">{error}</small>}
      {tool && <div className="sui-vector-row sui-vector-instruction">
        <small role="status">{start ? "Endpunkt des neuen Teilpfads setzen" : tools[tool]}</small>
        <button type="button" aria-label="Cancel" onClick={cancel}><X /></button>
      </div>}
      <div className="sui-vector-row">
        <select aria-label="Vector layer" value={index} onChange={e=>reset(+e.target.value)}>
          {scene.layers.map((l,i)=><option key={i} value={i}>{layerName(l,i)}</option>)}
        </select>
        <select aria-label="Add vector layer" title="Add shape as new layer" value=""
          disabled={scene.layers.length>=128} onChange={e=>addShape(e.target.value)}>
          <option value="">+ Shape</option>
          {["rect","ellipse","star","polygon"].map(t=><option key={t} value={t}>{names[t as Shape["type"]]}</option>)}
        </select>
        <button type="button" aria-label="Delete vector layer" title="Delete vector layer" disabled={scene.layers.length<2||masked}
          onClick={()=>{if(run({action:"removeLayer"}))reset(Math.max(0,index-1));}}><Trash2/></button>
      </div>
      {layer.type === "path" && !path &&
        <small>Dieser Pfad enthält nicht unterstützte Befehle oder ungültige Verbindungen. Die Originalgeometrie bleibt erhalten.</small>}
      {path && point && coordinates && <>
        <div className="sui-vector-row">
          <select aria-label="Subpath" value={part}
            onChange={e=>{cancel();setCursor({path:+e.target.value,index:0});}}>
            {paths.map((s,i)=><option key={i} value={i}>Teilpfad {i+1} · {s.closed?"zu":"offen"}</option>)}
          </select>
          <button type="button" aria-label="New subpath" title="New subpath" aria-pressed={tool==="subpath"}
            onClick={()=>choose("subpath")}><Plus /></button>
          <button type="button" aria-label="Delete subpath" title="Delete subpath" disabled={paths.length<2}
            onClick={()=>run({action:"removePath"},{path:Math.max(0,part-1),index:0})}><Trash2 /></button>
        </div>
        <div className="sui-vector-row">
          {path.points.length>512 ? <Numeric name="Punkt" value={at+1} integer min={1} max={path.points.length}
            set={n=>setCursor({path:part,index:n-1})}/> :
          <select aria-label="Active path point" value={at} onChange={e=>{
            const i=+e.target.value;
            if (connecting)run({action:tool!,targetPath:part,targetIndex:i});
            else setCursor({path:part,index:i});
          }}>
            {path.points.map((p,i)=><option key={i} value={i}>Punkt {i+1} / {path.points.length}{p.link?" · Netz":""}</option>)}
          </select>}
          <button type="button" aria-label="Insert point" title="Split segment in half"
            onClick={()=>run({action:"split",index:edge},{path:part,index:edge+1})}><Plus /></button>
          <button type="button" title="Delete point" aria-label="Delete point"
            disabled={path.points.length <= (path.closed || !stroke ? 3 : 2)}
            onClick={()=>run({action:"delete"},{path:part,index:Math.max(0,at-1)})}><Trash2 /></button>
        </div>
        {(point.in || point.out) && <div className="sui-vector-row sui-vector-tabs">
          <button type="button" aria-pressed={!side} onClick={()=>setCursor(active)}>Node</button>
          {(["in","out"] as const).map(s=>point[s] && <button type="button" key={s} aria-pressed={side===s}
            onClick={()=>setCursor({...active,side:s})}>{s==="in"?"Griff 1":"Griff 2"}</button>)}
        </div>}
        <div className="sui-vector-row">
          <Numeric name="X" value={coordinates.x} set={x=>run(motion({...active,side},{x,y:coordinates.y}))}/>
          <Numeric name="Y" value={coordinates.y} set={y=>run(motion({...active,side},{x:coordinates.x,y}))}/>
        </div>
        <div className="sui-vector-row">
          <select aria-label="Segment" value={curved?"curve":"line"} onChange={e=>run({action:e.target.value,index:edge},active)}>
            <option value="line">Straight</option><option value="curve">Bézier</option>
          </select>
          <select aria-label="Handle mode" value={point.mode??"free"} onChange={e=>run({action:"mode",mode:e.target.value})}>
            <option value="free">Free</option><option value="smooth">Smooth</option><option value="mirror">Mirror</option>
          </select>
        </div>
        <div className="sui-vector-row">
          <label className="sui-vector-close"><input type="checkbox" checked={path.closed}
            disabled={!path.closed && path.points.length<3}
            onChange={e=>run({action:"close",closed:e.target.checked})}/>Close path</label>
          <button type="button" title="Reverse direction" aria-label="Reverse direction"
            onClick={()=>run({action:"reverse"},{path:part,index:path.points.length-at-1})}><RotateCcw/></button>
          <button type="button" title="Append point" aria-label="Append point" disabled={path.closed}
            aria-pressed={tool==="append"} onClick={()=>choose("append")}><PenLine/></button>
        </div>
        <div className="sui-vector-row sui-vector-net"><span>Network</span>
          <button type="button" aria-label="Split path" title="Split at node" disabled={!path.closed && (!at || last)}
            onClick={()=>run({action:"cut"},{path:path.closed ? part : part+1,index:0})}><Scissors/></button>
          <button type="button" aria-label="Branch" title="Append branch" aria-pressed={tool==="branch"}
            onClick={()=>choose("branch")}><GitBranch/></button>
          <button type="button" aria-label="Connect" title="Connect points" aria-pressed={tool==="connect"}
            onClick={()=>choose("connect")}><Link/></button>
          <button type="button" aria-label="Merge" title="Merge nodes" aria-pressed={tool==="weld"}
            onClick={()=>choose("weld")}><Merge/></button>
          <button type="button" aria-label="Detach node" title="Detach node from network" disabled={!point.link}
            onClick={()=>run({action:"unlink"})}><Unlink/></button>
        </div>
        {paths.length>1 && <>
          <select aria-label="Fill rule" value={layer.rule??"nonzero"} onChange={e=>run({action:"rule",rule:e.target.value})}>
            <option value="nonzero">Nonzero winding</option>
            <option value="evenodd">Even-odd</option>
          </select>
          {!stroke && paths.some(p=>!p.closed && p.points.length===2) &&
            <small>Add a stroke to open lines.</small>}
        </>}
      </>}
      {(star || layer.type === "polygon") && <div className="sui-vector-row">
        <Numeric name={star ? "Spitzen" : "Seiten"} value={layer.sides ?? 5} min={3} max={star ? 256 : 512}
          integer set={sides => edit({ sides })} />
        {star && <Numeric name="Innen %" value={(layer.inner ?? .48) * 100} min={1} max={100}
          set={v => edit({ inner: v / 100 })} />}
      </div>}
      {(layer.type!=="path" || (path && /[aqst]/i.test(layer.d??""))) &&
        <button className="sui-vector-convert" type="button"
          onClick={()=>run({action:"toPath"},{path:0,index:0})}>
          {layer.type==="path" ? "Bézierkurven übernehmen" : "In Pfad umwandeln"}
        </button>}
      {layer.type !== "line" && <ColorRow name="Füllung" value={fill} removable={!!stroke} change={fill => edit({ fill })} />}
      <ColorRow name="Kontur" value={stroke?.color ?? null} removable={layer.type !== "line" && fill !== null && (!path || path.points.length >= 3)}
        change={color => edit({ stroke: color === null ? null : { width: 2, ...stroke, color } })} />
      <div className="sui-vector-row">
        {stroke && <Numeric name="Stärke" value={stroke.width} min={.01} set={width => edit({ stroke: { ...stroke, width } })} />}
        <Numeric name="Alpha %" value={(layer.opacity ?? 1) * 100} min={scene.layers.length > 1 ? 0 : .01} max={100}
          set={v => edit({ opacity: v / 100 })} />
      </div>
      {masked ? <small>This shape masks the linked layer along its outline.</small> :
        (scene.layers.length>1 || layer.clip) && <div className="sui-vector-row">
          <select aria-label="Boolean operation" title="Combine with layers below" disabled={!index}
            value={layer.blend??"source-over"} onChange={e=>run({action:"blend",blend:e.target.value})}>
            <option value="source-over">Normal</option>
            {Object.entries(blends).map(([key,label])=><option key={key} value={key}>{label}</option>)}
            {layer.blend && !(layer.blend in blends) && layer.blend!=="source-over" &&
              <option disabled value={layer.blend}>{layer.blend}</option>}
          </select>
          <select aria-label="Mask" title="Choose mask layer" value={layer.clipSource??(layer.clip?"static":"")}
            onChange={e=>run({action:"clip",source:e.target.value===""?null:+e.target.value})}>
            <option value="">No mask</option>
            {layer.clip && <option value="static" disabled>Fixed mask</option>}
            {scene.layers.map((l,i)=>i!==index && l.clipSource==null &&
              <option key={i} value={i}>{layerName(l,i)}</option>)}
          </select>
        </div>}
    </div>
  </>;
  return expanded ? <dialog ref={dialog} className="sui-vector sui-vector-large" aria-label="Edit vector"
    onCancel={e=>{e.preventDefault();if(!tool && !drag)setExpanded(false);cancel();}}
    onKeyDown={e=>e.stopPropagation()}>{body}</dialog> :
    <section className="sui-vector" onKeyDown={e=>{if(e.key==="Escape" && tool){e.stopPropagation();cancel();}}}>{body}</section>;
}

export default function VectorEditor({ doc, node, commit }: Props) {
  const canvas = (doc.extensions as Record<string, { vectors?: Record<string, Scene> }> | undefined)?.["swissui.canvas"];
  const scene = canvas?.vectors?.[node.id];
  if (!scene || !scene.layers?.length || ![scene.width, scene.height].every(n => Number.isInteger(n) && n > 0 && n <= 2048)) return null;
  return <Editor key={node.id} scene={scene} save={next => commit([{ op: "vector", id: node.id, scene: next }])} />;
}
