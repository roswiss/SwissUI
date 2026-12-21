import { useRef, useState } from "react";
import { Bold, Italic, Underline, Strikethrough, Eraser, Check } from "lucide-react";
import type { RuiNode } from "../lib/rui.ts";
import type { Op } from "./model.ts";
import "./richText.css";

type Format = { bold?: boolean; italic?: boolean; underline?: boolean; strike?: boolean; color?: string | null; size?: number | null; clear?: boolean };
type Parsed = { text: string; runs: (Format & {text:string})[] };
type Props = { node: RuiNode; commit: (ops: Op[]) => void };
const tools = [
  ["bold","Fett",Bold], ["italic","Kursiv",Italic], ["underline","Unterstrichen",Underline],
  ["strike","Durchgestrichen",Strikethrough],
] as const;

export default function RichText({ node, commit }: Props) {
  const value = node.properties?.Text ?? "", rich = node.properties?.RichText ?? false;
  if (typeof value !== "string" || typeof rich !== "boolean") return <p className="cv-hint">Text is bound.</p>;
  const renderer = window.RobloxUIRenderer as { parseRichText?: (value:string) => Parsed | null } | undefined;
  const parsed = rich ? renderer?.parseRichText?.(value) : { text:value, runs:[{ text:value }] };
  if (!parsed) return <p className="cv-hint">This formatting is not yet supported. The original text is preserved.</p>;
  return <RangeEditor node={node} commit={commit} parsed={parsed}/>;
}

function RangeEditor({ node, commit, parsed }: Props & { parsed: Parsed }) {
  const area = useRef<HTMLTextAreaElement>(null);
  const [draft, type] = useState<string>();
  const [range, select] = useState([0,0]);
  const [color, pick] = useState("#9d87ff");
  const [size, resize] = useState(String(typeof node.properties?.TextSize === "number" ? node.properties.TextSize : 18));
  const text = draft ?? parsed.text;
  const [start, end] = range;
  const empty = end <= start || end > Array.from(text).length;
  let offset = 0;
  const parts = parsed.runs.filter(run => {
    const from = offset;
    offset += Array.from(run.text).length;
    return from < end && offset > start;
  });
  function selection() {
    const el = area.current;
    if (!el) return;
    const a = Array.from(el.value.slice(0, el.selectionStart)).length;
    const b = Array.from(el.value.slice(0, el.selectionEnd)).length;
    select([a,b]);
  }
  function save(style?: Format) {
    if (style && empty) return;
    const changed = text !== parsed.text;
    if (changed || style) commit([{ op:"richText", id:node.id, ...(changed ? {text} : {}),
      ...(style ? {ranges:[{start,end,...style}]} : {}) }]);
    type(undefined);
  }
  return <div className="sui-rich" onBlur={e => {
    if (!e.currentTarget.contains(e.relatedTarget as Node | null) && draft !== undefined) save();
  }}>
    <textarea className="cv-text" ref={area} aria-label="Text content" value={text}
      onChange={e => { type(e.target.value); selection(); }} onSelect={selection} onPointerUp={selection} onKeyUp={selection}
      onKeyDown={e => {
        if (e.key === "Escape") { type(undefined); e.stopPropagation(); }
        if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); save(); }
      }}/>
    <div className="sr-status"><small>{empty ? "Text markieren" : `${end-start} Zeichen`}</small>
      <button type="button" className="sui-rich-btn" onClick={() => { area.current?.focus(); area.current?.select(); selection(); }}>All</button>
    </div>
    <div className="sr-controls" role="group" aria-label="Character style">
      {tools.map(([key, name, Icon]) => {
        const active = !empty && parts.length > 0 && parts.every(p => p[key]);
        return <button type="button" className="sui-rich-btn" key={key} title={name} aria-label={name}
          disabled={empty} aria-pressed={active} onClick={() => save({[key]:!active})}><Icon size={14}/></button>;
      })}
      <button type="button" className="sui-rich-btn" disabled={empty} title="Clear formatting"
        aria-label="Clear formatting" onClick={() => save({clear:true})}><Eraser size={14}/></button>
    </div>
    <div className="sr-controls">
      <input type="color" aria-label="Text color" value={color} onChange={e => pick(e.target.value)}/>
      <button type="button" className="sui-rich-btn" disabled={empty} title="Apply text color"
        aria-label="Apply text color" onClick={() => save({color})}><Check size={14}/></button>
      <input type="number" min={1} max={500} aria-label="Text size" value={size} onChange={e => resize(e.target.value)}/>
      <button type="button" className="sui-rich-btn" disabled={empty || !Number.isInteger(+size) || +size < 1 || +size > 500}
        title="Apply text size" aria-label="Apply text size" onClick={() => save({size:+size})}><Check size={14}/></button>
    </div>
  </div>;
}
