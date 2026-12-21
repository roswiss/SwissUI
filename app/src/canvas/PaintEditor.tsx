import { useState, type PointerEvent as ReactPointer } from "react";
import "./paint.css";

export type Gradient = {
  type: "linear" | "radial" | "angular" | "diamond";
  angle: number;
  center: [number, number];
  scale: [number, number];
  stops: { at: number; color: string; opacity: number }[];
};

type Stop = Gradient["stops"][number];
type Change<T> = (value: T, commit: boolean) => void;
const names = { linear: "Linear", radial: "Radial", angular: "Winkel", diamond: "Raute" };
const limit = (value: number, min = 0, max = 1) => Math.min(max, Math.max(min, value));
const round = (v: number) => Math.round(v * 10000) / 10000;
const degrees = (v: number) => round((v % 360 + 360) % 360) % 360;
const percent = (v: number) => round(v * 100) + "%";
const hex = (n: number) => Math.round(255 * limit(n)).toString(16).padStart(2, "0");
const rgb = (value: string) => [1, 3, 5].map(i => parseInt(value.slice(i, i + 2), 16) / 255);
const rgba = (stop: Stop) => stop.color + hex(stop.opacity);
const ramp = (stops: Stop[]) =>
  "linear-gradient(90deg, " + stops.map(s => rgba(s) + " " + percent(s.at)).join(", ") + ")";
const palette = (colors: string[]) => colors.map((color, i) => ({ at: i / (colors.length - 1), color, opacity: 1 }));
const presets = [
  { name: "Polarlicht", stops: palette(["#58F3C6", "#3790FF", "#6B3CE4"]) },
  { name: "Abendrot", stops: palette(["#FFE58D", "#FF795C", "#C9308E"]) },
  { name: "Flieder", stops: palette(["#FFE6FF", "#BC9BFF", "#7043EB"]) },
  { name: "Lagune", stops: palette(["#BFF7FF", "#34CAF8", "#0871D4"]) },
  { name: "Gold", stops: palette(["#FFF7CF", "#FFCC48", "#F48C18", "#FFE781"]) },
  { name: "Graphit", stops: palette(["#838A9F", "#383E50", "#141726"]) },
];

export function interpolate(stops: Stop[], at: number): Stop {
  const end = stops.findIndex(s => s.at > at);
  if (end <= 0) return { ...stops[end === 0 ? 0 : stops.length - 1], at };
  const a = stops[end - 1], b = stops[end];
  const t = (at - a.at) / (b.at - a.at);
  const opacity = a.opacity * (1 - t) + b.opacity * t;
  const start = rgb(a.color), finish = rgb(b.color);
  // Wie in CSS die Farbe mit dem Alphaanteil gewichten, damit Einfügen keine dunklen Kanten erzeugt.
  const weight = opacity ? t * b.opacity / opacity : t;
  const color = "#" + start.map((v, i) => hex(v + (finish[i] - v) * weight)).join("");
  return { at, color, opacity: round(opacity) };
}

function toHSV(color: string) {
  const [r, g, b] = rgb(color);
  const v = Math.max(r, g, b), range = v - Math.min(r, g, b);
  const sector = v === r ? g - b : v === g ? b - r : r - g;
  const h = range ? degrees(60 * (sector / range + (v === r ? 0 : v === g ? 2 : 4))) : 0;
  return { h, s: v ? range / v : 0, v };
}

function fromHSV({ h, s, v }: ReturnType<typeof toHSV>) {
  return "#" + [5, 3, 1].map(n => {
    const k = (n + h / 60) % 6;
    return hex(v * (1 - s * limit(Math.min(k, 4 - k))));
  }).join("");
}

// Die gesamte Geste verwendet den Ausgangszustand. Auch beim Überholen eines
// anderen Stopps bleibt der bewegte Stopp dadurch derselbe.
function drag(e: ReactPointer<HTMLElement>, change: (x: number, y: number, commit: boolean) => void, handle?: number) {
  if (!e.isPrimary || e.button !== 0) return;
  const target: HTMLElement = e.currentTarget;
  const bounds = target.getBoundingClientRect();
  const offset = handle === undefined ? 0 : e.clientX - bounds.left - bounds.width * handle;
  const controller = new AbortController();
  const options = { signal: controller.signal };
  let point: [number, number] | undefined;
  const sample = (event: PointerEvent, commit: boolean) => {
    if (event.pointerId !== e.pointerId) return;
    const x = round(limit((event.clientX - bounds.left - offset) / bounds.width));
    const y = round(limit((event.clientY - bounds.top) / bounds.height));
    if (commit) controller.abort();
    if (!point && handle !== undefined && Math.abs(x - handle) < 0.0001) return;
    if (!commit && point?.[0] === x && point[1] === y) return;
    point = [x, y];
    change(x, y, commit);
  };
  target.setPointerCapture(e.pointerId);
  target.addEventListener("pointermove", ev => sample(ev, false), options);
  target.addEventListener("pointerup", ev => sample(ev, true), options);
  target.addEventListener("lostpointercapture", ev => {
    if (ev.pointerId !== e.pointerId) return;
    controller.abort();
    if (point) change(...point, true);
  }, options);
  if (handle === undefined) sample(e.nativeEvent, false);
}

function Field({ name, prefix, suffix, value, save }: {
  name: string; prefix?: string; suffix?: string; value: number | string; save: (value: string) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const number = typeof value === "number";
  return <label className="sui-paint-field" title={name}>
    {prefix && <span>{prefix}</span>}
    <input aria-label={name} autoComplete="off" spellCheck={false} inputMode={number ? "decimal" : "text"}
      value={draft ?? (number ? +value.toFixed(2) : value)}
      onFocus={e => e.currentTarget.select()} onChange={e => setDraft(e.target.value)}
      onBlur={() => {
        if (draft?.trim()) save(draft.trim());
        setDraft(null);
      }}
      onKeyDown={e => {
        e.stopPropagation();
        if (e.key === "Escape") { setDraft(null); e.currentTarget.select(); }
        if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); }
        if (number && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
          e.preventDefault();
          setDraft(null);
          save(String(value + (e.key === "ArrowUp" ? 1 : -1) * (e.shiftKey ? 10 : 1)));
        }
      }} />
    {suffix && <span>{suffix}</span>}
  </label>;
}

function Metric({ name, prefix, value, change, min = 0, max = 100, unit = "%" }: {
  name: string; prefix: string; value: number; change: (v: number) => void; min?: number; max?: number; unit?: string;
}) {
  return <Field name={name} prefix={prefix} value={value} suffix={unit} save={text => {
    const n = Number(text.replace(",", ".").replace(/[°%]$/, ""));
    if (Number.isFinite(n)) change(limit(n, min, max));
  }} />;
}

function Picker({ color, change }: { color: string; change: Change<string> }) {
  // Schwarz und Grau verlieren bei der Rückrechnung aus RGB die letzte Wahl des Farbtons.
  const [memory, setMemory] = useState({ color, ...toHSV(color) });
  const hsv = memory.color.toLowerCase() === color.toLowerCase() ? memory : toHSV(color);
  const { h, s, v } = hsv;
  function update(values: Partial<typeof hsv>, commit = true) {
    const next = { ...hsv, ...values };
    const result = fromHSV(next);
    setMemory({ ...next, color: result });
    change(result, commit);
  }
  return <div className="sui-paint-picker">
    <div className="sui-paint-sv" aria-hidden="true"
      style={{ backgroundColor: "hsl(" + h + " 100% 50%)" }}
      onPointerDown={e => drag(e, (x, y, commit) => update({ s: x, v: 1 - y }, commit))}>
      <i style={{ left: percent(s), top: percent(1 - v), background: color }} />
    </div>
    <div className="sui-paint-hue" aria-hidden="true"
      onPointerDown={e => drag(e, (x, _, commit) => update({ h: x * 360 }, commit))}>
      <i style={{ left: percent(h / 360), background: "hsl(" + h + " 100% 50%)" }} />
    </div>
    <div className="sui-paint-row">
      <Metric name="Farbton" prefix="H" value={h} change={h => update({ h })} max={360} unit="°" />
      <Metric name="Sättigung" prefix="S" value={s * 100} change={n => update({ s: n / 100 })} />
      <Metric name="Helligkeit" prefix="B" value={v * 100} change={n => update({ v: n / 100 })} />
    </div>
  </div>;
}

function Geometry({ gradient, change }: { gradient: Gradient; change: (g: Gradient) => void }) {
  const { center, scale, angle, type } = gradient;
  const rotate = (v: number) => change({ ...gradient, angle: degrees(v) });
  return <div className="sui-paint-geometry">
    <div className="sui-paint-row">
      <Metric name="Winkel" prefix="Winkel" value={angle} unit="°" min={-Infinity} max={Infinity} change={rotate} />
      <button type="button" title="Rotate 90°" aria-label="Rotate 90°" onClick={() => rotate(angle + 90)}>
        <Icon d="M4 9a6 6 0 1 1 5 6m-5-6V4m0 5h5" />
      </button>
    </div>
    <div className="sui-paint-row">
      <Metric name="Zentrum X" prefix="X" value={center[0] * 100}
        change={x => change({ ...gradient, center: [x / 100, center[1]] })} />
      <Metric name="Zentrum Y" prefix="Y" value={center[1] * 100}
        change={y => change({ ...gradient, center: [center[0], y / 100] })} />
    </div>
    <div className="sui-paint-row">
      <Metric name={type === "linear" ? "Länge" : "Radius X"} prefix={type === "linear" ? "Länge" : "Rx"}
        value={scale[0] * 100} min={1} max={500} change={x => change({ ...gradient, scale: [x / 100, scale[1]] })} />
      {type !== "linear" && <Metric name="Radius Y" prefix="Ry" value={scale[1] * 100} min={1} max={500}
        change={y => change({ ...gradient, scale: [scale[0], y / 100] })} />}
    </div>
  </div>;
}

function Icon({ d }: { d: string }) {
  return <svg width="17" height="17" viewBox="0 0 18 18" fill="none" stroke="currentColor"
    strokeWidth="1.45" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>;
}

type Dropper = new () => { open(): Promise<{ sRGBHex: string }> };

export default function PaintEditor({ gradient, fill, onChange, selected, select, gradientOnly = false }: {
  gradientOnly?: boolean;
  selected:number;select:(index:number)=>void;
  gradient: Gradient | null; fill: string | null; onChange: (value: Gradient | string | null, commit: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const stops = gradient?.stops ?? [];
  const index = Math.min(selected, stops.length - 1);
  const stop = stops[index];
  const color = stop?.color || fill || "#9D87FF";
  const mode = gradient?.type ?? (fill ? "solid" : "none");
  const renderer = typeof window !== "undefined" ? window.RobloxUIRenderer : undefined;
  const Dropper = typeof window !== "undefined" ? (window as Window & { EyeDropper?: Dropper }).EyeDropper : undefined;
  const preview = gradient ? renderer?.paintCss?.(gradient, 32, 26) || ramp(stops) : fill;
  function changeMode(type: string) {
    if (!gradient) select(0);
    if (type === "none") { setOpen(false); onChange(null, true); }
    else if (type === "solid") onChange(color, true);
    else {
      const other = color.toLowerCase() === "#9d87ff" ? "#58E6FF" : "#9D87FF";
      onChange({ angle: 0, center: [0.5, 0.5], scale: [1, 1], stops: palette([color, other]),
        ...gradient, type: type as Gradient["type"] }, true);
    }
  }
  function updateStop(i: number, values: Partial<Stop>, commit = true) {
    if (!gradient) return;
    const next = { ...stops[i], ...values };
    const sorted = stops.map((s, j) => j === i ? next : s).sort((a, b) => a.at - b.at);
    select(sorted.indexOf(next));
    onChange({ ...gradient, stops: sorted }, commit);
  }
  function setColor(value: string, commit = true) {
    if (gradient) updateStop(index, { color: value }, commit);
    else onChange(value, commit);
  }
  function remove(i: number) {
    if (!gradient || stops.length <= 2) return;
    select(Math.min(i, stops.length - 2));
    onChange({ ...gradient, stops: stops.filter((_, j) => j !== i) }, true);
  }
  function insert(at?: number) {
    if (!gradient || stops.length >= 20) return;
    if (at === undefined) {
      const points = [0, ...stops.map(s => s.at), 1];
      const gaps = points.slice(1).map((p, i) => p - points[i]);
      const largest = gaps.indexOf(Math.max(...gaps));
      at = round(points[largest] + gaps[largest] / 2);
    }
    const next = interpolate(stops, at);
    const sorted = [...stops, next].sort((a, b) => a.at - b.at);
    select(sorted.indexOf(next));
    onChange({ ...gradient, stops: sorted }, true);
  }
  return <div className="sui-paint">
    <div className="sui-paint-row">
      <div className="sui-paint-sample sui-paint-check" aria-hidden="true">
        <span style={{ background: preview || "linear-gradient(-37deg,transparent 46%,#ff637e 47% 53%,transparent 54%)" }} />
      </div>
      <select aria-label="Fill type" value={mode} onChange={e => changeMode(e.target.value)}>
        <option value="none">No fill</option>
        {!gradientOnly && <option value="solid">Solid</option>}
        {Object.entries(names).map(([value, name]) => <option value={value} key={value}>{name}</option>)}
      </select>
      {gradient && <button type="button" title="Reverse gradient" aria-label="Reverse gradient" onClick={() => {
        select(stops.length - index - 1);
        onChange({ ...gradient, stops: stops.slice().reverse().map(s => ({ ...s, at: round(1 - s.at) })) }, true);
      }}><Icon d="M2 6h14l-3-3m3 9H2l3 3" /></button>}
      <button type="button" title={mode === "none" ? "Füllung hinzufügen" : "Füllung entfernen"}
        aria-label={mode === "none" ? "Füllung hinzufügen" : "Füllung entfernen"}
        onClick={() => changeMode(mode === "none" ? "solid" : "none")}>
        <Icon d={mode === "none" ? "M3 9h12M9 3v12" : "M3 9h12"} />
      </button>
    </div>
    {gradient && <>
      <div className="sui-paint-track sui-paint-check" title="Click to insert a color stop"
        onPointerDown={e => {
          const handle = (e.target as HTMLElement).closest<HTMLButtonElement>("[data-stop]");
          if (!handle) {
            if (e.button === 0 && e.isPrimary) {
              const rect = e.currentTarget.getBoundingClientRect();
              insert(round(limit((e.clientX - rect.left) / rect.width)));
            }
            return;
          }
          const i = Number(handle.dataset.stop);
          select(i);
          drag(e, (x, _, commit) => updateStop(i, { at: x }, commit), stops[i].at);
        }}>
        <span style={{ background: ramp(stops) }} />
        {stops.map((s, i) => <button type="button" key={i} data-stop={i} className="sui-paint-stop"
          aria-label={"Farbstopp " + (i + 1) + ", " + percent(s.at)} aria-pressed={i === index}
          title={percent(s.at) + " · " + s.color.toUpperCase()} style={{ left: percent(s.at), backgroundColor: s.color }}
          onFocus={() => select(i)} onClick={e => { if (!e.detail) select(i); }}
          onKeyDown={e => {
            if (e.key === "Delete" || e.key === "Backspace") remove(i);
            else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
              const delta = (e.shiftKey ? 0.1 : 0.01) * (e.key === "ArrowLeft" ? -1 : 1);
              updateStop(i, { at: round(limit(s.at + delta)) });
              const track = e.currentTarget.parentElement;
              requestAnimationFrame(() => track?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')?.focus());
            } else return;
            e.preventDefault();
            e.stopPropagation();
          }} />)}
      </div>
      <div className="sui-paint-row">
        <Metric name="Position des Farbstopps" prefix="Pos." value={stop.at * 100}
          change={n => updateStop(index, { at: round(n / 100) })} />
        <button type="button" disabled={stops.length >= 20} title="Add color stop" aria-label="Add color stop"
          onClick={() => insert()}><Icon d="M3 9h12M9 3v12" /></button>
        <button type="button" disabled={stops.length <= 2} title="Delete color stop" aria-label="Delete color stop"
          onClick={() => remove(index)}><Icon d="M3 5h12M7 5V3h4v2M5 5l.7 10h6.6L13 5M8 8v4m2-4v4" /></button>
      </div>
    </>}
    {mode !== "none" && <>
      <div className="sui-paint-row">
        <button type="button" className="sui-paint-color" aria-label="Color picker" title="Color picker" aria-expanded={open}
          onClick={() => setOpen(!open)}>
          <span style={{ background: color }} /><Icon d={open ? "M5 11l4-4 4 4" : "M5 7l4 4 4-4"} />
        </button>
        <Field name="Hex-Farbwert" prefix="#" value={color.slice(1).toUpperCase()} save={raw => {
          const value = raw.replace(/^#/, "");
          if (/^([a-f\d]{3}|[a-f\d]{6})$/i.test(value))
            setColor("#" + (value.length === 3 ? value.replace(/./g, "$&$&") : value).toUpperCase());
        }} />
        {Dropper && <button type="button" title="Eyedropper" aria-label="Eyedropper" onClick={async () => {
          try { setColor((await new Dropper().open()).sRGBHex); }
          catch (error) { if (!(error instanceof DOMException && error.name === "AbortError")) console.warn(error); }
        }}><Icon d="M10 5l3-3a2 2 0 0 1 3 3l-3 3m-5-4 6 6m-5-5-6 6-1 5 5-1 6-6" /></button>}
      </div>
      {open && <Picker color={color} change={setColor} />}
      {gradient && <>
        <div className="sui-paint-row">
          <div className="sui-paint-alpha sui-paint-check" title="Opacity" aria-hidden="true"
            onPointerDown={e => drag(e, (x, _, commit) => updateStop(index, { opacity: x }, commit))}>
            <span style={{ background: "linear-gradient(90deg," + color + "00," + color + ")" }} />
            <i style={{ left: percent(stop.opacity) }} />
          </div>
          <Metric name="Deckkraft des Farbstopps" prefix="α" value={stop.opacity * 100}
            change={n => updateStop(index, { opacity: round(n / 100) })} />
        </div>
        <Geometry gradient={gradient} change={g => onChange(g, true)} />
      </>}
    </>}
    <div className="sui-paint-presets" aria-label="Gradient presets" role="group">
      {presets.map(p => <button key={p.name} type="button" title={p.name} aria-label={"Verlauf " + p.name}
        style={{ backgroundImage: ramp(p.stops) }} onClick={() => {
          select(0);
          onChange({ type: "linear", angle: 0, center: [0.5, 0.5], scale: [1, 1], ...gradient, stops: p.stops.map(s => ({ ...s })) }, true);
        }} />)}
    </div>
  </div>;
}
