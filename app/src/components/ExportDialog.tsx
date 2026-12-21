import { useEffect, useState } from "react";
import { download, makeZip } from "../lib/zip";

type Tab = "react" | "instances";
interface ReactExport { ok: boolean; module?: string; files?: Record<string, string>; log: string }

export interface CodeBundle {react:ReactExport;script:string}
export function ExportDialog({ docId, docName, onClose, bundle }: { docId: string; docName: string; onClose(): void; bundle?:CodeBundle }) {
  const [tab, setTab] = useState<Tab>("react");
  const [react, setReact] = useState<ReactExport | null>(null);
  const [file, setFile] = useState<string>("init.luau");
  const [script, setScript] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const q = "?id=" + encodeURIComponent(docId);

  useEffect(() => {
    if (bundle) {
      setReact(bundle.react);
      setScript(bundle.script);
      if(bundle.react.files && !bundle.react.files[file])setFile(Object.keys(bundle.react.files)[0]);
      return;
    }
    fetch("/api/export/react-luau" + q).then((r) => r.json()).then((r: ReactExport) => {
      setReact(r);
      if (r.files && !r.files[file]) setFile(Object.keys(r.files)[0]);
    }).catch((e) => setReact({ ok: false, log: String(e) }));
    fetch("/api/export/instances" + q).then((r) => r.json()).then((r) => setScript(r.script ?? r.error));
  }, [q,bundle]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if(e.key==="Escape"){e.preventDefault();onClose();} };
    addEventListener("keydown", esc);
    return () => removeEventListener("keydown", esc);
  }, [onClose]);

  const shown = tab === "react" ? react?.files?.[file] ?? "" : script ?? "";
  const copy = async () => { await navigator.clipboard.writeText(shown); setCopied(true); setTimeout(() => setCopied(false), 1500); };

  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <header>
          <h2>Export: {docName}</h2>
          <div className="seg">
            <button className={tab === "react" ? "on" : ""} onClick={() => setTab("react")}>React Luau</button>
            <button className={tab === "instances" ? "on" : ""} onClick={() => setTab("instances")}>Instances (Studio)</button>
          </div>
          <div className="spacer" />
          <button onClick={onClose} aria-label="Close">✕</button>
        </header>

        {tab === "react" && (
          <p className="explain">
            Deterministischer Code für <code>jsdotlua/react</code> 17. Der Ordner ist ein Rojo-kompatibles ModuleScript;
            im Spiel <code>require(...).mount(PlayerGui, props)</code> aufrufen.
          </p>
        )}
        {tab === "instances" && (
          <p className="explain">
            Ein Script für Roblox Studio: in <b>ServerScriptService</b> einfügen und einmal ausführen. Es baut die ScreenGui(s) mit echten
            StyleSheets, Tokens und StyleRules in <b>StarterGui</b> and <b>ReplicatedStorage</b>. Danach kann das Script weg.
          </p>
        )}

        <div className="modal-body">
          {tab === "react" && (
            <nav className="files">
              {!react && <p className="dim pad">Exporting…</p>}
              {react?.files && Object.keys(react.files).map((f) => (
                <button key={f} className={f === file ? "on" : ""} onClick={() => setFile(f)}>{f}</button>
              ))}
            </nav>
          )}
          <div className="code-wrap">
            {tab === "react" && react && !react.ok && <pre className="code err">{react.log || "Export fehlgeschlagen"}</pre>}
            {(tab === "instances" || react?.ok) && <pre className="code">{shown || "…"}</pre>}
          </div>
        </div>

        <footer>
          {tab === "react" && react?.log && react.ok && <span className="dim small log">{react.log.split("\n").slice(-1)[0]}</span>}
          <div className="spacer" />
          <button onClick={copy} disabled={!shown}>{copied ? "Kopiert ✓" : "Copy"}</button>
          {tab === "react" && react?.ok && react.files && (
            <button className="primary" onClick={() => download((react.module ?? "UI") + ".zip", makeZip(Object.fromEntries(Object.entries(react.files!).map(([k, v]) => [`${react.module}/${k}`, v]))))}>
              Alle Dateien (.zip)
            </button>
          )}
          {tab === "instances" && script && (
            <button className="primary" onClick={() => download(docName.replace(/\W+/g, "") + "_Import.server.luau", script)}>Download script</button>
          )}
        </footer>
      </div>
    </div>
  );
}
