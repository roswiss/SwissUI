// Vite-Plugin: Dokumente finden, beobachten und an die Vorschau melden; Renderer und Export bereitstellen.
//
// Beobachtete Ordner: schema/examples und documents/ im Repo, dazu alles aus RUI_WATCH
// (mehrere Pfade mit ";" getrennt). Ein Dokument ist jede .json-Datei mit "target": "roblox"
// und schemaVersion. Bei jeder Aenderung geht ein HMR-Ereignis "rui:docs" an den Browser.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";
import type { Plugin, ViteDevServer } from "vite";
import type { IncomingMessage, ServerResponse } from "node:http";
import { saveReference } from "./reference.ts";
import { canvasRequest } from "./canvas.ts";

const IGNORE_DIRS = new Set(["node_modules", ".git", "out", "dist", "fixtures", "snapshots", "__pycache__", "calibration", ".cache", ".venv", "assets-raw"]);
const MAX_BYTES = 8 * 1024 * 1024;
const IMAGE_TYPES: Record<string, string> = { ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif" };

// Heartbeat aus <repo>/.rui-live/<thread>.json (geschrieben von tools/rui-live.mjs oder einer Pipeline)
export interface LiveEntry {
  key: string; // Pfad der Heartbeat-Datei
  thread: string;
  doc: string | null; // absoluter Dokumentpfad = DocEntry.id
  focus: string | null;
  note: string | null;
  status: "working" | "done";
  updatedAt: string;
}

export interface DocEntry {
  id: string; // absoluter Pfad, URL-kodiert vom Client
  label: string; // Pfad relativ zum Beobachtungsordner
  root: string; // Gruppe: Repo-Ordner bzw. erster Unterordner eines RUI_WATCH-Ordners
  own: boolean; // liegt im Repo dieser App
  name: string; // meta.name oder Dateiname
  mtime: number;
}

function isDocText(text: string): boolean {
  // billig vorfiltern, dann sicher parsen
  if (!/"target"\s*:\s*"roblox"/.test(text) || !/"schemaVersion"/.test(text)) return false;
  return true;
}

export function ruiPlugin(): Plugin {
  let generating = false;
  let classifying = false;
  const appDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
  const repo = path.resolve(appDir, "..");
  const localLive=path.join(repo,".rui-live");
  fs.mkdirSync(localLive,{recursive:true});
  const roots = [path.join(repo, "schema", "examples"), path.join(repo, "documents"),localLive];
  for (const p of (process.env.RUI_WATCH || "").split(";").map((s) => s.trim()).filter(Boolean)) roots.push(path.resolve(p));
  const uniqRoots = [...new Set(roots)].filter((r) => fs.existsSync(r));
  // Ordner, die in einem anderen Beobachtungsordner liegen, nicht doppelt beobachten
  const watchRoots = uniqRoots.filter((r) => !uniqRoots.some((o) => o !== r && r.startsWith(o + path.sep)));

  const docs = new Map<string, DocEntry>();
  const rootLabel = (r: string) => path.basename(r) || r;
  const live = new Map<string, LiveEntry>();
  const pinned = new Set<string>(); // Dokumente aus Heartbeats: auch in sonst uebersprungenen Ordnern beobachten
  const rootOf = (file: string) => watchRoots.find((r) => file.startsWith(r + path.sep)) ?? path.dirname(file);
  const isHeartbeat = (rel: string) => /(^|[\\/])\.rui-live[\\/][^\\/]+\.json$/.test(rel);

  function readHeartbeat(file: string): boolean {
    let j: Record<string, unknown>;
    try { j = JSON.parse(fs.readFileSync(file, "utf8")); } catch { return live.delete(file); }
    if (!j || typeof j.thread !== "string") return live.delete(file);
    const base = path.dirname(path.dirname(file)); // Repo-Ordner, in dem .rui-live liegt
    const doc = typeof j.doc === "string" && j.doc ? path.resolve(base, j.doc) : null;
    if (doc && fs.existsSync(doc)) { pinned.add(doc); consider(doc, rootOf(doc)); }
    live.set(file, {
      key: file, thread: j.thread, doc: doc && docs.has(doc) ? doc : null,
      focus: typeof j.focus === "string" ? j.focus : null, note: typeof j.note === "string" ? j.note : null,
      status: j.status === "done" ? "done" : "working", updatedAt: typeof j.updatedAt === "string" ? j.updatedAt : new Date().toISOString(),
    });
    return true;
  }

  function consider(file: string, root: string): boolean {
    if (!file.endsWith(".json")) return false;
    let st: fs.Stats;
    try { st = fs.statSync(file); } catch { return docs.delete(file); }
    if (!st.isFile() || st.size > MAX_BYTES) return docs.delete(file);
    let text: string;
    try { text = fs.readFileSync(file, "utf8"); } catch { return false; }
    if (!isDocText(text)) return docs.delete(file);
    let name = path.basename(file, ".json");
    try { const j = JSON.parse(text); if (j.meta && j.meta.name) name = j.meta.name; } catch { /* halb geschrieben: trotzdem listen */ }
    const prev = docs.get(file);
    const rel = path.relative(root, file).split(path.sep).join("/");
    const own = file.startsWith(repo + path.sep);
    const parts = rel.split("/");
    // Ordner aus RUI_WATCH (z. B. mehrere Repo-Klone): nach erstem Unterordner gruppieren
    const grouped = !own && parts.length > 1;
    const group = own ? path.basename(repo) : grouped ? parts[0] : rootLabel(root);
    const label = own ? path.relative(repo, file).split(path.sep).join("/") : grouped ? parts.slice(1).join("/") : rel;
    docs.set(file, { id: file, label, root: group, own, name, mtime: st.mtimeMs });
    return !prev || prev.mtime !== st.mtimeMs;
  }

  function scan(dir: string, root: string, depth = 0) {
    if (depth > 8) return;
    let entries: fs.Dirent[];
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch { return; }
    for (const e of entries) {
      const p = path.join(dir, e.name);
      if (e.isDirectory() && e.name === ".rui-live") {
        for (const h of fs.readdirSync(p)) if (h.endsWith(".json")) readHeartbeat(path.join(p, h));
      } else if (e.isDirectory()) { if (!IGNORE_DIRS.has(e.name) && !e.name.startsWith(".")) scan(p, root, depth + 1); }
      else if (e.isFile() && isHeartbeat(p)) readHeartbeat(p);
      else if (e.isFile()) consider(p, root);
    }
  }

  const ignored = (rel: string) => rel.split(/[\\/]/).some((seg) => IGNORE_DIRS.has(seg) || (seg.startsWith(".") && seg.length > 1));

  function sendJSON(res: ServerResponse, code: number, body: unknown) {
    res.statusCode = code;
    res.setHeader("Content-Type", "application/json; charset=utf-8");
    res.setHeader("Cache-Control", "no-store");
    res.end(JSON.stringify(body));
  }
  function sendText(res: ServerResponse, type: string, text: string) {
    res.setHeader("Content-Type", type + "; charset=utf-8");
    res.setHeader("Cache-Control", "no-store");
    res.end(text);
  }
  const query = (req: IncomingMessage) => new URL(req.url || "/", "http://x").searchParams;
  // Lokale Bild-Assets (doc.assets[].source.file, relativ zum Repo des Dokuments) fuer die Vorschau.
  // Nur Bilddateien, nur innerhalb des App-Repos oder eines Repos/Ordners mit bekannten Dokumenten.
  function assetFromQuery(req: IncomingMessage): string | null {
    const rel = query(req).get("file");
    if (!rel || path.isAbsolute(rel) || rel.split(/[\\/]/).includes("..")) return null;
    if (!IMAGE_TYPES[path.extname(rel).toLowerCase()]) return null;
    const bases = new Set<string>([repo]);
    for (const id of docs.keys()) {
      let d = path.dirname(id);
      while (!fs.existsSync(path.join(d, ".git")) && path.dirname(d) !== d) d = path.dirname(d);
      bases.add(fs.existsSync(path.join(d, ".git")) ? d : path.dirname(id));
    }
    for (const b of bases) {
      const f = path.resolve(b, rel);
      if (f.startsWith(b + path.sep) && fs.existsSync(f) && fs.statSync(f).isFile()) return f;
    }
    return null;
  }

  // Design-Datei einbinden (imports, Issue #13): StyleSheets und themes wie im Python-Werkzeug (schema/design.py)
  function withDesign(file: string, text: string): string {
    let doc: Record<string, any>;
    try { doc = JSON.parse(text); } catch { return text; }
    const imports: unknown = doc.imports;
    if (!Array.isArray(imports) || imports.length === 0 || typeof imports[0] !== "string") return text;
    try {
      const dpath = path.resolve(path.dirname(file), imports[0]);
      const design = JSON.parse(fs.readFileSync(dpath, "utf8"));
      doc.stylesheets = [...(design.stylesheets || []), ...(doc.stylesheets || [])];
      if (design.themes && !doc.themes) doc.themes = design.themes;
      delete doc.imports;
      return JSON.stringify(doc);
    } catch {
      return text; // Fehler meldet der Validator (V12)
    }
  }

  function docFromQuery(req: IncomingMessage): string | null {
    const id = query(req).get("id");
    return id && docs.has(id) ? id : null; // nur bekannte Dokumente ausliefern
  }

  // Python-Interpreter: PYTHON, sonst .venv im Repo, sonst python/python3 aus dem PATH
  function python(): string {
    const venv = path.join(repo, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
    return process.env.PYTHON?.trim().replace(/^"|"$/g, "") || (fs.existsSync(venv) ? venv : process.platform === "win32" ? "python" : "python3");
  }

  // ai/rui.py mit JSON auf stdin ausfuehren, Ausgabe (JSON) zurueckgeben
  function runRui(args: string[], stdin: string): Promise<Record<string, unknown>> {
    return new Promise((resolve) => {
      const py = python();
      const p = spawn(py, [path.join(repo, "ai", "rui.py"), ...args], { cwd: repo, env: { ...process.env, PYTHONIOENCODING: "utf-8" } });
      let out = "";
      let err = "";
      p.stdout.on("data", (d) => (out += d));
      p.stderr.on("data", (d) => (err += d));
      p.on("error", (e) => resolve({ ok: false, error: "Python nicht gefunden: " + e.message }));
      p.on("close", (code) => {
        try { resolve(JSON.parse(out)); } catch { resolve({ ok: false, error: (err || out).trim() || `rui.py beendet mit Code ${code}` }); }
      });
      p.stdin.end(stdin);
    });
  }

  function readBody(req: IncomingMessage, maxBytes = MAX_BYTES): Promise<unknown> {
    return new Promise((resolve, reject) => {
      let size = 0;
      const chunks: Buffer[] = [];
      req.on("data", (c: Buffer) => {
        size += c.length;
        if (size > maxBytes) { reject(new Error("Anfrage zu gross")); return; }
        chunks.push(c);
      });
      req.on("end", () => {
        if (size > maxBytes) return;
        try { resolve(JSON.parse(Buffer.concat(chunks).toString("utf8"))); }
        catch { reject(new Error("Kein gueltiges JSON")); }
      });
      req.on("error", reject);
    });
  }

  // Studio-Plugin: Aenderungen aus Studio als Patch-Ops (Format von ai/rui_core.patch) ins Dokument schreiben
  async function studioPatch(req: IncomingMessage): Promise<[number, unknown]> {
    const f = docFromQuery(req);
    if (!f) return [404, { ok: false, error: "Dokument unbekannt" }];
    if (f.startsWith(path.join(repo,".rui-studio","pages")+path.sep))
      return [403, {ok:false, error:"Exportseiten sind schreibgeschützt. Bitte den Entwurf im Canvas bearbeiten."}];
    if (!f.startsWith(repo + path.sep)) return [400, { ok: false, error: "Nur Dokumente in diesem Repository koennen aus Studio geaendert werden" }];
    const body = (await readBody(req)) as { ops?: unknown };
    if (!Array.isArray(body.ops) || body.ops.length === 0) return [400, { ok: false, error: "ops fehlt" }];
    const r = await runRui(["patch", path.relative(repo, f)], JSON.stringify(body.ops));
    return [200, r];
  }

  // Studio-Plugin: Auswahl aus Studio als neues Dokument in documents/ speichern
  async function studioNew(req: IncomingMessage): Promise<[number, unknown]> {
    const body = (await readBody(req)) as { name?: string; document?: Record<string, unknown> };
    const doc = body.document;
    if (!doc || typeof doc !== "object" || doc.target !== "roblox") return [400, { ok: false, error: "document fehlt oder ist kein Roblox UI Document" }];
    const base = String(body.name || "studio-ui").normalize("NFKD").replace(/[^\x00-\x7f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "studio-ui";
    const dir = path.join(repo, "documents");
    let file = path.join(dir, base + ".json");
    for (let i = 2; fs.existsSync(file); i++) file = path.join(dir, `${base}-${i}.json`);
    const withSchema = { $schema: "../schema/roblox-ui-document.schema.json", ...doc };
    const r = await runRui(["write", path.relative(repo, file), "-"], JSON.stringify(withSchema));
    return [200, { ...r, id: file }];
  }

  // KI -> Studio: Befehle von rui_studio (ai/rui_core.py) liegen als Dateien in <repo>/.rui-studio/,
  // das Plugin holt sie hier ab und liefert die Ergebnisse zurueck.
  const bridge = path.join(repo, ".rui-studio");
  const bdir = (sub: string) => { const d = path.join(bridge, sub); fs.mkdirSync(d, { recursive: true }); return d; };
  const writeJSON = (file: string, data: unknown) => { const tmp = file + ".tmp"; fs.writeFileSync(tmp, JSON.stringify(data, null, 1)); fs.renameSync(tmp, file); };

  function knownDoc(file: string): string | null {
    const abs = path.resolve(file);
    const same = (a: string, b: string) => (process.platform === "win32" ? a.toLowerCase() === b.toLowerCase() : a === b);
    for (const id of docs.keys()) if (same(id, abs)) return id;
    if (fs.existsSync(abs)) { consider(abs, rootOf(abs)); if (docs.has(abs)) return abs; }
    return null;
  }

  async function studioPoll(req: IncomingMessage): Promise<[number, unknown]> {
    const body = (await readBody(req)) as { status?: Record<string, unknown> };
    fs.mkdirSync(bridge, { recursive: true });
    writeJSON(path.join(bridge, "status.json"), { ...(body.status || {}), seenAtMs: Date.now() });
    const cmdDir = bdir("commands");
    const takenDir = bdir("taken");
    const commands: Record<string, unknown>[] = [];
    for (const f of fs.readdirSync(cmdDir).filter((n) => n.endsWith(".json")).sort()) {
      const src = path.join(cmdDir, f);
      let cmd: Record<string, unknown>;
      try { cmd = JSON.parse(fs.readFileSync(src, "utf8")); } catch { continue; } // halb geschrieben
      if (cmd.session && body.status?.session !== cmd.session) continue;
      fs.renameSync(src, path.join(takenDir, f));
      if (typeof cmd.doc === "string") {
        const id = knownDoc(cmd.doc);
        if (!id) { writeJSON(path.join(bdir("results"), f), { ok: false, error: "Dokument der Web-App unbekannt: " + cmd.doc }); continue; }
        cmd.doc = id;
      }
      commands.push(cmd);
    }
    return [200, { commands }];
  }

  async function studioPixels(req: IncomingMessage): Promise<[number, unknown]> {
    const { hash, offset } = await readBody(req,1024) as {hash:string;offset:number};
    const block = 384 * 1024;
    if (typeof hash !== "string" || !/^[0-9a-f]{64}$/.test(hash) || !Number.isInteger(offset) ||
        offset < 0 || offset >= 4194304 || offset % block) return [400, {error:"Ungültiger Bildabschnitt"}];
    const file = path.join(bridge,"pixels",hash+".rgba");
    if(!fs.existsSync(file) || fs.realpathSync(file)!==file || fs.statSync(file).size>4194304)
      return [404,{error:"Bild fehlt"}];
    const pixels = fs.readFileSync(file);
    if(offset>=pixels.length || createHash("sha256").update(pixels).digest("hex")!==hash)
      return [409,{error:"Geänderte Bilddaten"}];
    return [200,{data:pixels.subarray(offset,offset+block).toString("base64")}];
  }

  async function studioResult(req: IncomingMessage): Promise<[number, unknown]> {
    const body = (await readBody(req)) as { id?: string; result?: unknown };
    if (!body.id || !/^[A-Za-z0-9_-]+$/.test(body.id)) return [400, { ok: false, error: "id fehlt" }];
    writeJSON(path.join(bdir("results"), body.id + ".json"), body.result ?? { ok: false, error: "kein Ergebnis" });
    fs.rmSync(path.join(bdir("taken"), body.id + ".json"), { force: true });
    return [200, { ok: true }];
  }

  function runExportReactLuau(file: string): Promise<{ ok: boolean; module?: string; files?: Record<string, string>; log: string }> {
    return new Promise((resolve) => {
      const out = fs.mkdtempSync(path.join(os.tmpdir(), "rui-export-"));
      const py = python();
      const script = path.join(repo, "export", "react-luau", "export_react_luau.py");
      const p = spawn(py, [script, file, "--out", out], { cwd: repo });
      let log = "";
      p.stdout.on("data", (d) => (log += d));
      p.stderr.on("data", (d) => (log += d));
      p.on("error", (e) => resolve({ ok: false, log: "Python nicht gefunden: " + e.message }));
      p.on("close", (code) => {
        const files: Record<string, string> = {};
        let module: string | undefined;
        try {
          for (const m of fs.readdirSync(out)) {
            module = m;
            for (const f of fs.readdirSync(path.join(out, m)).sort()) files[f] = fs.readFileSync(path.join(out, m, f), "utf8");
          }
        } catch { /* nichts erzeugt */ }
        fs.rmSync(out, { recursive: true, force: true });
        const ok = code === 0 && !!module;
        resolve({ ok, module, files, log: log.trim() || (ok ? "" : `Export beendet mit Code ${code} (${py})`) });
      });
    });
  }

  function instancesScript(file: string): string {
    let importer = fs.readFileSync(path.join(repo, "e2e", "studio", "importer.luau"), "utf8").replace(/^--!strict\s*/, "");
    const doc = JSON.parse(withDesign(file, fs.readFileSync(file, "utf8")));
    if (doc.extensions?.["swissui.canvas"]?.fx) {
      const fx = fs.readFileSync(path.join(repo,"export","react-luau","runtime","StudioFx.luau"),"utf8");
      importer = importer.replace('"" -- @SWISSUI_FX@', () => "[====[" + fx + "]====]");
    }
    const json = JSON.stringify(doc);
    let eq = "=";
    while (json.includes("]" + eq + "]")) eq += "=";
    const name = (doc.meta && doc.meta.name) || path.basename(file, ".json");
    return [
      `-- ${name}: native Instances aus dem Roblox UI Document`,
      "-- Erzeugt von SwissUI-Studio. In Roblox Studio im Bearbeitungsmodus einmal ueber die Befehlszeile ausfuehren.",
      "-- Legt die ScreenGui(s) in StarterGui und die StyleSheets in ReplicatedStorage an. Effekte starten im Play-Modus.",
      "local HttpService = game:GetService(\"HttpService\")",
      "local Importer = (function()",
      importer,
      "end)()",
      `local doc = HttpService:JSONDecode([${eq}[${json}]${eq}])`,
      "local log = Importer.import(doc, game:GetService(\"StarterGui\"), game:GetService(\"ReplicatedStorage\"))",
      "for _, line in log do print(\"[RUI]\", line) end",
      `print("[RUI] ${name} importiert")`,
      "",
    ].join("\n");
  }

  return {
    name: "rui-documents",
    configureServer(server: ViteDevServer) {
      for (const r of watchRoots) scan(r, r);
      server.config.logger.info(`  RUI: ${docs.size} Dokumente in ${watchRoots.length} Ordnern beobachtet`);
      watchRoots.forEach((r) => server.config.logger.info("    " + r));

      const notify = (payload: Record<string, unknown>) => server.ws.send({ type: "custom", event: "rui:docs", data: payload });
      const pending = new Map<string, NodeJS.Timeout>();
      for (const r of watchRoots) {
        try {
          const w = fs.watch(r, { recursive: true }, (_ev, rel) => {
            if (!rel || !String(rel).endsWith(".json")) return;
            const file = path.join(r, String(rel));
            if (isHeartbeat(file)) {
              clearTimeout(pending.get(file));
              pending.set(file, setTimeout(() => { pending.delete(file); readHeartbeat(file); server.ws.send({ type: "custom", event: "rui:live", data: live.get(file) ?? { key: file, removed: true } }); }, 60));
              return;
            }
            if (ignored(String(rel)) && !pinned.has(file)) return;
            clearTimeout(pending.get(file));
            pending.set(file, setTimeout(() => {
              pending.delete(file);
              const known = docs.has(file);
              const changed = consider(file, r);
              if (changed || (known && !docs.has(file))) notify({ changed: file, removed: !docs.has(file) });
            }, 120));
          });
          server.httpServer?.once("close", () => w.close());
        } catch (e) {
          server.config.logger.warn(`RUI: ${r} nicht beobachtbar: ${(e as Error).message}`);
        }
      }
      // Renderer und Kalibrierung: bei Aenderung neu laden
      const rendererFiles = [path.join(repo, "renderer", "renderer.js"), path.join(repo, "e2e", "calibration", "render-cal.js"), path.join(repo, "e2e", "calibration", "font-metrics.json"), path.join(repo, "renderer", "studio-fx.js")];
      for (const f of rendererFiles) {
        try { fs.watchFile(f, { interval: 400 }, () => server.ws.send({ type: "custom", event: "rui:renderer", data: { file: f } })); } catch { /* fehlt */ }
      }

      server.middlewares.use((req, res, next) => {
        const url = (req.url || "").split("?")[0];
        try {
          if (url === "/rui/renderer.js") return sendText(res, "text/javascript", fs.readFileSync(rendererFiles[3], "utf8") + "\n" + fs.readFileSync(rendererFiles[0], "utf8"));
          if (url === "/rui/render-cal.js") return sendText(res, "text/javascript", fs.readFileSync(rendererFiles[1], "utf8"));
          if (url === "/rui/font-metrics.js") return sendText(res, "text/javascript", "window.RUI_FONT_METRICS = " + fs.readFileSync(rendererFiles[2], "utf8") + ";\n");
          if (url === "/rui/asset") {
            const f = assetFromQuery(req);
            if (!f) return sendJSON(res, 404, { error: "Bild nicht gefunden" });
            res.setHeader("Content-Type", IMAGE_TYPES[path.extname(f).toLowerCase()]);
            res.setHeader("Cache-Control", "no-cache");
            return res.end(fs.readFileSync(f));
          }
          if (url === "/api/docs") return sendJSON(res, 200, [...docs.values()].filter(d=>!d.id.startsWith(path.join(bridge,"pages")+path.sep)).sort((a, b) => Number(b.own) - Number(a.own) || a.root.localeCompare(b.root) || a.label.localeCompare(b.label)));
          if (url === "/api/canvas") {
            canvasRequest(req, repo, python(), docs, readBody).then(([code, result]) => {
              if (result.ok && typeof result.id === "string" && consider(result.id, rootOf(result.id)))
                notify({ changed: result.id, removed: false });
              sendJSON(res, code, result);
            }).catch((e: Error) => sendJSON(res, e.message === "Anfrage zu gross" ? 413 : 400, { ok: false, error: e.message }));
            return;
          }
          if (url === "/api/swissui-ready") return sendText(res,"text/plain","swissui-canvas-v1");
          if (url === "/api/live") return sendJSON(res, 200, [...live.values()].sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)));
          if (url === "/api/doc") {
            const f = docFromQuery(req);
            if (!f) return sendJSON(res, 404, { error: "Dokument unbekannt" });
            const text = fs.readFileSync(f, "utf8");
            const versioned = query(req).get("versioned") === "1";
            const reply = (document:unknown) => {
              if (!versioned) return sendJSON(res,200,document);
              if (fs.readFileSync(f,"utf8")!==text) return sendJSON(res,409,{error:"Dokument inzwischen geändert."});
              return sendJSON(res,200,{document,revision:createHash("sha256").update(text).digest("hex")});
            };
            if (!/"imports"\s*:/.test(text) && !/"component"\s*:/.test(text))
              return versioned ? reply(JSON.parse(text)) : sendText(res, "application/json", text);
            // Komponenten (Design-Datei) setzt das Python-Werkzeug ein; geht das nicht, nur StyleSheets einbinden
            runRui(["resolved", f], "").then((r) => {
              if (r && r.document) return reply(r.document);
              if (versioned) return sendJSON(res,409,{error:"Komponenten konnten nicht aufgelöst werden."});
              sendText(res, "application/json", withDesign(f, text));
            }).catch(() => versioned ? sendJSON(res,409,{error:"Dokument inzwischen geändert."}) : sendText(res, "application/json", withDesign(f, text)));
            return;
          }
          if (url === "/api/export/react-luau") {
            const f = docFromQuery(req);
            if (!f) return sendJSON(res, 404, { error: "Dokument unbekannt" });
            runExportReactLuau(f).then((r) => sendJSON(res, 200, r));
            return;
          }
          if (url === "/api/studio/info") return sendJSON(res, 200, { app: "ai-roblox-ui-studio", repo: path.basename(repo), docs: docs.size });
          if ((url === "/api/reference" || url === "/api/reference/scene" || url === "/api/reference/artwork" || url === "/api/reference/symbols") && req.method === "POST") {
            if (!/^(127\.0\.0\.1|localhost)(:\d+)?$/.test(req.headers.host || "") ||
                req.headers.origin !== "http://" + req.headers.host || req.headers["x-rui-client"] !== "reference")
              return sendJSON(res, 403, { error: "Nur aus dem lokalen Bildstudio möglich." });
            if (url === "/api/reference/symbols") {
              readBody(req, 8 * 1024 * 1024).then(body => {
                if (!Array.isArray(body) || !body.length || body.length > 256)
                  return sendJSON(res, 400, {error:"Ungültige Symbolauswahl."});
                if (classifying) return sendJSON(res, 409, {error:"Symbolerkennung bereits aktiv."});
                if (res.destroyed) return;
                classifying = true;
                const child = spawn(python(), [path.join(appDir, "server", "semantics.py")],
                  {cwd:repo, windowsHide:true, timeout:60000});
                const chunks:Buffer[] = [];
                child.stdout.on("data", (b:Buffer) => chunks.push(b));
                child.stderr.resume();
                child.stdin.on("error", () => {});
                child.on("error", () => {});
                res.on("close", () => { if (!res.writableEnded) child.kill(); });
                child.on("close", code => {
                  classifying = false;
                  if (res.writableEnded || res.destroyed) return;
                  if (code === 0) {
                    try { return sendJSON(res, 200, JSON.parse(Buffer.concat(chunks).toString("utf8"))); }
                    catch { /* Ohne Modell bleiben Form- und Textvergleich verfügbar. */ }
                  }
                  sendJSON(res, 503, {error:"Lokale Symbolerkennung nicht verfügbar."});
                });
                child.stdin.end(JSON.stringify(body));
              }).catch((e:Error) => sendJSON(res, 400, {error:e.message}));
              return;
            }
            if (url === "/api/reference/artwork") {
              readBody(req, 16 * 1024 * 1024).then(body=>{
                const request=body as {mode:string};
                const generation=request?.mode==="generate";
                if (generation && generating) return sendJSON(res,409,{error:"Ein Codex-Bild ist bereits in Arbeit."});
                const child=spawn(python(),[path.join(appDir,"server","artwork.py")],
                  {cwd:repo,windowsHide:true,timeout:generation?285000:24000});
                if (generation) generating=true;
                const chunks:Buffer[]=[];
                child.stdin.on("error",()=>{});
                child.stderr.resume();
                child.on("error",()=>{});
                child.stdout.on("data",(b:Buffer)=>chunks.push(b));
                child.on("close",()=>{
                  if(generation) generating=false;
                  if(res.destroyed || res.writableEnded) return;
                  try { sendJSON(res,200,JSON.parse(Buffer.concat(chunks).toString("utf8"))); }
                  catch {sendJSON(res,503,{error:"Bildprüfung fehlgeschlagen. Python, Pillow und OpenCV prüfen."});}
                });
                child.stdin.end(JSON.stringify(body));
              }).catch((e:Error)=>sendJSON(res,400,{error:e.message}));
              return;
            }
            if (url === "/api/reference/scene") {
              readBody(req, 48 * 1024 * 1024).then(body => {
                const { image, fresh } = body as { image: string; fresh: boolean };
                if (typeof image !== "string" || !image.startsWith("iVBORw0KGgo")) throw new Error("PNG fehlt.");
                const args = [path.join(appDir, "server", "scene.py"), ...(fresh ? ["--fresh"] : [])];
                const child = spawn(python(), args, { cwd: repo, windowsHide: true, timeout: 55000 });
                const chunks: Buffer[] = [];
                child.stdout.on("data", (b: Buffer) => chunks.push(b));
                child.stderr.resume();
                child.stdin.on("error", () => {});
                child.on("error", () => sendJSON(res, 503, { error: "Lokaler Python-Interpreter fehlt." }));
                res.on("close", () => { if (!res.writableEnded) child.kill(); });
                child.on("close", () => {
                  if (res.writableEnded || res.destroyed) return;
                  try { sendJSON(res, 200, JSON.parse(Buffer.concat(chunks).toString("utf8"))); }
                  catch { sendJSON(res, 503, { error: "Lokale Analyse fehlgeschlagen. Python und Pillow prüfen." }); }
                });
                child.stdin.end(Buffer.from(image, "base64"));
              }).catch((e: Error) => sendJSON(res, 400, { error: e.message }));
              return;
            }
            readBody(req, 32 * 1024 * 1024).then(body => saveReference(repo, body)).then(id => {
              consider(id, rootOf(id));
              sendJSON(res, 201, { id });
            }).catch((e: Error) => sendJSON(res, 400, { error: e.message }));
            return;
          }
          const studioPost: Record<string, (r: IncomingMessage) => Promise<[number, unknown]>> = {
            "/api/studio/pixels": studioPixels,
            "/api/studio/patch": studioPatch, "/api/studio/new": studioNew, "/api/studio/poll": studioPoll, "/api/studio/result": studioResult,
          };
          if (studioPost[url] && req.method === "POST") {
            // Nur das Studio-Plugin (eigener Header, kein Browser-Origin): Webseiten duerfen hier nichts schreiben
            const origin = req.headers.origin;
            if (req.headers["x-rui-client"] !== "studio-plugin" || (origin && !/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(origin))) {
              return sendJSON(res, 403, { ok: false, error: "Nur fuer das Studio-Plugin" });
            }
            studioPost[url](req)
              .then(([code, body]) => sendJSON(res, code, body))
              .catch((e: Error) => sendJSON(res, 400, { ok: false, error: e.message }));
            return;
          }
          if (url === "/api/export/instances") {
            const f = docFromQuery(req);
            if (!f) return sendJSON(res, 404, { error: "Dokument unbekannt" });
            return sendJSON(res, 200, { ok: true, script: instancesScript(f) });
          }
        } catch (e) {
          return sendJSON(res, 500, { error: (e as Error).message });
        }
        next();
      });
    },
  };
}
