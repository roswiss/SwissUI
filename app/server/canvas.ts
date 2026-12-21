import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs/promises";
import type { IncomingMessage } from "node:http";
import path from "node:path";
import {drawings} from "./canvasStream.ts";
import {watchCanvas} from "./canvasFollow.ts";
import {aimOf,previewOf,type Aim,type Preview} from "../src/canvas/livePreview.ts";

type Reply = [number, Record<string, unknown>];
const fail = (code: number, error: string): Reply => [code, { ok: false, error }];
const actions = new Set(["open", "new", "copy", "save", "restore", "asset", "png", "fig", "project","presence","history","watch","deploy","critic","model","animation"]);
type Peer={name:string;color?:string;key:string;pageId:string;selected:string;point?:number[];at:number;aim?:Aim;preview?:Preview;changed:number};
const rooms=new Map<string,Map<string,Peer>>();
function presence(id:string,b:Record<string,unknown>):Reply{
  const now=Date.now();
  for(const [k,room] of rooms){
    for(const [key,peer] of room)if(now-peer.at>6200)room.delete(key);
    if(!room.size)rooms.delete(k);
  }
  const room=rooms.get(id)??new Map<string,Peer>();
  if(typeof b.key!=="string"||!/^[a-z0-9-]{8,64}$/.test(b.key)||room.size>150)return fail(400,"Ungültige Sitzung");
  rooms.set(id,room);
  if(b.leave)room.delete(b.key);
  else {
    const previous=room.get(b.key),preview=previewOf(b.preview),aim=aimOf(b.aim);
    const changed=previous&&JSON.stringify(previous.preview)===JSON.stringify(preview)&&
      previous.aim?.id===aim?.id&&previous.selected===(b.selected||"")?previous.changed:now;
    room.set(b.key,{key:b.key,name:String(b.name||"Studio").slice(0,45),pageId:String(b.pageId||"main").slice(0,80),
    changed,preview,aim,
    selected:String(b.selected||"").slice(0,140),at:now,
    color:typeof b.color==="string"&&/^#[a-f0-9]{6}$/i.test(b.color)?b.color:undefined,
    point:Array.isArray(b.point)&&b.point.length===2&&b.point.every(Number.isFinite)?b.point:undefined});
  }
  return [200,{ok:true,peers:[...room.values()].filter(p=>p.key!==b.key)}];
}

function runBridge(repo: string, python: string, body: object, render: boolean): Promise<Reply> {
  return new Promise((resolve) => {
    const script = path.join(repo, "app", "server", "canvas.py");
    const child = spawn(python, ["-B", "-X", "utf8", script], {
      cwd: repo, windowsHide: true, timeout: ("operation" in body && body.operation==="upload") ? 900000 : render ? 190000 : 30000,
      env: { ...process.env, PYTHONIOENCODING: "utf-8" },
    });
    child.stdin.on("error", () => {}); // Auch bei EPIPE folgt close.
    child.stderr.resume();
    const chunks: Buffer[] = [];
    child.stdout.on("data", (b: Buffer) => chunks.push(b));
    child.on("error", () => resolve(fail(503, "Lokaler Python-Interpreter fehlt.")));
    child.on("close", (code) => {
      try {
        const { status, ...result } = JSON.parse(Buffer.concat(chunks).toString("utf8"));
        resolve([status ?? 200, result]);
      } catch {
        resolve(fail(503, code === null ? "Zeitlimit für die lokale Verarbeitung." : "Lokale Canvas-Bridge fehlgeschlagen."));
      }
    });
    child.stdin.end(JSON.stringify(body));
  });
}

export async function canvasRequest(req: IncomingMessage, repo: string, python: string,
                                    docs: ReadonlyMap<string, unknown>,
                                    readBody: (req: IncomingMessage, limit: number) => Promise<unknown>): Promise<Reply> {
  if (req.method !== "POST") return fail(405, "POST erwartet.");
  const { host, origin } = req.headers;
  const scheme = "encrypted" in req.socket && req.socket.encrypted ? "https" : "http";
  if (!["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(req.socket.remoteAddress ?? "") ||
      !host || !/^(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/.test(host) ||
      origin !== scheme + "://" + host || req.headers["x-swissui"] !== "canvas")
    return fail(403, "Nur aus dem lokalen SwissUI-Editor möglich.");
  if (req.headers["content-type"]?.split(";")[0].trim().toLowerCase() !== "application/json")
    return fail(415, "application/json erwartet.");
  const limit = 12 * 1024 * 1024; // 8 MiB Bilddaten plus Base64
  if (Number(req.headers["content-length"]) > limit) return fail(413, "Anfrage zu gross.");
  const body = await readBody(req, limit) as Record<string, unknown>;
  if (!body || typeof body.action !== "string" || !actions.has(body.action)) return fail(400, "Unbekannte Aktion.");
  const { action, id, knownRevision } = body;
  if(action==="watch"){
    const result=await watchCanvas(repo,docs,body,req.socket.localPort??5178);
    return [200,{ok:true,...result}];
  }
  if (action !== "new" && action !== "asset" && action !== "fig") {
    if (typeof id !== "string" || !docs.has(id)) return fail(404, "Dokument unbekannt.");
    if (action === "presence") {
      const reply=presence(id,body);
      if(reply[0]===200&&body.follow&&!body.leave&&id.startsWith(path.join(repo,"documents")+path.sep)){
        Object.assign(reply[1],await drawings(repo,id,body).catch(()=>undefined));
      }
      return reply;
    }
    const editable = id.startsWith(path.join(repo, "documents") + path.sep);
    if ((!editable && !id.startsWith(path.join(repo, "schema", "examples") + path.sep)) ||
        (!editable && (action === "save" || action === "restore")))
      return fail(403, "Nur eigene Dokumente im Editor bearbeiten.");
    if (action === "open" && typeof knownRevision === "string") {
      // Unveränderte Dokumente auch ohne Python-Start erkennen.
      if (await fs.realpath(id) !== id) return fail(403, "Dateiverknüpfung nicht erlaubt.");
      if ((await fs.stat(id)).size > 8 * 1024 * 1024) return fail(413, "Dokument zu gross.");
      const hash = createHash("sha256").update(await fs.readFile(id)).digest("hex");
      if (knownRevision === hash) return [200, { ok: true, unchanged: true }];
    }
  }
  return runBridge(repo, python, body, action === "critic" || action === "animation" || action === "png" || action === "deploy");
}
