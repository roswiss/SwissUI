import { useState } from "react";
import { ArrowRight, Check, LockKeyhole, MousePointerClick, Play, Plus, Unlink, X } from "lucide-react";
import type { RuiDoc, RuiNode } from "../lib/rui.ts";
import { surface, tree, uid, type Frame, type Op } from "./model.ts";
import "./prototype.css";
import {motionFor,transitions,speeds,type Motion} from "./motion";

type Props = { doc: RuiDoc; selected?: RuiNode; commit: (ops: Op[]) => void; play: () => void };
type Mode = "toggle" | "show" | "hide" | "navigate" | "action";
type Action = { id: string; kind: string; variable?: string; value?: unknown; description?: string;
  signal?: string; animation?: string; theme?: string };
type Variable = { source?: string; type: string; default?: unknown };
type Events = Record<string, string[]>;
type Destination = { frame: Frame; key?: string; initial: boolean; reason?: string };
const modes = { toggle: "Sichtbarkeit wechseln", show: "Show", hide: "Hide",
  navigate: "Zum Frame wechseln", action: "Vorhandene Aktion" };
const triggers: Record<string,string> = { Activated: "Beim Aktivieren", MouseEnter: "Maus hinein",
  MouseLeave: "Maus hinaus", MouseButton1Click: "Linksklick", SelectionGained: "Fokus erhalten", SelectionLost: "Fokus verloren" };
const supported = new Set(["toggleState", "setState", "setTheme"]);
const label = (n: RuiNode) => n.name || n.id;
const actionsOf = (doc: RuiDoc) => (doc.actions || []) as Action[];
const variablesOf = (doc: RuiDoc) => (doc.state as {variables?: Record<string,Variable>})?.variables || {};
const eventsOf = (n: RuiNode) => (n.events || {}) as Events;
const variablePrefix = (n: RuiNode) => "suiVisible_" + n.id.replaceAll("-", "_") + "_";
const own = (a?: Action) => !!a && /^proto-(toggle|show|hide|from|to)-[a-f0-9]{8}$/.test(a.id)
  && /^suiVisible_[a-z0-9_]+_[a-f0-9]{8}_[dtf]$/.test(a.variable || "") && a.description?.startsWith("SwissUI · ");
const title = (a: Action) => a.description?.replace(/^SwissUI · /, "") ||
  (a.kind === "setState" ? `${a.variable} = ${JSON.stringify(a.value)}` :
    a.kind === "toggleState" ? `${a.variable} wechseln` : a.theme || a.signal || a.animation || a.id);

function destination(doc: RuiDoc, frame: Frame): Destination {
  const raw = frame.node.properties?.Visible;
  const base = { frame, initial: raw !== false };
  if (frame.blocked) return { ...base, reason: "Gesperrt" };
  if (frame.node.repeat || "component" in frame.node) return { ...base, reason: "Instanz" };
  if (raw === undefined || typeof raw === "boolean") return base;
  // Only manage bindings created here. A map, a token or an external variable
  // may control other behaviour and must survive a prototype edit unchanged.
  const key = (raw as { $state?: string } | null)?.$state;
  const state = key && variablesOf(doc)[key];
  if (key && key.slice(0, -10) === variablePrefix(frame.node) && state && state.type === "boolean" && state.source === "local" &&
      Object.keys(raw as object).length === 1 && actionsOf(doc).some(a => own(a) && a.variable === key)) {
    return { frame, key, initial: !!state.default };
  }
  return { ...base, reason: "Sichtbarkeit gebunden" };
}

function ancestors(frames: Map<string,Frame>, node: RuiNode) {
  const result: Frame[] = [];
  let current = frames.get(node.id);
  while (current?.parent) {
    current = frames.get(current.parent.id);
    if (current) result.push(current);
  }
  return result;
}

function connect(button: RuiNode, event: string, target: Destination, mode: Exclude<Mode,"action">,
                 initial: boolean, source?: Destination): Op[] {
  if (target.reason || (mode === "navigate" && (!source || source.reason))) return [];
  const ops: Op[] = [], ids = [...(eventsOf(button)[event] || [])];
  const suffix = uid("proto").slice(-8);
  function add(d: Destination, behavior: "toggle"|"show"|"hide"|"from"|"to", visible: boolean) {
    const node = d.frame.node, original = node.properties?.Visible;
    // The final letter records whether Visible was absent, true or false.
    const variable = d.key || variablePrefix(node) + uid("v").slice(-8) + "_" + (original === undefined ? "d" : original ? "t" : "f");
    if (!d.key) {
      ops.push({ op: "state", id: variable, value: { type: "boolean", source: "local", default: visible } },
        { op: "edit", id: node.id, properties: { Visible: { $state: variable } } });
    }
    const toggle = behavior === "toggle", show = behavior === "show" || behavior === "to";
    const id = "proto-" + behavior + "-" + suffix;
    const description = "SwissUI · " + label(node) + (toggle ? " umschalten" : show ? " einblenden" : " ausblenden");
    ops.push({ op: "action", value: { id, variable, description,
      ...(toggle ? { kind: "toggleState" } : { kind: "setState", value: show }) } });
    ids.push(id);
  }
  if (mode === "navigate" && source) add(source, "from", true);
  add(target, mode === "navigate" ? "to" : mode, initial);
  return [...ops, { op: "link", id: button.id, event, actions: ids }];
}

function disconnect(doc: RuiDoc, button: RuiNode, event: string, index: number): Op[] {
  const events = { ...eventsOf(button) }, ids = events[event];
  const actions = new Map(actionsOf(doc).map(a => [a.id, a]));
  const selected = actions.get(ids[index]);
  // A frame transition is one user gesture backed by two ordered setState actions.
  const pair = own(selected) && /^proto-(from|to)-/.test(selected!.id) ? selected!.id.slice(-8) : undefined;
  const remove = (id: string, i: number) => i === index || !!(pair && own(actions.get(id))
    && /^proto-(from|to)-/.test(id) && id.endsWith("-" + pair));
  const remaining = ids.filter((id,i) => !remove(id,i));
  if (remaining.length) events[event] = remaining;
  else delete events[event]; // Empty event arrays are invalid in the native schema.
  const ops: Op[] = [{ op: "edit", id: button.id, events }];
  const frames = tree(doc);
  const used = new Set<string>();
  for (const {node} of frames.values()) {
    const links = node.id === button.id ? events : eventsOf(node);
    for (const id of Object.values(links).flat()) {
      const key = actions.get(id)?.variable;
      if (key) used.add(key);
    }
  }
  const removed = new Set(ids.filter(remove).map(id => actions.get(id)).filter(own).map(a => a?.variable));
  for (const frame of frames.values()) {
    if (!surface(frame.node)) continue;
    const d = destination(doc, frame);
    if (!d.key || !removed.has(d.key) || used.has(d.key)) continue;
    const original = d.key.slice(-1);
    ops.push({ op: "edit", id: frame.node.id, properties: { Visible: original === "d" ? null : original === "t" } });
  }
  return ops;
}

function Connections({ doc, selected: button, commit }: Props & { selected: RuiNode }) {
  const [event, setEvent] = useState("Activated");
  const [mode, setMode] = useState<Mode>("toggle");
  const [choice, setChoice] = useState("");
  const [visible, setVisible] = useState<boolean>();
  const [confirm, setConfirm] = useState("");
  const frames = tree(doc), sourcePath = ancestors(frames, button);
  const blocked = frames.get(button.id)?.blocked;
  const events = eventsOf(button), linked = events[event] || [];
  const actions = actionsOf(doc), byId = new Map(actions.map(a => [a.id, a]));
  const targets = [...frames.values()].filter(f => surface(f.node) && !ancestors(frames, f.node).some(p => p.node.id === button.id))
    .map(f => destination(doc, f));
  const action = mode === "action", navigating = mode === "navigate";
  const target = targets.find(d => d.frame.node.id === choice);
  const from = target && navigating ? sourcePath.find(p => surface(p.node) && p.parent?.id === target.frame.parent?.id
    && p.node.id !== choice) : undefined;
  const source = from && destination(doc, from);
  const inside = sourcePath.some(p => p.node.id === choice);
  const initial = target?.key ? target.initial : inside || (visible ?? (mode === "hide"));
  const conflict = (d?: Destination) => !!d?.key && linked.some(id => byId.get(id)?.variable === d.key);
  const issue = action ? (linked.includes(choice) ? "Aktion bereits zugewiesen" : "") :
    target?.reason || source?.reason || (navigating && target && !source ? "Wähle einen benachbarten Frame." :
      conflict(target) || conflict(source) ? "Dieses Ereignis steuert den Frame bereits." : "");
  const submit = () => {
    if (blocked || issue || !choice) return;
    if (action && byId.has(choice)) commit([{ op: "link", id: button.id, event, actions: [...linked, choice] }]);
    else if (!action && target) commit(connect(button, event, target, mode, initial, source));
    setChoice(""); setVisible(undefined); setConfirm("");
  };
  const available = actions.filter(a => !own(a) || targets.some(d => d.key && d.key === a.variable));
  const actionAllowed = available.some(a => a.id === choice);
  const effect=motionFor(doc,button.id,event)??{kind:"none",duration:350,easing:"ease-in-out"};
  const setEffect=(fields:Partial<Motion>)=>commit([{op:"transition",id:button.id,event,...effect,...fields}]);
  return <>
    <div className="sp-title"><MousePointerClick size={15}/><strong title={button.id}>{label(button)}</strong>
      {blocked && <LockKeyhole size={13} aria-label="Locked"/>}</div>
    {Object.entries(events).map(([name, ids]) => <section className="sp-links" key={name}>
      <h4 title={name}>{triggers[name] || name}</h4>
      {ids.map((id,i) => {
        const a = byId.get(id), key = name + ":" + i + ":" + id;
        const undo = () => { commit(disconnect(doc, button, name, i)); setConfirm(""); };
        return <div className="sp-link" key={key}>
          <ArrowRight size={13}/><div><strong title={id}>{a ? title(a) : id}</strong>
            <small>{a?.kind || "Aktion fehlt"}{a && !supported.has(a.kind) ? " · Nur Export" : ""}</small></div>
          {!blocked && (confirm === key ? <>
            <button title="Remove link" aria-label="Remove link" onClick={undo}><Check size={14}/></button>
            <button title="Cancel" aria-label="Cancel" onClick={() => setConfirm("")}><X size={14}/></button>
          </> : <button title="Unlink" aria-label={`Verknüpfung ${id} lösen`}
            onClick={() => own(a) ? undo() : setConfirm(key)}><Unlink size={13}/></button>)}
        </div>;
      })}
    </section>)}
    {blocked ? <p>Unlock the button or its group to edit connections.</p> :
      <fieldset className="sp-edit">
        <h4>New connection</h4>
        <label>Trigger<select value={event} onChange={e => setEvent(e.target.value)}>
          {[...new Set([...Object.keys(triggers), ...Object.keys(events)])].map(k =>
            <option key={k} value={k}>{triggers[k] || k}</option>)}
        </select></label>
        <label>Transition<select aria-label="Transition" value={effect.kind} onChange={e=>setEffect({kind:e.target.value as Motion["kind"]})}>
          {Object.entries(transitions).map(([k,v])=><option key={k} value={k}>{v}</option>)}
        </select></label>
        {effect.kind!=="none"&&<>
          <label>Duration in ms<input type="number" aria-label="Duration in ms" min="0" max="10000" step="10" defaultValue={effect.duration} key={event+effect.duration}
            onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur()}} onBlur={e=>{const duration=Math.round(Math.max(0,Math.min(10000,+e.target.value)));if(duration!==effect.duration)setEffect({duration})}}/></label>
          <label>Curve<select aria-label="Curve" value={effect.easing} onChange={e=>setEffect({easing:e.target.value as Motion["easing"]})}>
            {Object.entries(speeds).map(([k,v])=><option key={k} value={k}>{v}</option>)}
          </select></label>
          <p>Applies to this trigger in preview. Respects reduced motion.</p>
        </>}
        <label>Behavior<select value={mode} onChange={e => { setMode(e.target.value as Mode); setChoice(""); setVisible(undefined); }}>
          {Object.entries(modes).map(([k,v]) => <option key={k} value={k}>{v}</option>)}
        </select></label>
        <label>{action ? "Aktion" : "Zielframe"}<select value={choice} onChange={e => { setChoice(e.target.value); setVisible(undefined); }}>
          <option value="">{action ? "Aktion wählen" : "Frame wählen"}</option>
          {action ? available.map(a => <option key={a.id} value={a.id} disabled={linked.includes(a.id)}>
            {title(a)} · {a.id}</option>) : targets.map(({frame:f,reason}) =>
            <option key={f.node.id} value={f.node.id} disabled={!!reason}>{label(f.node)} · {reason || f.node.id}</option>)}
        </select></label>
        {target && !action && !navigating && !target.reason && <label className="sp-check">
          <input type="checkbox" checked={initial} disabled={!!target.key || inside} onChange={e => setVisible(e.target.checked)}/>
          Beim Start sichtbar</label>}
        {source && !issue && <p>{label(source.frame.node)} → {label(target!.frame.node)}</p>}
        <div aria-live="polite">{issue ? <p>{issue}</p> : action && !available.length ? <p>No actions yet.</p>
          : !action && !targets.length ? <p>Create a destination frame first.</p> : null}</div>
        <button className="sp-add" disabled={!!issue || (action ? !actionAllowed : !target)} onClick={submit}>
          <Plus size={14}/>{action ? "Aktion zuweisen" : "Verbinden"}</button>
        {event !== "Activated" && <p>Preview with mouse or keyboard. Press Tab to move focus.</p>}
      </fieldset>}
  </>;
}

export default function Prototype(props: Props) {
  const selected = props.selected;
  return <div className="sui-prototype">
    <button className="sp-play" onClick={props.play}><Play size={14}/>Start preview</button>
    {selected && ["TextButton","ImageButton"].includes(selected.className)
      ? <Connections key={selected.id} {...props} selected={selected}/>
      : <div className="sp-empty"><MousePointerClick size={22}/><strong>Select button</strong>
        <p>Select a text or image button to open a menu or trigger an action.</p></div>}
  </div>;
}
