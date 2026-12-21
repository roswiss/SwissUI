import { useState, type ReactNode } from "react";
import type { RuiDoc, RuiNode } from "../lib/rui";
import { auto, clamp, meta, modifier, prop, surface, tree, typed, uid, type Op } from "./model";

type Send = (ops: Op[]) => void;
type Props = { node: RuiNode; doc: RuiDoc; commit: Send };
const directions = ["Top", "Right", "Bottom", "Left"];
const modes = { row: "Zeile", column: "Spalte", grid: "Raster" };
const flex = { None: "Fest", Fill: "Füllen", SpaceBetween: "Dazwischen", SpaceAround: "Rundum", SpaceEvenly: "Gleichmässig" };
const enumeration = (name: string, value: string) => ({ ...typed("Enum", value), enum: name });
const layoutMode = (layout: RuiNode) => layout.className === "UIGridLayout" ? "grid"
  : prop(layout, "FillDirection", "Vertical") === "Vertical" ? "column" : "row";
const colorOf = (node: RuiNode) => {
  const value = prop(node, "Color");
  return /^#[a-f0-9]{6}$/i.test(value) ? String(value) : "#000000";
};
const patch = (node: RuiNode, properties: Record<string, unknown>): Op => ({ op: "edit", id: node.id, properties });

// Die Eingaben ändern nur die gewählte Komponente eines UDim oder UDim2.
// So bleiben z.B. relative Zellgrössen beim Ändern des Pixelanteils erhalten.
function dimension(values: number[], index: number, value: number) {
  const next = values.slice();
  next[index] = value;
  return typed(next.length === 2 ? "UDim" : "UDim2", next);
}

function Group({ name, summary, active, disabled, toggle, children }: {
  name: string; summary?: string; active: boolean; disabled?: string; toggle: () => void; children?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const expanded = !!children && open && !disabled;
  const label = name + (active ? " entfernen" : " hinzufügen");
  return <div className="sui-extra-group">
    <div className="sui-extra-row" title={disabled}>
      <button type="button" className="sui-extra-heading" aria-expanded={!!expanded}
        disabled={!children || !!disabled} onClick={() => setOpen(!open)}>
        <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
          <path d="M4 2.5 7.5 6 4 9.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
        </svg>
        {name}<small>{disabled || summary}</small>
      </button>
      <button type="button" aria-label={label} title={disabled || label} disabled={!!disabled}
        onClick={() => { setOpen(!active); toggle(); }}>
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
          <path d={active ? "M3 8h10" : "M3 8h10M8 3v10"} stroke="currentColor" strokeWidth="1.6" />
        </svg>
      </button>
    </div>
    {expanded && <div className="sui-extra-fields">{children}</div>}
  </div>;
}

function Input({ name, value, save, numeric = false }: {
  name: string; value: string; save: (s: string) => void; numeric?: boolean;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  return <input aria-label={name} autoComplete="off" spellCheck={false} inputMode={numeric ? "decimal" : "text"}
    value={draft ?? value} onChange={e => setDraft(e.target.value)}
    onFocus={e => e.currentTarget.select()} onKeyDown={e => {
      e.stopPropagation();
      if (e.key === "Escape") setDraft(null);
      if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); }
      if (numeric && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
        e.preventDefault();
        const step = (e.key === "ArrowUp" ? 1 : -1) * (e.shiftKey ? 10 : 1);
        setDraft(String(Number((draft ?? value).replace(",", ".")) + step));
      }
    }}
    onBlur={() => {
      if (draft?.trim() && draft.trim() !== value) save(draft.trim());
      setDraft(null);
    }} />;
}

function NumberField({ name, label = name, value, min = -1e6, max = 1e6, change, integer = false }: {
  name: string; label?: string; value: number; min?: number; max?: number; change: (n: number) => void; integer?: boolean;
}) {
  return <label className="sui-extra-field" title={name}><span>{label}</span>
    <Input numeric name={name} value={String(+Number(value).toFixed(2))} save={text => {
      const n = Number(text.replace(",", ".").replace(/%$/, ""));
      if (Number.isFinite(n)) change(clamp(integer ? Math.round(n) : n, min, max));
    }} />
  </label>;
}

function Color({ node, name, commit }: { node: RuiNode; name: string; commit: Send }) {
  const color = colorOf(node);
  const save = (s: string) => {
    const hex = s.replace(/^#/, "").toUpperCase();
    if (!/^([0-9A-F]{3}|[0-9A-F]{6})$/.test(hex)) return;
    const next = "#" + (hex.length === 3 ? hex.replace(/./g, "$&$&") : hex);
    if (next !== color.toUpperCase()) commit([patch(node, { Color: typed("Color3", next) })]);
  };
  return <div className="sui-extra-field sui-extra-color">
    <input type="color" aria-label={name + " wählen"} defaultValue={color} key={color}
      ref={el => {
        if (!el) return;
        // Nur der native Abschluss des Farbdialogs erzeugt einen Eintrag im Verlauf.
        const finish = () => save(el.value);
        el.addEventListener("change", finish);
        return () => el.removeEventListener("change", finish);
      }} />
    <Input name={name} value={color.toUpperCase()} save={save} />
  </div>;
}

function Effect({ effect, commit }: { effect: RuiNode; commit: Send }) {
  const shadow = effect.className === "UIShadow";
  const offset = prop(effect, "Offset", [0, 0, 0, 0]);
  const blur = prop(effect, "BlurRadius", [0, 0]);
  const spread = prop(effect, "Spread", [0, 0, 0, 0]);
  const save = (properties: Record<string, unknown>) => commit([patch(effect, properties)]);
  return <>
    <div className="sui-extra-row">
      <Color node={effect} name={shadow ? "Schattenfarbe" : "Konturfarbe"} commit={commit} />
      {shadow ? <NumberField name="Deckkraft in Prozent" label="α %" min={0} max={100}
        value={100 * (1 - prop(effect, "Transparency", 0))} change={v => save({ Transparency: 1 - v / 100 })} />
        : <NumberField name="Konturbreite" label="Width" min={0}
          value={prop(effect, "Thickness", 1)} change={Thickness => save({ Thickness })} />}
    </div>
    {!shadow && <div className="sui-extra-row">
      <select aria-label="Stroke alignment" title="Stroke alignment" value={prop(effect,"BorderStrokePosition","Outer")}
        onChange={e=>save({BorderStrokePosition:enumeration("BorderStrokePosition",e.target.value),ApplyStrokeMode:enumeration("ApplyStrokeMode","Border")})}>
        <option value="Inner">Inside</option><option value="Center">Center</option><option value="Outer">Outside</option>
      </select>
      <NumberField name="Konturdeckkraft in Prozent" label="α %" min={0} max={100}
        value={100*(1-prop(effect,"Transparency",0))} change={v=>save({Transparency:1-v/100})}/>
    </div>}
    {shadow && <>
      <div className="sui-extra-row">
        <NumberField name="Schattenversatz X" label="X" value={offset[1]}
          change={x => save({ Offset: dimension(offset, 1, x) })} />
        <NumberField name="Schattenversatz Y" label="Y" value={offset[3]}
          change={y => save({ Offset: dimension(offset, 3, y) })} />
      </div>
      <div className="sui-extra-row">
        <NumberField name="Unschärfe" min={0} value={blur[1]}
          change={r => save({ BlurRadius: dimension(blur, 1, r) })} />
        <NumberField name="Ausbreitung" value={spread[1]}
          change={v => save({ Spread: typed("UDim2", [spread[0], v, spread[2], v]) })} />
      </div>
    </>}
    {prop(effect, "Enabled") === false &&
      <button type="button" onClick={() => save({ Enabled: true })}>Enable effect</button>}
  </>;
}

function Padding({ node, pad, commit }: { node: RuiNode; pad?: RuiNode; commit: Send }) {
  const values = directions.map(d => prop(pad, "Padding" + d, [0, 0]));
  const [separate, setSeparate] = useState(false);
  const unequal = values.some(v => v[1] !== values[0][1]);
  const individual = separate || unequal;
  function change(n: number, side?: number) {
    const properties: Record<string, unknown> = {};
    values.forEach((v, i) => {
      if (side === undefined || side === i) properties["Padding" + directions[i]] = dimension(v, 1, n);
    });
    if (pad) commit([patch(pad, properties)]);
    else if (n) commit([{ op: "create", className: "UIPadding", parent: node.id, id: uid("padding"),
      name: "Innenabstand", properties: { BorderSizePixel: null, ...properties } }]);
  }
  return <>
    <div className="sui-extra-row">
      {individual ? <span>Padding</span> :
        <NumberField name="Innenabstand" value={values[0][1]} change={n => change(n)} />}
      <button type="button" title={individual ? "Alle Seiten auf den oberen Wert setzen" : "Seiten einzeln bearbeiten"}
        aria-pressed={individual} onClick={() => {
          if (unequal) change(values[0][1]);
          setSeparate(!individual);
        }}>{individual ? "Koppeln" : "Einzeln"}</button>
    </div>
    {individual && <div className="sui-extra-pairs">
      {["Oben", "Rechts", "Unten", "Links"].map((side, i) => <NumberField key={side}
        name={"Innenabstand " + side.toLowerCase()} label={side} value={values[i][1]} change={n => change(n, i)} />)}
    </div>}
  </>;
}

function Layout({ layout, node, commit }: { layout: RuiNode; node: RuiNode; commit: Send }) {
  const mode = layoutMode(layout);
  const grid = mode === "grid";
  const gap = prop(layout, grid ? "CellPadding" : "Padding", grid ? [0, 5, 0, 5] : [0, 0]);
  const size = prop(layout, "CellSize", [0, 100, 0, 100]);
  const horizontal = prop(layout, "HorizontalAlignment", "Left");
  const vertical = prop(layout, "VerticalAlignment", "Top");
  const [relative, setRelative] = useState(false);
  const save = (properties: Record<string, unknown>) => commit([patch(layout, properties)]);
  function switchTo(value: string) {
    if (value === mode) return;
    if (!grid && value !== "grid") {
      save({ FillDirection: enumeration("FillDirection", value === "column" ? "Vertical" : "Horizontal") });
    } else {
      commit([{ op: "layout", id: node.id, mode: value, gap: gap[1], horizontal, vertical,
        ...(value === "grid" && { cell: [96, 96], columns: 0 }) }]);
    }
  }
  function menu(name: string, key: string, options: Record<string, string>) {
    return <select aria-label={name} title={name} value={prop(layout, key, Object.keys(options)[0])}
      onChange={e => save({ [key]: enumeration(key.endsWith("Flex") ? "UIFlexAlignment" : key, e.target.value) })}>
      {Object.entries(options).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select>;
  }
  return <>
    <div className="sui-extra-row sui-extra-modes" role="group" aria-label="Layout">
      {Object.entries(modes).map(([type, label]) =>
        <button type="button" key={type} aria-pressed={mode === type} onClick={() => switchTo(type)}>{label}</button>)}
    </div>
    {grid ? <>
      <div className="sui-extra-row">
        <span>Cell size</span>
        <button type="button" title="Cell size in pixels" aria-pressed={!relative} onClick={() => setRelative(false)}>px</button>
        <button type="button" title="Relative cell size" aria-pressed={relative} onClick={() => setRelative(true)}>%</button>
      </div>
      <div className="sui-extra-row">
        {["Breite", "Höhe"].map((axis, i) => {
          const index = 2 * i + (relative ? 0 : 1);
          const factor = relative ? 100 : 1;
          return <NumberField key={axis} name={"Zell" + axis.toLowerCase()} label={axis}
            value={size[index] * factor} min={relative ? 0 : size[2 * i] ? -1e6 : 1}
            change={n => save({ CellSize: dimension(size, index, n / factor) })} />;
        })}
      </div>
      <div className="sui-extra-row">
        <NumberField name="Abstand X" value={gap[1]} min={0}
          change={n => save({ CellPadding: dimension(gap, 1, n) })} />
        <NumberField name="Abstand Y" value={gap[3]} min={0}
          change={n => save({ CellPadding: dimension(gap, 3, n) })} />
      </div>
      <NumberField name="Spaltenlimit" label="Column limit (0 for automatic)" min={0} integer
        value={prop(layout, "FillDirectionMaxCells", 0)} change={n => save({ FillDirectionMaxCells: n })} />
    </> : <>
      <div className="sui-extra-row">
        <NumberField name="Abstand" value={gap[1]} change={n => save({ Padding: dimension(gap, 1, n) })} />
        <label className="sui-extra-wrap"><input type="checkbox" checked={prop(layout, "Wraps", false)}
          onChange={e => save({ Wraps: e.target.checked })} />Wrap</label>
      </div>
      <div className="sui-extra-row">
        {menu("Horizontale Ausrichtung", "HorizontalAlignment", { Left: "Links", Center: "Mittig", Right: "Rechts" })}
        {menu("Vertikale Ausrichtung", "VerticalAlignment", { Top: "Oben", Center: "Mittig", Bottom: "Unten" })}
      </div>
      <div className="sui-extra-row">
        {menu("Verteilung X", "HorizontalFlex", flex)}
        {menu("Verteilung Y", "VerticalFlex", flex)}
      </div>
    </>}
  </>;
}

export default function DesignExtras({ node, doc, commit }: Props) {
  if (!/^(Frame|CanvasGroup|ScrollingFrame|TextLabel|TextButton|TextBox|ImageLabel|ImageButton|ViewportFrame)$/.test(node.className)
    || "component" in node) return null;
  const stroke = modifier(node, "UIStroke");
  const shadow = modifier(node, "UIShadow");
  const layout = auto(node);
  const pad = modifier(node, "UIPadding");
  const locks = meta(doc).locked;
  const blocked = locks && tree(doc).get(node.id)?.blocked;
  function protectedChild(c: RuiNode): boolean {
    return !!locks?.[c.id] || !!c.children?.some(protectedChild);
  }
  function reason(...classes: string[]) {
    const relevant = node.children?.filter(c => classes.includes(c.className)) ?? [];
    if (blocked || relevant.some(protectedChild)) return "Gesperrt";
    if (new Set(relevant.map(c => c.className)).size < relevant.length) return "Mehrfach";
  }
  const supported = !layout || ["UIListLayout", "UIGridLayout"].includes(layout.className);
  return <div className="sui-extras" key={node.id}>
    <style>{css}</style>
    <Group name="Kontur" active={!!stroke} disabled={reason("UIStroke")}
      summary={stroke && prop(stroke, "Thickness", 1) + " px"}
      toggle={() => commit([{ op: "edit", id: node.id, stroke: stroke ? null : { color: "#15161B", width: 1 } }])}>
      {stroke && <Effect effect={stroke} commit={commit} />}
    </Group>
    <Group name="Schatten" active={!!shadow} disabled={reason("UIShadow")}
      summary={shadow && Math.round((1 - prop(shadow, "Transparency", 0)) * 100) + " %"}
      toggle={() => commit([{ op: "edit", id: node.id, shadow: shadow ? null :
        { color: "#000000", opacity: 0.25, x: 0, y: 4, blur: 16, spread: 0 } }])}>
      {shadow && <Effect effect={shadow} commit={commit} />}
    </Group>
    {surface(node) && supported && <Group name="Auto-Layout" active={!!layout}
      disabled={reason("UIListLayout", "UIGridLayout", "UIPadding")}
      summary={layout ? modes[layoutMode(layout)] : pad && "Abstand"}
      toggle={() => commit([{ op: "layout", id: node.id, mode: layout ? "none" : "row", gap: 8 }])}>
      {(layout || pad) && <>
        {layout && <Layout layout={layout} node={node} commit={commit} />}
        <Padding node={node} pad={pad} commit={commit} />
      </>}
    </Group>}
  </div>;
}

const css = `
.sui-extras {
  background: #202126; color: #eceef2; font: 12px/1.35 Inter, system-ui, sans-serif;
  font-variant-numeric: tabular-nums; min-width: 0; user-select: none;
}
.sui-extras .sui-extra-group { border-top: 1px solid #35363e; padding: 4px 0; }
.sui-extras .sui-extra-row { display: flex; align-items: center; min-width: 0; gap: 6px; }
.sui-extras .sui-extra-row > span { margin-right: auto; color: #babcc8; }
.sui-extras button, .sui-extras select, .sui-extras .sui-extra-field {
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  background: #303139; color: #eceef2; font: inherit; min-width: 0;
  border: 1px solid transparent; border-radius: 6px; height: 28px; padding: 0 7px;
}
.sui-extras button { color: #c1c3ce; padding: 0 6px; cursor: pointer; }
.sui-extras button:hover:not(:disabled) { color: white; background: #393a43; border-color: #515360; }
.sui-extras button[aria-pressed="true"] { color: var(--selected-text); background: var(--accent-wash); }
.sui-extras button:focus-visible, .sui-extras select:focus-visible {
  outline: 2px solid var(--accent-2); outline-offset: 1px;
}
.sui-extras button:disabled { cursor: default; }
.sui-extras .sui-extra-group > .sui-extra-row button { background: transparent; }
.sui-extras .sui-extra-row button.sui-extra-heading {
  flex: 1; justify-content: flex-start; padding: 0; color: inherit; font-weight: 600; opacity: 1;
}
.sui-extras .sui-extra-heading small { margin-left: auto; color: var(--dim); font-weight: 400; font-size: 11px; }
.sui-extras .sui-extra-heading[aria-expanded="true"] svg { transform: rotate(90deg); }
.sui-extras .sui-extra-heading:disabled svg { visibility: hidden; }
.sui-extras .sui-extra-fields, .sui-extras .sui-extra-pairs {
  display: grid; grid-template-columns: minmax(0, 1fr); gap: 6px; padding: 4px 0 6px;
}
.sui-extras .sui-extra-pairs { grid-template-columns: repeat(2, minmax(0, 1fr)); padding: 0; }
.sui-extras .sui-extra-modes button, .sui-extras select, .sui-extras .sui-extra-field {
  flex: 1 1 0; margin: 0;
}
.sui-extras select { padding: 0 4px; cursor: pointer; }
.sui-extras .sui-extra-field:focus-within { border-color: var(--accent-2); }
.sui-extras .sui-extra-field span { color: var(--dim); font-size: 11px; flex: none; }
.sui-extras .sui-extra-field input {
  min-width: 0; background: transparent; border: none; outline: none; box-shadow: none;
  font: inherit; color: inherit; user-select: text; width: 0; flex: 1; padding: 0; margin: 0; height: 100%;
}
.sui-extras .sui-extra-field input[inputmode="decimal"] { text-align: right; }
.sui-extras .sui-extra-color { padding-left: 4px; }
.sui-extras .sui-extra-field input[type="color"] {
  flex: none; width: 19px; height: 19px; border-radius: 4px; cursor: pointer; overflow: hidden;
}
.sui-extras input[type="color"]::-webkit-color-swatch-wrapper { padding: 0; }
.sui-extras input[type="color"]::-webkit-color-swatch { border: 1px solid #ffffff24; border-radius: 4px; }
.sui-extras .sui-extra-wrap { display: flex; gap: 6px; padding: 0 7px; align-items: center; cursor: pointer; }
.sui-extras .sui-extra-wrap input { cursor: pointer; accent-color: var(--accent-2); margin: 0; width: 14px; height: 14px; }
`;
