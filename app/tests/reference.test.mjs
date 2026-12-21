import test from "node:test";
import assert from "node:assert/strict";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { mkdtemp, mkdir, readFile, rm } from "node:fs/promises";
import { saveReference } from "../server/reference.ts";
import { groups, defaults, detect, matches, grid, suggest } from "../src/reference/detect.ts";
import { clean, cut, trim, diff } from "../src/reference/pixels.ts";
import { arrange, inspectLayout, readable, contrast } from "../src/reference/layout.ts";
import { makeZip } from "../src/lib/zip.ts";

function screen(width = 240, height = 120, alpha = 255) {
  const data = new Uint8ClampedArray(width * height * 4);
  const rect = ({ x, y, w, h }, value) => {
    for (let j = y; j < y + h; j++) for (let i = x; i < x + w; i++)
      data.set(value, 4 * (j * width + i));
  };
  const full = { x: 0, y: 0, w: width, h: height };
  rect(full, [0, 0, 0, alpha]);
  return { width, height, data, rect, full };
}
const white = [255,255,255,255];
const boxes = [0, 1, 2].map(i => ({ x: 6 + 75 * i, y: 30, w: 52, h: 38 }));
const items = boxes.map((b, i) => ({ ...b, id: "part-" + i, name: "Test", kind: "label",
  group: 1, radius: 10, color: "#4348ce", ink: "#ffffff" }));
const design = { items, width: 240, height: 120, gap: 10, adaptive: true, background: "#000000" };

for (const mode of ["edges", "panels", "objects"]) test("Pixelgenaue Rechtecke · " + mode, () => {
  const p = screen();
  for (const b of boxes) p.rect(b, white);
  assert.deepEqual(detect(p, { ...defaults, mode }), boxes);
  assert.deepEqual(groups(boxes), [1, 1, 1]);
});

test("Transparente Quelle und ungerade Rastermasse", () => {
  const p = screen(81, 60, 0);
  const b = { x: 0, y: 8, w: 28, h: 24 };
  p.rect(b, [0,0,0,130]);
  assert.deepEqual(detect(p, defaults), [b]);
  assert.equal(suggest(p), "objects");
  assert.equal(grid(81, 59, 4, 3).reduce((n, r) => n + r.w * r.h, 0), 81 * 59);
  assert.throws(() => grid(81, 59, 16, 16));
});

test("Strukturierter Hintergrund und abgesetzte Details", () => {
  const p = screen();
  p.rect({ x: 0, y: 0, w: 240, h: 120 }, white);
  p.rect({ x: 2, y: 2, w: 236, h: 116 }, [32,65,78,255]);
  assert.equal(suggest(p), "edges");
  const q = screen();
  q.rect(boxes[0], white);
  q.rect({ x: 60, y: 35, w: 4, h: 4 }, white);
  assert.deepEqual(detect(q, defaults), [{ ...boxes[0], w: 58 }]);
});

test("Ein breiter Titel bleibt beim Umbruch über dem Raster", () => {
  const title = { ...items[0], id: "title", kind: "text", w: 220, x: 5, y: 28 };
  const layout = arrange({ ...design, items: [...items, title] }, 320, 400);
  assert.equal(layout.items[0].id, "title");
  assert.ok(layout.items[1].y >= layout.items[0].y + layout.items[0].h + design.gap);
});

test("Exakte Suche mit Ausschluss des Originals", () => {
  const p = screen();
  for (const b of boxes) {
    p.rect(b, white);
    p.rect({ x: b.x + 4, y: b.y + 4, w: 5, h: 14 }, [20,40,10,255]);
  }
  assert.deepEqual(matches(p, boxes[0], 0), boxes.slice(1));
});

test("Innenfarben bleiben erhalten, Pinsel stellt Original-Alpha wieder her", () => {
  const p = screen(7, 7);
  const b = { x: 1, y: 1, w: 5, h: 5 };
  p.rect(b, white);
  p.rect({ x: 3, y: 3, w: 1, h: 1 }, [0,0,0,111]);
  const mask = { ...clean, key: "#000000" };
  const data = cut(p, p.full, mask);
  assert.deepEqual(trim(data, p.full), b);
  assert.equal(data[24 * 4 + 3], 111);
  assert.equal(cut(p, p.full, { ...mask, holes: true })[24 * 4 + 3], 0);
  const stroke = { restore: true, size: 1, points: [[3,3]] };
  assert.equal(cut(p, b, { ...mask, holes: true, strokes: [stroke] })[12 * 4 + 3], 111);
  assert.equal(trim(cut(p, p.full, { ...mask, strokes: [{ ...stroke, size: 20, restore: false }] }), p.full), null);
});

test("Differenz misst sichtbare Pixel und keine unsichtbaren RGB-Daten", () => {
  const p = screen(4, 2, 0);
  const q = screen(4, 2);
  assert.equal(diff(p.data, q.data, "#000000").count, 0);
  q.data[0] = 1;
  assert.equal(diff(p.data, q.data, "#000000").count, 1);
});

test("Mobiles Raster, Mindestflächen, Umbruch und Abstände", () => {
  const tiles = Array.from({ length: 24 }, (_, i) => ({ ...items[0], id: String(i), x: i % 6 * 140,
    y: Math.floor(i / 6) * 140, w: 116, h: 108, kind: "button" }));
  for (const width of [320, 360, 390, 768, 844, 1440]) {
    const layout = arrange({ ...design, items: tiles, width: 960, height: 720 }, width, 440);
    assert.equal(layout.items.length, tiles.length);
    assert.deepEqual(inspectLayout(layout, design.background), []);
    assert.ok(layout.items.every(b => b.x >= 0 && b.x + b.w <= width && b.y >= 0 && b.y + b.h <= layout.height));
  }
  assert.deepEqual(arrange({ ...design, adaptive: false }, 240, 120).items, items);
  assert.equal(inspectLayout(arrange({ ...design, adaptive: false }, 240, 120), "#000000").length, 3);
});

test("Kontrastempfehlungen und Warnungen", () => {
  assert.equal(contrast("#000000", "#ffffff"), 21);
  for (const bg of ["#777777", "#eeeeee", "#123456"]) assert.ok(contrast(bg, readable(bg)) >= 4.5);
  const layout = arrange({ ...design, items: [{ ...items[0], color: "#eeeeee" }] }, 360, 720);
  assert.match(inspectLayout(layout, "#000000")[0].message, /Kontrast/i);
});

test("Binärdateien im ZIP bleiben bytegleich", async () => {
  const data = new Uint8Array([255, 0, 137, 4]);
  const zip = new Uint8Array(await makeZip({ "a.png": data, "b.txt": "ö" }).arrayBuffer());
  assert.deepEqual(zip.slice(35, 39), data);
});

test("Neues lokales Dokument, eindeutige Pfade, Zurückweisung ungültiger Eingaben", async () => {
  const repo = await mkdtemp(join(tmpdir(), "reference-test-"));
  try {
    await mkdir(join(repo, "documents"));
    const body = { design, width: 390, height: 844, images: {} };
    const file = await saveReference(repo, body);
    assert.notEqual(file, await saveReference(repo, body));
    const document = JSON.parse(await readFile(file, "utf8"));
    assert.equal(document.root.children[0].children[0].properties.BackgroundColor3.value, "#4348CE");
    for (const patch of [{ id: "../a" }, { w: 0 }, { kind: "image" }, { name: "x".repeat(200) }]) {
      await assert.rejects(saveReference(repo, { ...body, design: { ...design, items: [{ ...items[0], ...patch }] } }));
    }
  } finally {
    await rm(repo, { recursive: true, force: true });
  }
});
