#!/usr/bin/env node
// Live-Heartbeat fuer die Web-App: meldet, welches Dokument eine KI gerade bearbeitet.
//
//   node tools/rui-live.mjs --thread "Shop verbessern" --doc schema/examples/shop-ui.json [--focus buy-button] [--note "Kaufen-Button groesser"]
//   node tools/rui-live.mjs --thread "Shop verbessern" --done
//
// Schreibt <Repo>/.rui-live/<thread>.json (Repo = naechster Ordner mit .git ab dem aktuellen Ordner).
// Die Web-App zeigt den Thread als "KI arbeitet an ...", solange der Heartbeat juenger als 2 Minuten ist,
// und "Live folgen" springt zum Dokument und markiert das Element aus --focus.
import fs from "node:fs";
import path from "node:path";

const args = {};
const argv = process.argv.slice(2);
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (!a.startsWith("--")) continue;
  const k = a.slice(2);
  if (k === "done") args.done = true;
  else args[k] = argv[++i];
}
if (!args.thread || (!args.doc && !args.done)) {
  console.error('Aufruf: node tools/rui-live.mjs --thread "<Name>" --doc <dokument.json> [--focus <id>] [--note "<Text>"] | --done');
  process.exit(2);
}

let repo = process.cwd();
while (!fs.existsSync(path.join(repo, ".git")) && path.dirname(repo) !== repo) repo = path.dirname(repo);
if (!fs.existsSync(path.join(repo, ".git"))) repo = process.cwd();

const slug = args.thread.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "thread";
const dir = path.join(repo, ".rui-live");
const file = path.join(dir, slug + ".json");
fs.mkdirSync(dir, { recursive: true });

let prev = {};
try { prev = JSON.parse(fs.readFileSync(file, "utf8")); } catch { /* neu */ }
const hb = {
  thread: args.thread,
  doc: args.doc ? path.resolve(args.doc) : prev.doc,
  focus: args.focus ?? (args.doc && args.doc !== prev.docArg ? null : prev.focus ?? null),
  note: args.note ?? null,
  status: args.done ? "done" : "working",
  updatedAt: new Date().toISOString(),
  docArg: args.doc ?? prev.docArg,
};
// erst temporaer schreiben, dann umbenennen: die App liest nie eine halbe Datei
fs.writeFileSync(file + ".tmp", JSON.stringify(hb, null, 2));
fs.renameSync(file + ".tmp", file);
console.log(`${hb.status === "done" ? "fertig" : "live"}: ${hb.thread} -> ${hb.doc}${hb.focus ? " #" + hb.focus : ""}`);
