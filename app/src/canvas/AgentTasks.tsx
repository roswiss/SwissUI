import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Copy, MousePointer2, Plus, Trash2, UsersRound, X } from "lucide-react";
import type { Workspace } from "./useWorkspace";
import { tree } from "./model";
import "./agentTasks.css";

type Props = { ws: Workspace; ids: string[]; copy: (s: string) => void };
type Task = { token: string; name: string; brief: string; ids: string[]; cursorColor: string };

// UI drafts survive a tab switch, but never enter the design file or localStorage.
const drafts = new Map<string, Task[]>();
const palette = ["#A68CFF", "#30D5B2", "#FFB44C", "#F480A9", "#51BFFF", "#DFD668", "#EF773C"];
function task(name: string, brief: string, cursorColor: string, ids: string[] = []): Task {
  const token = Array.from(crypto.getRandomValues(new Uint8Array(4)), n => n.toString(16).padStart(2, "0")).join("");
  return { token, name, brief, cursorColor, ids: [...ids] };
}
function templates() {
  return [
    task("Layout", "Prüfe Abstände, Ausrichtung und Umbruch für PC und Handy. Korrigiere nur Position, Grösse und Layout.",palette[0]),
    task("Grafik", "Verfeinere Farben, Verläufe und Symbole der zugewiesenen Ebenen. Erhalte ihre Positionen, Texte und Aktionen.",palette[1]),
    task("Text", "Prüfe Lesbarkeit, Beschriftung und Textumbruch. Erhalte Zustandsbindungen und ändere nur den Text und seine Formatierung.",palette[2]),
  ];
}
function nextColor(tasks: Task[]) {
  const taken = new Set(tasks.map(t => t.cursorColor));
  const next = palette.find(c => !taken.has(c));
  if (next) return next;
  let color;
  do {
    color = "#" + Array.from(crypto.getRandomValues(new Uint8Array(3)), v => (96 + v % 160).toString(16)).join("").toUpperCase();
  } while (taken.has(color));
  return color;
}

function assignment(t: Task, ws: Workspace, tasks: Task[]) {
  const duplicates = tasks.some(other => other !== t && other.name.trim().toLowerCase() === t.name.trim().toLowerCase());
  const agent = t.name.trim() + (duplicates ? "-" + t.token.slice(0, 5) : "");
  const thread = "sui-" + t.token;
  const prefix = "a" + t.token + "-";
  const page = { path: ws.path, pageId: ws.pageId };
  const inspect = { ...page, properties: true, ...(t.ids.length ? { ids:t.ids } : {}) };
  const live = { thread, path:ws.path, ...(t.ids.length ? { focus:t.ids[0] } : {}) };
  return [
    "Agent " + JSON.stringify(agent),
    "Aufgabe " + JSON.stringify(t.brief.trim()),
    "Neue Ebenen und Aktionen erhalten ausschliesslich das ID-Präfix " + prefix + " und einen eigenen kurzen Namen in kebab-case.",
    t.ids.length ? "Arbeite nur in den zugewiesenen Teilbäumen. Prüfe die Ebenen-IDs vor jeder Änderung."
      : "Es gibt keine feste Auswahl. Grenze deine Arbeit vor dem Schreiben auf eindeutig zugehörige Ebenen ein und koordiniere unklare Zuständigkeiten.",
    "Melde den Start mit rui_live " + JSON.stringify({ ...live, note:agent + " · " + ws.pageId + " · Beginn" }),
    "Lies rui_inspect " + JSON.stringify(inspect),
    "Ergänze für rui_canvas die konkreten ops und ersetze die kopierte revision durch die frisch gelesene revision aus rui_inspect. Arbeite möglichst in kleinen Schritten mit jeweils 1–12 zusammengehörigen Operationen.",
    JSON.stringify({ ...page, agent, thread, cursorColor:t.cursorColor, revision:ws.revision, merge:true, dryRun:true }),
    ws.editable ? "Prüfe das Ergebnis des dryRun. Speichere gültige Änderungen mit demselben Parametersatz und dryRun=false. Bei einem Konflikt zuerst erneut lesen, fremde Änderungen erhalten und die eigenen ops neu prüfen."
      : "Diese Ansicht ist schreibgeschützt. Bleibe bei dryRun=true und liefere einen Vorschlag ohne Speicherung.",
    "Halte rui_live mit demselben thread beim Fokuswechsel, nach Änderungen und spätestens alle 60 Sekunden aktuell. Setze focus auf die gerade bearbeitete Ebenen-ID. Nenne den Agentennamen und den tatsächlichen Fortschritt in note. Verwende nur echte Live-Aktivität, keine Wiedergabe.",
    "Prüfe das Ergebnis mit rui_inspect. Berichte geänderte IDs, Revision, Befunde und offene Punkte. Ersetze die Abschlussnotiz durch das tatsächliche Ergebnis, auch bei einer Blockade.",
    "Schliesse deinen Thread ab mit rui_live " + JSON.stringify({ ...live, note:agent + " · Ergebnis", done:true }),
  ].join("\n");
}

function prompt(tasks: Task[], ws: Workspace, selected?: Task) {
  const page = ws.pages.find(p => p.id === ws.pageId)?.name || ws.pageId;
  return [
    !selected ? "Koordiniere in Codex die folgenden Aufträge mit je einem eigenen Agenten, soweit parallele Agenten verfügbar sind. Starte unabhängige Aufträge parallel. Bearbeite überlappende Bereiche und globale Änderungen nacheinander. Falls nötig, führe die Aufträge selbst nacheinander aus und benenne das ehrlich."
      : "Übernimm in Codex den folgenden SwissUI-Auftrag.",
    "Arbeite mit dem MCP-Server swissui-studio auf Seite " + JSON.stringify(page) + ". Lies zuerst rui_guide, rui_documents und rui_canvas_help. Verwende die angegebene Datei. Verändere keine anderen Projekte und überspringe keine Sperren.",
    ...(selected ? [selected] : tasks).map(t => assignment(t, ws, tasks)),
    "Führe die abschliessende Geräteprüfung zentral mit rui_measure für PC und Handy durch. Zeige alle erzeugten Testbilder und Ergebnisse. Melde echte Konflikte und verbleibende Einschränkungen. Kein Export und kein Upload ohne Auftrag.",
    "rui_measure " + JSON.stringify({path:ws.path,pageId:ws.pageId,devices:["desktop","phone"],images:true}),
  ].join("\n\n");
}

export default function AgentTasks(props: Props) {
  const workspace = JSON.stringify([props.ws.id,props.ws.path,props.ws.pageId]);
  return <Team key={workspace} {...props} workspace={workspace}/>;
}

function Team({ ws, ids, copy, workspace }: Props & {workspace:string}) {
  const [tasks, setTasks] = useState(() => drafts.get(workspace) || templates());
  const [open, toggle] = useState(tasks[0]?.token || "");
  useEffect(() => { drafts.set(workspace, tasks); }, [workspace,tasks]);
  const nodes = tree(ws.document);
  const current = [...new Set(ids)].filter(id => nodes.has(id));
  const valid = (t: Task) => !!t.name.trim() && !!t.brief.trim() && t.ids.every(id => nodes.has(id));
  function update(next: Task[]) {
    setTasks(next);
  }
  function patch(t: Task, data: Partial<Task>) {
    update(tasks.map(other => other.token === t.token ? { ...other,...data } : other));
  }
  function overlap(t: Task) {
    const others = new Set(tasks.filter(x => x !== t).flatMap(x => x.ids));
    const own = new Set(t.ids);
    for (const id of [...others,...own]) {
      let key: string | undefined = id;
      while (key) {
        if ((own.has(id) && others.has(key)) || (others.has(id) && own.has(key))) return true;
        key = nodes.get(key)?.parent?.id;
      }
    }
    return false;
  }
  return <section className="sui-agents">
    <div className="sa-head"><UsersRound/><strong>Agent tasks</strong>
      <button type="button" title="Add agent" aria-label="Add agent" onClick={() => {
        const add = task("Agent " + (tasks.length+1), "", nextColor(tasks), current);
        update([...tasks,add]); toggle(add.token);
      }}><Plus/></button>
    </div>
    <p>Set session names and cursor colors locally. Copy tasks into Codex to start.</p>
    {tasks.map(t => {
      const name = t.name.trim() || "Unbenannt";
      const expanded = open === t.token;
      const stale = t.ids.some(id => !nodes.has(id));
      return <div key={t.token} className="sa-card">
        <div className="sa-row">
          <button type="button" className="sa-toggle" aria-expanded={expanded} onClick={() => toggle(expanded ? "" : t.token)}>
            {expanded ? <ChevronDown/> : <ChevronRight/>}<i style={{backgroundColor:t.cursorColor}}/><b>{name}</b><small>{t.ids.length || "–"}</small></button>
          <button type="button" title="Copy task" aria-label={name+" kopieren"} disabled={!valid(t)}
            onClick={() => copy(prompt(tasks,ws,t))}><Copy/></button>
          <button type="button" title="Remove agent" aria-label={name+" entfernen"} disabled={tasks.length === 1}
            onClick={() => { const next = tasks.filter(x => x !== t); update(next); if (expanded) toggle(next[0]?.token || ""); }}><Trash2/></button>
        </div>
        {expanded && <div className="sa-fields">
          <div className="sa-identity">
            <label>Session name<input maxLength={26} value={t.name} onChange={e => patch(t,{name:e.target.value})}/></label>
            <label>Color<input type="color" aria-label="Cursor color" title={t.cursorColor} value={t.cursorColor}
              onChange={e => patch(t,{cursorColor:e.target.value.toUpperCase()})}/></label>
          </div>
          <label>Task<textarea rows={4} placeholder="What should this agent edit?" value={t.brief}
            onChange={e => patch(t,{brief:e.target.value})}/></label>
          <button type="button" className="sa-assign" disabled={!current.length} onClick={() => patch(t,{ids:current})}>
            <MousePointer2/>Auswahl übernehmen{current.length ? " ("+current.length+")" : ""}</button>
          {t.ids.map(id => <button key={id} type="button" className="sa-id" title={id} aria-label={id+" aus Auftrag entfernen"}
            onClick={() => patch(t,{ids:t.ids.filter(x => x !== id)})}>
            <span>{nodes.get(id)?.node.name || id}</span><X/></button>)}
          {!t.ids.length && <small>With no selection the task covers the current page.</small>}
          <code title="Live thread">sui-{t.token}</code>
        </div>}
        {stale && <p className="sa-warning">A layer is missing. Refresh the selection.</p>}
        {!stale && overlap(t) && <p className="sa-warning">Edit overlapping layers one at a time.</p>}
      </div>;
    })}
    {!ws.editable && <p>Read-only template. Tasks are limited to review.</p>}
    <button type="button" className="sa-copy" disabled={!tasks.every(valid)} onClick={() => copy(prompt(tasks,ws))}>
      <Copy/>Copy all tasks</button>
    {!tasks.every(valid) && <small>Check names, tasks and assigned layers.</small>}
  </section>;
}
