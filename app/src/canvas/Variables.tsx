import { useState } from "react";
import { pathTo, rootsOf, type RuiDoc, type RuiNode } from "../lib/rui";
import { meta, tree, typed, uid, type Op } from "./model";
import "./variables.css";
import Collections from "./Collections";

type Props = { doc:RuiDoc; resolved:RuiDoc; selected?:RuiNode; commit:(ops:Op[])=>void };
type Token = { $type?:string; value?:unknown; $token?:string };
type Rule = { id:string; selector:string; properties?:Record<string,Token>; priority?:number };
type Sheet = {
  id:string; name?:string; role?:string; tokens?:Record<string,Token>; rules?:Rule[];
  derives?:{stylesheet?:string; activeTheme?:boolean}[];
};
type Color = { key:string; sheet:Sheet; hex:string; alias?:string };
type Instance = { name:string; variant?:string; props?:Record<string,unknown> };
const sheets = (doc:RuiDoc) => (doc.stylesheets || []) as Sheet[];
const hexPattern = /^#[0-9a-f]{6}$/i;
const targets:Record<string,string> = {
  BackgroundColor3:"Fläche", TextColor3:"Text", ImageColor3:"Bildton", Color:"Kontur",
  ScrollBarImageColor3:"Scrollbalken", PlaceholderColor3:"Platzhalter",
};

function colorFields(node?:RuiNode):string[] {
  if (!node) return [];
  switch (node.className) {
    case "TextLabel": case "TextButton": return ["TextColor3", "BackgroundColor3"];
    case "TextBox": return ["TextColor3", "BackgroundColor3", "PlaceholderColor3"];
    case "ImageLabel": case "ImageButton": return ["ImageColor3", "BackgroundColor3"];
    case "ScrollingFrame": return ["BackgroundColor3", "ScrollBarImageColor3"];
    case "Frame": case "CanvasGroup": case "ViewportFrame": return ["BackgroundColor3"];
    case "UIStroke": return ["Color"];
    default: return [];
  }
}

// Gleiche Reihenfolge wie beim Rendern. Ein Alias kann seinerseits einen Alias referenzieren.
function scope(doc:RuiDoc, id?:string, found = new Map<string,Sheet>()) {
  const s = sheets(doc).find(s => s.id === id);
  if (s && !found.has(s.id)) {
    found.set(s.id, s);
    for (const d of s.derives || []) scope(doc, d.activeTheme ? doc.themes?.default : d.stylesheet, found);
  }
  return found;
}

function palette(doc:RuiDoc) {
  const colors:Color[] = [];
  for (const sheet of sheets(doc)) {
    if (sheet.role === "theme" && doc.themes?.default && sheet.id !== doc.themes.default) continue;
    const chain = [...scope(doc, sheet.id).values()];
    for (const [key, token] of Object.entries(sheet.tokens || {})) {
      let value:Token|undefined = token;
      const seen = new Set<string>();
      while (value?.$token && !seen.has(value.$token)) {
        const next:string = value.$token;
        seen.add(next);
        value = chain.find(s => Object.hasOwn(s.tokens || {}, next))?.tokens?.[next];
      }
      if (value?.$type === "Color3" && typeof value.value === "string" && hexPattern.test(value.value))
        colors.push({key, sheet, hex:value.value, alias:token.$token});
    }
  }
  return colors;
}

function bindingTag(property:string) {
  return "SwissUI_" + property + "_";
}

// TokenRef ist nur in Regeln erlaubt. Jede Verknüpfung ersetzt genau einen expliziten Farbwert.
// Die bisherige Stil-Hierarchie bleibt bestehen, auch wenn die verknüpfte Datei extern ist.
export function bindColor(doc:RuiDoc, resolved:RuiDoc, node:RuiNode, property:string, color:Color):Op[] {
  const screen = rootsOf(doc).find(n => n.id === pathTo(doc, node.id)[0]);
  if (!screen) return [];
  const local = sheets(doc).find(s => s.id === screen.styleLink && s.role === "design");
  const ops:Op[] = [];
  const localBindings = (meta(doc) as {bindings?:Record<string,Record<string,unknown>>}).bindings?.[node.id];
  if (localBindings?.[property]) ops.push({op:"collection", action:"unbind", id:node.id, property});
  const reachable = scope(resolved, screen.styleLink);
  const derives = local?.derives?.slice() ?? (screen.styleLink ? [{stylesheet:screen.styleLink}] : []);
  if (!reachable.has(color.sheet.id))
    derives.push(color.sheet.role === "theme" && resolved.themes?.default === color.sheet.id
      ? {activeTheme:true} : {stylesheet:color.sheet.id});
  const design = local || {id:uid("design"), name:"CanvasStyles", role:"design"};
  if (!local || derives.length !== (local.derives?.length ?? 0))
    ops.push({op:"sheet", value:{...design, derives}});
  if (!local) ops.push({op:"edit", id:screen.id, styleLink:design.id});

  const tags = node.tags || [];
  const prefix = bindingTag(property);
  const old = tags.find((t):t is string => typeof t === "string" && t.startsWith(prefix));
  // Beim Duplizieren werden Tags mitkopiert. Nur die gewählte Ebene neu verknüpfen.
  const shared = old && [...tree(doc).values()].some(f => f.node.id !== node.id && f.node.tags?.includes(old));
  const rule = old && !shared ? local?.rules?.find(r => r.selector === "." + old) : undefined;
  const id = rule?.id ?? uid("binding");
  const tag = rule && old ? old : prefix + id.slice(-8);
  const properties:Record<string,unknown> = {[property]:null};
  const background = property === "BackgroundColor3";
  if (background && !localBindings?.BackgroundTransparency && node.properties?.BackgroundTransparency === 1)
    properties.BackgroundTransparency = 0;
  ops.push({op:"rule", sheet:design.id, value:{id, selector:"." + tag, priority:100,
    properties:{[property]:{$token:color.key}}}});
  ops.push({op:"edit", id:node.id, tags:[...tags.filter(t => t !== old), tag], properties,
    ...(background && node.children?.some(c => c.className === "UIGradient") ? {gradient:null} : {})});
  return ops;
}

function ColorForm({color, existing, save, cancel}:{
  color?:Color; existing:Set<string>; save:(key:string, hex:string)=>void; cancel:()=>void;
}) {
  const [key, setKey] = useState(color?.key ?? "");
  const [hex, setHex] = useState(color?.hex ?? "#9D87FF");
  const nameOK = /^[A-Za-z_][A-Za-z0-9_]*$/.test(key) && !(key in Object.prototype);
  const duplicate = !color && existing.has(key);
  const valid = nameOK && !duplicate && hexPattern.test(hex);
  return <form className="sv-form" onSubmit={e => { e.preventDefault(); if (valid) save(key,hex.toUpperCase()); }}
    onKeyDown={e => { if (e.key === "Escape") { e.stopPropagation(); cancel(); } }}>
    <input aria-label="Variable name" placeholder="e.g. Accent" value={key} autoFocus={!color}
      readOnly={!!color} onChange={e => setKey(e.target.value)} />
    <div className="sv-row">
      <input aria-label="Select color" type="color" value={hexPattern.test(hex) ? hex : "#000000"}
        onChange={e => setHex(e.target.value.toUpperCase())} />
      <input aria-label="Hex color" value={hex} autoFocus={!!color} spellCheck={false} maxLength={7}
        onChange={e => setHex(e.target.value)} />
    </div>
    {duplicate ? <small>Name already in use.</small> : key && !nameOK ?
      <small>Start with A–Z or _. Digits are allowed after the first character.</small> : null}
    <div className="sv-row"><button type="button" onClick={cancel}>Cancel</button>
      <button className="sv-primary" disabled={!valid}>{color ? "Save" : "Create"}</button></div>
  </form>;
}

function InstanceFields({instance,id,commit}:{instance:Instance; id:string; commit:Props["commit"]}) {
  return <div className="sv-group">
    <strong>{instance.name}</strong>{instance.variant && <small>Variante · {instance.variant}</small>}
    {Object.entries(instance.props || {}).map(([key,v]) => {
      function update(value:unknown) {
        if (v !== value) commit([{op:"variant", id, props:{[key]:value}}]);
      }
      if (typeof v === "boolean") return <label className="sv-row" key={key}>{key}
        <input type="checkbox" checked={v} onChange={e => update(e.target.checked)} /></label>;
      if (typeof v !== "string" && typeof v !== "number")
        return <small key={key}>{key} · Strukturierter Wert</small>;
      return <label key={JSON.stringify([id,key,v])}>{key}
        <input type={typeof v === "number" ? "number" : "text"} defaultValue={v} onKeyDown={e => {
          if (e.key === "Enter") e.currentTarget.blur();
          if (e.key === "Escape") { e.currentTarget.value = String(v); e.currentTarget.blur(); }
        }} onBlur={e => {
          if (typeof v === "string") update(e.target.value);
          else if (Number.isFinite(e.target.valueAsNumber)) update(e.target.valueAsNumber);
          else e.currentTarget.value = String(v);
        }} />
      </label>;
    })}
  </div>;
}

export default function Variables({doc,resolved,selected,commit}:Props) {
  const [edit, setEdit] = useState<string>();
  const [choice, setChoice] = useState<{id:string; property:string}>();
  const [filter, setFilter] = useState("");
  const frame = selected && tree(doc).get(selected.id);
  const node = frame?.node;
  const instance = (node as (RuiNode & {component?:Instance}) | undefined)?.component;
  const fields = frame?.blocked || instance ? [] : colorFields(node);
  const field = choice && choice.id === node?.id && fields.includes(choice.property) ? choice.property : fields[0];
  const colors = palette(resolved);
  const local = new Set(sheets(doc).map(s => s.id));
  const keys = new Set(sheets(resolved).flatMap(s => Object.keys(s.tokens || {})));
  const states = (resolved.state as {variables?:Record<string,{type:string; default?:unknown; mock?:unknown}>})?.variables || {};
  const visible = colors.filter(c => c.key.toLowerCase().includes(filter.trim().toLowerCase()));
  const root = node && rootsOf(doc).find(n => n.id === pathTo(doc, node.id)[0]);
  const active = [...scope(resolved,root?.styleLink).values()];
  const binding = node && field && node.properties?.[field] == null
    ? active.flatMap(s => s.rules || []).find(r => r.selector.startsWith("." + bindingTag(field)) &&
        node.tags?.includes(r.selector.slice(1)))?.properties?.[field]?.$token : undefined;

  function form(color?:Color) {
    return <ColorForm key={edit} color={color} existing={keys} cancel={() => setEdit(undefined)}
      save={(key,hex) => {
        const sheet = color?.sheet ?? sheets(doc).find(s => s.role === "tokens");
        const id = sheet?.id ?? uid("palette");
        const ops:Op[] = [];
        if (!sheet) ops.push({op:"sheet", value:{id,name:"Palette",role:"tokens"}});
        ops.push({op:"token", sheet:id, key, value:typed("Color3", hex)});
        commit(ops);
        setEdit(undefined);
        setFilter("");
      }} />;
  }

  return <div className="sui-vars">
    <Collections doc={doc} selected={node} commit={commit}/>
    {node && instance && !frame?.blocked && <InstanceFields id={node.id} instance={instance} commit={commit}/>}
    <div className="sv-group">
      <div className="sv-row"><strong>Colors <small>{colors.length}</small></strong>
        <button type="button" className="sv-add" title="Create local color variable" aria-label="New color variable"
          onClick={() => setEdit(edit === "new" ? undefined : "new")}>+</button></div>
      {edit === "new" && form()}
      {colors.length > 0 && (field && node ?
        <div className="sv-target">
          <div className="sv-row"><span title={node.name}>{node.name || node.id}</span>
            <select aria-label="Target color" value={field} onChange={e => setChoice({id:node.id,property:e.target.value})}>
              {fields.map(f => <option value={f} key={f}>{targets[f]}</option>)}
            </select></div>
          {field === "BackgroundColor3" && node.children?.some(n => n.className === "UIGradient")
            ? <small>Choosing a color replaces the gradient.</small> : <small>Choose a color name to link it.</small>}
        </div>
        : <small>{frame?.blocked ? "Ebene gesperrt." : "Ebene zum Verknüpfen auswählen."}</small>)}
      {(colors.length > 6 || filter) && <input type="search" aria-label="Find colors" value={filter}
        placeholder="Find colors" onChange={e => setFilter(e.target.value)} />}
      {!visible.length && edit !== "new" && <small>{colors.length ? "Keine Treffer." : "Mit + eine Farbvariable anlegen."}</small>}
      {visible.map(c => {
        const key = c.sheet.id + ":" + c.key;
        const imported = !local.has(c.sheet.id);
        const conflict = active.find(s => Object.hasOwn(s.tokens || {}, c.key));
        const shadowed = conflict && conflict.id !== c.sheet.id;
        const bound = binding === c.key && !shadowed;
        if (edit === key && !imported && !c.alias) return form(c);
        return <div key={key} className="sv-color" data-active={bound}>
          <button type="button" className="sv-swatch" disabled={imported || !!c.alias}
            style={{backgroundColor:c.hex}} aria-label={c.key+" bearbeiten"} onClick={() => setEdit(key)}
            title={imported ? "Bibliothek · schreibgeschützt" : c.alias ? "Alias von "+c.alias : "Farbwert bearbeiten"} />
          <button type="button" className="sv-link" disabled={!node || !field || !!shadowed}
            title={shadowed ? "Gleichnamige Farbe bereits aktiv" : c.key+" · "+(c.sheet.name || c.sheet.id)}
            onClick={() => node && field && commit(bindColor(doc,resolved,node,field,c))}>
            <span>{c.key}</span><small>{c.alias ? "↳ "+c.alias : c.hex}{imported ? " · Bibliothek" : ""}</small>
          </button>
          {bound && <span aria-label="Linked" className="sv-bound">✓</span>}
        </div>;
      })}
    </div>
    <details className="sv-group" open><summary>Styles <small>{sheets(resolved).length}</small></summary>
      {sheets(resolved).map(s => <div key={s.id} className="sv-item">
        <span title={s.id}>{s.name || s.id}</span>
        <small>{local.has(s.id) ? "Lokal" : "Bibliothek"} · {s.role === "theme" ?
          (s.id === resolved.themes?.default ? "Aktives Theme" : "Theme") : s.role === "tokens" ?
          Object.keys(s.tokens || {}).length+" Variablen" : (s.rules || []).length+" Regeln"}</small>
      </div>)}
      {!sheets(resolved).length && <small>No stylesheets.</small>}
    </details>
    <details className="sv-group" open><summary>States <small>{Object.keys(states).length}</small></summary>
      {Object.entries(states).map(([key,s]) => {
        const value = s.mock ?? s.default;
        return <div className="sv-item" key={key}><span>{key}</span>
          <small>{s.type} · {Array.isArray(value) ? value.length+" Einträge" : String(value ?? "–")}</small></div>;
      })}
      {!Object.keys(states).length && <small>No states.</small>}
    </details>
  </div>;
}
