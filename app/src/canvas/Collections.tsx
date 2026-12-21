import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { ChevronDown, Link2, Link2Off, Pencil, Plus, Trash2, X } from "lucide-react";
import { pathTo, type RuiDoc, type RuiNode } from "../lib/rui";
import { meta, tree, uid, type Op } from "./model";
import "./collections.css";

type Kind = "color"|"number"|"text"|"boolean";
type Alias = {alias:string;collection?:string};
type Value = string|number|boolean|Alias;
type Variable = {name:string;kind:Kind;values:Record<string,Value>};
type Group = {name:string;active:string;modes:string[];variables:Record<string,Variable>};
type Groups = Record<string, Group>;
type Binding = {collection:string;variable:string};
type Local = {
  collections?:Groups;
  bindings?:Record<string,Record<string,Binding>>;
  modeOverrides?:Record<string,Record<string,string>>;
  instances?:Record<string,{map:Record<string,string>;sources?:Record<string,string>}>;
};
type Props = {doc:RuiDoc;selected?:RuiNode;commit:(ops:Op[])=>void};
type Editor = {kind:"new"|"manage"|"variable";id?:string};
const kinds:Record<Kind,string> = {color:"Farbe",text:"Text",number:"Zahl",boolean:"Boolean"};
const short:Record<Kind,string> = {color:"",text:"T",number:"#",boolean:"◐"};
const fields:Record<string,string> = {
  BackgroundColor3:"Fläche", TextColor3:"Textfarbe", ImageColor3:"Bildton", Color:"Kontur",
  BackgroundTransparency:"Flächentransparenz", TextTransparency:"Texttransparenz",
  ImageTransparency:"Bildtransparenz", ScrollBarImageColor3:"Scrollbalken",
  GroupColor3:"Gruppenfarbe", GroupTransparency:"Gruppentransparenz", TextSize:"Schriftgrad",
  Visible:"Sichtbar", Enabled:"Aktiviert", TextWrapped:"Textumbruch", Rotation:"Drehung",
  PlaceholderText:"Platzhalter", PlaceholderColor3:"Platzhalterfarbe", Thickness:"Stärke",
  Transparency:"Transparenz", BorderColor3:"Rahmenfarbe", BorderSizePixel:"Rahmenstärke",
  LineHeight:"Zeilenhöhe", TextStrokeColor3:"Textkontur", TextStrokeTransparency:"Konturtransparenz",
  TextScaled:"Text skalieren", Scale:"Massstab", ClipsDescendants:"Inhalt zuschneiden",
  ScrollBarImageTransparency:"Scrolltransparenz", ScrollBarThickness:"Balkenstärke",
};
const initial:Record<Kind,Value> = {color:"#9D87FF",boolean:true,text:"",number:16};
const op = (collection:string, action:string, data:Partial<Op>={}):Op => ({op:"collection",collection,action,...data});
const aliasOf = (value:Value|undefined):value is Alias => !!value && typeof value === "object";
const validHex = (v:Value) => /^#[0-9a-f]{6}$/i.test(String(v));

function targets(node:RuiNode|undefined, kind:Kind):string[] {
  if (!node || "component" in node) return [];
  const cls = node.className;
  const gui = ["TextLabel","TextBox","TextButton","ImageLabel","ImageButton","Frame","CanvasGroup","ScrollingFrame","ViewportFrame"].includes(cls);
  const text = cls.startsWith("Text"), image = cls.startsWith("Image");
  if (kind === "text") return cls === "TextBox" ? ["Text","PlaceholderText"] : text ? ["Text"] : [];
  if (kind === "boolean") return gui ? [
    "Visible", ...(text ? ["TextWrapped","TextScaled"] : []), "Active","ClipsDescendants","Interactable","Selectable",
    ...(cls === "TextBox" ? ["MultiLine","TextEditable"] : []), ...(cls === "ScrollingFrame" ? ["ScrollingEnabled"] : [])
  ] : ["UIStroke","ScreenGui","UIGradient"].includes(cls) ? ["Enabled"] : [];
  if (kind === "color") return gui ? [
    ...(text ? ["TextColor3"] : image ? ["ImageColor3"] : []), "BackgroundColor3",
    ...(cls === "CanvasGroup" ? ["GroupColor3"] : []), ...(cls === "TextBox" ? ["PlaceholderColor3"] : []),
    ...(cls === "ScrollingFrame" ? ["ScrollBarImageColor3"] : []), ...(text ? ["TextStrokeColor3"] : []), "BorderColor3"
  ] : cls === "UIStroke" ? ["Color"] : [];
  if (cls === "UIStroke") return ["Thickness","Transparency","ZIndex"];
  if (cls === "UIScale") return ["Scale"];
  if (cls === "ScreenGui") return ["DisplayOrder"];
  return gui ? [
    ...(text ? ["TextSize","LineHeight","TextTransparency","TextStrokeTransparency"] : image ? ["ImageTransparency"] : []),
    ...(cls === "CanvasGroup" ? ["GroupTransparency"] : []),
    ...(cls === "ScrollingFrame" ? ["ScrollBarThickness","ScrollBarImageTransparency"] : []),
    "BackgroundTransparency","Rotation","ZIndex","LayoutOrder","BorderSizePixel"
  ] : [];
}

function selectedModes(doc:RuiDoc, data:Local, id?:string) {
  const modes:Record<string,string> = {};
  const sources = new Map<string,string>();
  for (const ref of Object.values(data.instances || {})) {
    for (const [source,clone] of Object.entries(ref.map)) sources.set(clone,ref.sources?.[clone] || source);
  }
  for (const key of id ? pathTo(doc,id) : []) {
    const seen = new Set<string>();
    let from = sources.get(key);
    while (from && !seen.has(from)) {
      seen.add(from);
      for (const [cid,mode] of Object.entries(data.modeOverrides?.[from] || {}))
        if (!Object.hasOwn(modes,cid)) modes[cid] = mode;
      from = sources.get(from);
    }
    Object.assign(modes, data.modeOverrides?.[key]);
  }
  return modes;
}

function resolve(groups:Groups, modes:Record<string,string>, cid:string, vid:string) {
  const seen = new Set<string>();
  while (!seen.has(cid+"/"+vid)) {
    seen.add(cid+"/"+vid);
    const group = groups[cid];
    const value = group?.variables[vid]?.values[modes[cid] || group.active];
    if (!aliasOf(value)) return value;
    cid = value.collection || cid;
    vid = value.alias;
  }
}

function Dialog({title,children,close}:{title:string;children:ReactNode;close:()=>void}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current!;
    d.showModal();
    d.querySelector<HTMLInputElement>("input")?.focus();
    return () => d.close();
  }, []);
  return createPortal(<dialog ref={ref} aria-label={title} className="sui-collection-editor"
    onKeyDown={e => e.stopPropagation()} onCancel={close}>
    <header><strong>{title}</strong><button type="button" onClick={close} aria-label="Close"><X size={16}/></button></header>
    {children}
  </dialog>,document.body);
}

function Manage({cid,group,save,close}:{cid:string;group?:Group;save:Props["commit"];close:()=>void}) {
  const [name,setName] = useState(group?.name || "");
  const [mode,setMode] = useState(group ? "" : "Standard");
  const [rename,setRename] = useState(group?.modes || []);
  const [from,setFrom] = useState(group?.active || "");
  const ready = !!name.trim() && (!!group || !!mode.trim()) &&
    (!mode || (!!mode.trim() && !group?.modes.includes(mode) && !rename.includes(mode))) &&
    rename.every((value,i) => !!value.trim() && (!group?.modes.includes(value) || group.modes[i] === value)) &&
    new Set(rename).size === rename.length;
  return <Dialog title={group ? "Sammlung bearbeiten" : "Neue Sammlung"} close={close}>
    <form onSubmit={e => {
      e.preventDefault();
      if (!ready) return;
      if (!group) return save([op(cid,"create",{name,modes:[mode]})]);
      const ops:Op[] = [];
      if (name !== group.name) ops.push(op(cid,"rename",{name}));
      if (mode) ops.push(op(cid,"addMode",{mode,from}));
      rename.forEach((name,i) => {
        if (name !== group.modes[i]) ops.push(op(cid,"renameMode",{mode:group.modes[i],name}));
      });
      if (ops.length) save(ops); else close();
    }}>
      <label>Name<input placeholder="e.g. Appearance" maxLength={160} required value={name} onChange={e => setName(e.target.value)}/></label>
      {group && <div className="sc-modes"><span>Modes</span>
        {group.modes.map((m,i) => <div className="sc-row" key={m}>
          <input aria-label={"Modus "+m} required maxLength={160} value={rename[i]}
            onChange={e => setRename(rename.map((x,j) => i===j ? e.target.value : x))}/>
          <button type="button" className="sc-delete" disabled={rename.length === 1}
            title={"Modus "+m+" entfernen"} aria-label={"Modus "+m+" entfernen"}
            onClick={() => {if (confirm("Modus «"+m+"» und seine Werte entfernen?")) save([op(cid,"removeMode",{mode:m})]);}}>
            <Trash2 size={14}/></button>
        </div>)}
      </div>}
      <label>{group ? "Modus hinzufügen" : "Erster Modus"}
        <input maxLength={160} value={mode} disabled={!!group && rename.length >= 64} required={!group}
          placeholder="Mode name" onChange={e => setMode(e.target.value)}/></label>
      {group && !!mode && <label>Copy values from<select value={from} onChange={e => setFrom(e.target.value)}>
        {group.modes.map(m => <option key={m} value={m}>{m}</option>)}</select></label>}
      {!ready && !!name.trim() && <small>Use a unique name for each mode.</small>}
      <footer>
        {group && <button type="button" className="sc-delete" onClick={() => {
          if (confirm("Sammlung «"+group.name+"» samt Variablen entfernen?")) save([op(cid,"remove")]);
        }}>Delete</button>}
        <button type="button" onClick={close}>Cancel</button><button disabled={!ready} className="sc-primary">{group ? "Save" : "Create"}</button>
      </footer>
    </form>
  </Dialog>;
}

function ValueInput({kind,value,set,mode}:{kind:Kind;value:Value;set:(v:Value)=>void;mode:string}) {
  if (aliasOf(value)) return null;
  if (kind === "boolean") return <select aria-label={mode} value={String(value)} onChange={e => set(e.target.value === "true")}>
    <option value="true">True</option><option value="false">False</option></select>;
  if (kind === "text") return <textarea aria-label={mode} rows={2} maxLength={65535} value={String(value)} onChange={e => set(e.target.value)}/>;
  if (kind === "number") return <input aria-label={mode} type="number" step="any" required value={String(value)} onChange={e => set(e.target.value)}/>;
  return <div className="sc-row">
    <input aria-label={"Farbwahl "+mode} type="color" value={validHex(value) ? String(value) : "#000000"}
      onChange={e => set(e.target.value.toUpperCase())}/>
    <input aria-label={mode} maxLength={7} value={String(value)} pattern="#[a-fA-F0-9]{6}" required onChange={e => set(e.target.value)}/>
  </div>;
}

function EditVariable({cid,groups,id,save,close}:{cid:string;groups:Groups;id?:string;save:Props["commit"];close:()=>void}) {
  const group = groups[cid];
  const current = id ? group.variables[id] : undefined;
  const [name,setName] = useState(current?.name || "");
  const [kind,setKind] = useState<Kind>(current?.kind || "color");
  const [values,setValues] = useState<Record<string,Value>>(current?.values || {});
  const aliases = Object.entries(groups).flatMap(([key,g]) => Object.entries(g.variables)
    .filter(([vid,v]) => v.kind === kind && !(key===cid && vid===id))
    .map(([vid,v]) => ({label:g.name+" / "+v.name,key:key+"/"+vid})));
  const entries = group.modes.map(m => {
    const raw = Object.hasOwn(values,m) ? values[m] : initial[kind];
    return {m,raw,value:kind === "number" && !aliasOf(raw) ? Number(raw) : raw};
  });
  return <Dialog title={current ? "Variable bearbeiten" : "Neue Variable"} close={close}>
    <form onSubmit={e => {
      e.preventDefault();
      if (!name.trim()) return;
      if (!current) return save([op(cid,"variable",{variable:uid("var"),name,kind,values:Object.fromEntries(entries.map(({m,value}) => [m,value]))})]);
      const ops:Op[] = [];
      if (name !== current.name) ops.push(op(cid,"rename",{variable:id,name}));
      for (const {m,value} of entries) {
        if (JSON.stringify(value) !== JSON.stringify(current.values[m])) ops.push(op(cid,"set",{variable:id,mode:m,value}));
      }
      if (ops.length) save(ops); else close();
    }}>
      <div className="sc-columns">
        <label>Name<input required placeholder="e.g. Accent" value={name} maxLength={160} onChange={e => setName(e.target.value)}/></label>
        <label>Type<select disabled={!!current} value={kind} onChange={e => {setKind(e.target.value as Kind);setValues({});}}>
          {Object.entries(kinds).map(([k,label]) => <option key={k} value={k}>{label}</option>)}</select></label>
      </div>
      <div className="sc-modes">
        {entries.map(({m,raw}) => {
          const set = (value:Value) => setValues({...values,[m]:value});
          const pointer = aliasOf(raw) ? (raw.collection || cid)+"/"+raw.alias : "";
          return <div key={m} className="sc-entry">
            <strong>{m}</strong>
            <div className="sc-columns">
              {!aliasOf(raw) && <ValueInput kind={kind} value={raw} mode={m} set={set}/>}
              {(aliases.length>0 || pointer) && <select aria-label={"Alias "+m} className={pointer ? "sc-alias" : ""}
                value={pointer} onChange={e => {
                  const [collection,alias] = e.target.value.split("/");
                  set(alias ? {collection,alias} : initial[kind]);
                }}>
                <option value="">Custom value</option>
                {aliases.map(a => <option key={a.key} value={a.key}>↳ {a.label}</option>)}
              </select>}
            </div>
          </div>;
        })}
      </div>
      <footer>
        {current && <button type="button" className="sc-delete" onClick={() => {
          if (confirm("Variable «"+current.name+"» entfernen?")) save([op(cid,"removeVariable",{variable:id})]);
        }}>Delete</button>}
        <button type="button" onClick={close}>Cancel</button><button className="sc-primary" disabled={!name.trim()}>{current ? "Save" : "Create"}</button>
      </footer>
    </form>
  </Dialog>;
}

export default function Collections({doc,selected,commit}:Props) {
  const data = meta(doc) as Local;
  const groups = data.collections || {};
  const [choice,setChoice] = useState("");
  const [binding,setBinding] = useState("");
  const [editor,setEditor] = useState<Editor>();
  const [query,setQuery] = useState("");
  const cid = Object.hasOwn(groups,choice) ? choice : Object.keys(groups)[0] || "";
  const group = groups[cid];
  const frame = selected ? tree(doc).get(selected.id) : undefined;
  const node = frame?.node;
  const id = node?.id;
  const modes = selectedModes(doc,data,id);
  const direct = id ? data.modeOverrides?.[id]?.[cid] : undefined;
  const all = Object.entries(group?.variables || {});
  const bound = id ? data.bindings?.[id] || {} : {};
  const active = group && (modes[cid] || group.active);
  const close = () => setEditor(undefined);
  function save(ops:Op[]) {
    if (ops[0].action === "create") setChoice(String(ops[0].collection));
    commit(ops); close();
  }
  const filtered = all.filter(([,v]) => v.name.toLowerCase().includes(query.trim().toLowerCase()));
  return <div className="sv-group sui-collections">
    <div className="sv-row"><strong>Collections <small>{Object.keys(groups).length}</small></strong>
      <button type="button" className="sv-add" title="New collection" aria-label="New collection" onClick={() => setEditor({kind:"new"})}><Plus size={15}/></button></div>
    {group ? <>
      <div className="sv-row">
        <select value={cid} aria-label="Collection" onChange={e => {setChoice(e.target.value);setQuery("");setBinding("");}}>
          {Object.entries(groups).map(([c,g]) => <option key={c} value={c}>{g.name}</option>)}</select>
        <button type="button" aria-label="Edit collection" title="Edit collection and modes" onClick={() => setEditor({kind:"manage"})}><Pencil size={13}/></button>
      </div>
      <label>Page mode<select value={group.active} onChange={e => commit([op(cid,"switch",{mode:e.target.value})])}>
        {group.modes.map(m => <option key={m} value={m}>{m}</option>)}</select></label>
      {id && <div className="sv-target">
        <span title={node?.name || id}>{node?.name || id}</span>
        <select aria-label="Mode for layer and children" value={direct || ""} disabled={frame?.blocked}
          onChange={e => commit([op(cid,"override",{id,mode:e.target.value || null})])}>
          <option value="">Erben{direct ? "" : " · "+active}</option>
          {group.modes.map(m => <option key={m} value={m}>{m}</option>)}
        </select>
        {Object.entries(bound).map(([property,b]) => <div key={property} className="sv-row">
          <span title={property}><small>{fields[property] || property}</small>{groups[b.collection]?.variables[b.variable]?.name}</span>
          <button type="button" aria-label={"Bindung lösen "+property} title="Unbind" disabled={frame?.blocked}
            onClick={() => commit([op(b.collection,"unbind",{id,property})])}><Link2Off size={13}/></button>
        </div>)}
      </div>}
      <div className="sv-row"><strong>Variables <small>{all.length}</small></strong>
        <button type="button" className="sv-add" title="New variable" aria-label="New variable" onClick={() => setEditor({kind:"variable"})}><Plus size={15}/></button></div>
      {(all.length>6 || query) && <input type="search" placeholder="Find variables" aria-label="Find variables" value={query} onChange={e => setQuery(e.target.value)}/>}
      {all.length===0 && <small>Create a color, number, text or boolean.</small>}
      {all.length>0 && !node && <small>Select a layer to bind.</small>}
      {frame?.blocked && <small>Layer locked.</small>}
      {filtered.map(([vid,v]) => {
        const value = resolve(groups,modes,cid,vid);
        const alias = aliasOf(v.values[active]);
        const options = targets(node,v.kind);
        const linked = Object.values(bound).some(b => b.collection===cid && b.variable===vid);
        return <div key={vid}>
          <div className="sv-color" data-active={linked}>
            <button type="button" className="sv-swatch" aria-label={v.name+" bearbeiten"}
              style={{backgroundColor:v.kind==="color" && typeof value==="string" ? value : undefined}}
              onClick={() => setEditor({kind:"variable",id:vid})}>{short[v.kind]}</button>
            <button type="button" className="sv-link" title={v.name+" · "+kinds[v.kind]+" · "+active} onClick={() => setEditor({kind:"variable",id:vid})}>
              <span>{v.name}</span><small>{alias ? "↳ " : ""}{typeof value==="boolean" ? value ? "Wahr" : "Falsch" : String(value ?? "–") || "Empty"}</small>
            </button>
            {options.length>0 && <button type="button" title="Bind to layer" aria-label={v.name+" verknüpfen"}
              disabled={frame?.blocked} onClick={() => setBinding(binding===vid ? "" : vid)}>
              {binding===vid ? <ChevronDown size={13}/> : <Link2 size={13}/>}</button>}
          </div>
          {binding===vid && !!options.length && !frame?.blocked && <select aria-label="Bind property" value="" onChange={e => {
            commit([op(cid,"bind",{id,property:e.target.value,variable:vid})]); setBinding("");
          }}>
            <option value="" disabled>Select property</option>
            {options.map(p => <option key={p} value={p}>{fields[p] || p}{bound[p] ? " · ersetzen" : ""}</option>)}
          </select>}
        </div>;
      })}
    </> : <small>Create modes for themes, text and other values.</small>}
    {editor?.kind==="new" && <Manage cid={uid("group")} close={close} save={save}/>}
    {editor?.kind==="manage" && group && <Manage cid={cid} group={group} close={close} save={save}/>}
    {editor?.kind==="variable" && group && <EditVariable cid={cid} groups={groups} id={editor.id} close={close} save={save}/>}
  </div>;
}
