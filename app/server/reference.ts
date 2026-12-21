import fs from "node:fs/promises";
import path from "node:path";
import { home, menuOf, page, restKey, validateMenus, type Design } from "../src/reference/layout.ts";
import { roblox } from "../src/reference/roblox.ts";

const positive = (n: number) => Number.isInteger(n) && n > 0 && n <= 8192;
const color = (s: string) => typeof s === "string" && /^#[0-9a-f]{6}$/i.test(s);
const pngHeader = Buffer.from("89504e470d0a1a0a0000000d49484452", "hex");

// Nur generierte Namen, keine Pfade, Skripte oder fremden Dokumente übernehmen.
export async function saveReference(repo: string, body: unknown) {
  const { design: d, width, height, images } = body as {
    design: Design; width: number; height: number; images: Record<string, string>;
  };
  if (!d || !positive(width) || !positive(height) || !positive(d.width) || !positive(d.height) ||
      !Number.isInteger(d.gap) || d.gap < 0 || d.gap > 64 || !color(d.background) || typeof d.adaptive !== "boolean" ||
      !Array.isArray(d.items) || (!d.items.length && (!d.rest || d.adaptive)) || d.items.length > 120) throw new Error("Ungültiges Layout.");
  const ids = new Set<string>();
  const files = new Map<string, Buffer>();
  if (d.rest !== undefined && typeof d.rest !== "boolean") throw new Error("Ungültiger Hintergrund.");
  function image(id: string, w: number, h: number) {
    if (typeof images[id] !== "string") throw new Error("Bild fehlt.");
    const buf = Buffer.from(images[id], "base64");
    if (buf.length < 33 || !buf.subarray(0, 16).equals(pngHeader) || buf.readUInt32BE(16) !== w ||
        buf.readUInt32BE(20) !== h) throw new Error("Ungültiges PNG.");
    files.set(id + ".png", buf);
  }
  validateMenus(d);
  const views=new Map((d.menus ?? [home]).map(m=>[m.id,page(d,m.id)]));
  for (const [id,v] of views) if (v.rest && !v.adaptive) image(restKey(id), v.width, v.height);
  for (const b of d.items) {
    const view=views.get(menuOf(b))!;
    if (typeof b.id !== "string" || !/^part-[0-9]{1,10}$/.test(b.id) || ids.has(b.id) ||
        typeof b.name !== "string" || b.name.length > 120 || /[\x00-\x1f]/.test(b.name) ||
        !["image", "button", "text", "label", "panel", "action"].includes(b.kind) || !color(b.color) || !color(b.ink) ||
        (b.parent !== undefined && (typeof b.parent !== "string" || !/^part-[0-9]{1,10}$/.test(b.parent))) ||
        (b.fontSize !== undefined && (!Number.isInteger(b.fontSize) || b.fontSize < 8 || b.fontSize > 96)) ||
        (b.opacity!==undefined && (!Number.isInteger(b.opacity) || b.opacity<0 || b.opacity>100)) ||
        (b.align!==undefined && !["left","center","right"].includes(b.align)) ||
        (b.hollow!==undefined && typeof b.hollow!=="boolean") ||
        (b.stack!==undefined && (!b.stack || !["x","y"].includes(b.stack.axis) ||
          !["start","center","end","stretch"].includes(b.stack.align) ||
          ![b.stack.pad,b.stack.gap].every(v=>Number.isInteger(v) && v>=0 && v<=256))) ||
        (b.gradient!==undefined && (!b.gradient || !color(b.gradient.end) || !["x","y"].includes(b.gradient.axis))) ||
        (b.outline!==undefined && (!b.outline || !color(b.outline.color) || !Number.isInteger(b.outline.width) ||
          b.outline.width<1 || b.outline.width>16)) ||
        !Number.isInteger(b.radius) || b.radius < 0 || b.radius > 100 ||
        !positive(b.w) || !positive(b.h) || !Number.isInteger(b.x) || !Number.isInteger(b.y) ||
        b.x < 0 || b.y < 0 || b.x + b.w > view.width || b.y + b.h > view.height) throw new Error("Ungültiges Element.");
    ids.add(b.id);
    if (b.kind === "image" || b.kind === "button") {
      image(b.id, b.w, b.h);
    }
  }
  const dir = await fs.mkdtemp(path.join(repo, "documents", "referenz-"));
  try {
    const folder = "documents/" + path.basename(dir);
    const doc = roblox(d, width, height, folder);
    doc.meta.name = "ReferenzUI_" + path.basename(dir).slice(-6);
    for (const [name, data] of files) await fs.writeFile(path.join(dir, name), data, { flag: "wx" });
    const file = path.join(dir, "ui.json");
    await fs.writeFile(file, JSON.stringify(doc, null, 2), { flag: "wx" });
    return file;
  } catch (error) {
    await fs.rm(dir, { recursive: true, force: true });
    throw error;
  }
}
