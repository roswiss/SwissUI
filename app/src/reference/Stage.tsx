import { useLayoutEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { bound, clamp } from "./pixels";
import type { Box } from "./layout";
import type { Slice, Source } from "./model";
import { limit } from "./detect";

type Drag = { x: number; y: number; edge: string; start: Box; id?: string };

export function Board({ w, h, zoom, children, phone = false }: {
  w: number; h: number; zoom: number; children: ReactNode; phone?: boolean;
}) {
  const host = useRef<HTMLDivElement>(null);
  const [fit, setFit] = useState(1);
  useLayoutEffect(() => {
    const el = host.current!;
    const measure = () => setFit(Math.max(0.01, Math.min((el.clientWidth - 56) / w, (el.clientHeight - 56) / h)));
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    measure();
    return () => observer.disconnect();
  }, [w, h]);
  const scale = zoom || fit;
  return <div ref={host} className="rs-board">
    <div className="rs-scroll" style={{ minWidth: w * scale + 56, minHeight: h * scale + 56 }}>
      <div className={phone ? "rs-frame" : "rs-sheet rs-checks"} style={{ width: w * scale, height: h * scale }}>
        <div style={{ width: w, height: h, transformOrigin: "0 0", transform: "scale(" + scale + ")" }}>
          {children}
        </div>
      </div>
    </div>
  </div>;
}

export function Zoom({ value, change }: { value: number; change: (zoom: number) => void }) {
  return <select aria-label="Zoom" value={value} onChange={e => change(+e.target.value)}>
    <option value={0}>Fit</option>
    {[0.25, 0.5, 0.75, 1, 1.5, 2, 4, 8].map(z => <option key={z} value={z}>{z * 100} %</option>)}
  </select>;
}

export function Stage({ source, slices, active, pick, commit, add, zoom }: {
  source: Source; slices: Slice[]; active?: Slice; pick: (id: string) => void;
  commit: (id: string, b: Box) => void; add: (b: Box) => void; zoom: number;
}) {
  const [drawing, draw] = useState(false);
  const [hidden, hide] = useState(false);
  const [draft, setDraft] = useState<Box | null>(null);
  const drag = useRef<Drag | null>(null);
  const sheet = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);
  useLayoutEffect(() => {
    const el = sheet.current!;
    const observer = new ResizeObserver(() => setScale(el.getBoundingClientRect().width / source.width || 1));
    observer.observe(el.parentElement!.parentElement!);
    return () => observer.disconnect();
  }, [source]);
  const point = (e: PointerEvent) => {
    const r = sheet.current!.getBoundingClientRect();
    return { x: clamp(Math.round((e.clientX - r.left) * source.width / r.width), 0, source.width),
      y: clamp(Math.round((e.clientY - r.top) * source.height / r.height), 0, source.height) };
  };
  function start(e: PointerEvent<HTMLDivElement>) {
    if (e.button !== 0 || !e.isPrimary || hidden) return;
    const target = e.target as HTMLElement;
    const id = target.closest<HTMLElement>("[data-id]")?.dataset.id;
    const b = !drawing && slices.find(s => s.id === id);
    if (!b && slices.length >= limit) return;
    const p = point(e);
    drag.current = { ...p, edge: b ? target.dataset.edge ?? "move" : "new",
      start: b || { ...p, w: 1, h: 1 }, id: b ? b.id : undefined };
    if (b) pick(b.id);
    e.currentTarget.setPointerCapture(e.pointerId);
  }
  function move(e: PointerEvent) {
    const d = drag.current;
    if (!d || !e.isPrimary) return;
    const { x, y } = point(e), dx = x - d.x, dy = y - d.y, b = d.start;
    if (d.edge === "new") {
      setDraft(bound({ x: Math.min(x, d.x), y: Math.min(y, d.y), w: Math.abs(dx), h: Math.abs(dy) }, source));
    } else if (d.edge === "move") {
      setDraft({ x: clamp(b.x + dx, 0, source.width - b.w), y: clamp(b.y + dy, 0, source.height - b.h), w: b.w, h: b.h });
    } else {
      const left = d.edge.includes("w") ? clamp(b.x + dx, 0, b.x + b.w - 1) : b.x;
      const top = d.edge.includes("n") ? clamp(b.y + dy, 0, b.y + b.h - 1) : b.y;
      setDraft(bound({ x: left, y: top,
        w: b.x + b.w - left + (d.edge.includes("e") ? dx : 0),
        h: b.y + b.h - top + (d.edge.includes("s") ? dy : 0) }, source));
    }
  }
  function reset() { drag.current = null; setDraft(null); }
  function finish(e: PointerEvent) {
    const d = drag.current;
    if (!d || !e.isPrimary) return;
    if (draft && d.id && (draft.x !== d.start.x || draft.y !== d.start.y || draft.w !== d.start.w || draft.h !== d.start.h)) commit(d.id, draft);
    else if (!d.id && draft && draft.w >= 2 && draft.h >= 2) { add(draft); draw(false); }
    reset();
  }
  const rect = (b: Box) => ({ left: b.x, top: b.y, width: b.w, height: b.h });
  const px = 1 / scale;
  return <>
    <Board w={source.width} h={source.height} zoom={zoom}>
      <div ref={sheet} className="rs-source" style={{ touchAction: hidden ? "auto" : "none" }}
        onPointerDown={start} onPointerMove={move} onPointerCancel={reset} onPointerUp={finish}>
        <img src={source.url} alt={source.name} draggable={false} style={{ imageRendering: scale > 2 ? "pixelated" : "auto" }} />
        {!hidden && slices.map((s, i) => {
          const selected = active?.id === s.id;
          const b = draft && drag.current?.id === s.id ? draft : s;
          return <div data-id={s.id} key={s.id} className={"rs-rect" + (selected ? " selected" : "")}
            style={{ ...rect(b), outlineWidth: px * (selected ? 2 : 1), pointerEvents: drawing ? "none" : "auto" }}>
            {b.w * scale > 28 && b.h * scale > 24 &&
              <small style={{ transform: "scale(" + px + ")" }}>{i + 1}</small>}
            {selected && ["nw", "ne", "se", "sw"].map(edge =>
              <i key={edge} data-edge={edge} style={{ left: edge.includes("w") ? 0 : "100%", top: edge.includes("n") ? 0 : "100%",
                width: px * 10, height: px * 10, cursor: edge + "-resize" }} />)}
          </div>;
        })}
        {draft && !drag.current?.id && <div className="rs-rect selected" style={{ ...rect(draft), outlineWidth: 2 * px }} />}
      </div>
    </Board>
    <div className="rs-bar rs-foot">
      <button aria-pressed={drawing} disabled={slices.length >= limit} onClick={() => { draw(!drawing); hide(false); }}>＋ Selection</button>
      <button aria-pressed={hidden} onClick={() => { hide(!hidden); draw(false); }}>Original</button>
      <span>{hidden ? "Verschieben durch Scrollen" : drawing ? "Rechteck im Bild aufziehen" : "Ziehen oder mit Pfeiltasten verschieben"}</span>
      <b className="spacer" />
      {draft && <span>{draft.w} × {draft.h}</span>}
    </div>
  </>;
}
