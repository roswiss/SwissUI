import { rowsOf, type Box } from "./layout.ts";
import { rectangles } from "./edges.ts";
import { channels, distance, palette, type Pixels } from "./pixels.ts";

export type Settings = { mode: "objects" | "panels" | "grid" | "edges"; threshold: number; min: number; cols: number; rows: number };
export const defaults: Settings = { mode: "objects", threshold: 16, min: 16, cols: 4, rows: 3 };
export const limit = 120;

// Für transparente Sprites und flächige Hintergründe eignen sich Inseln,
// bei gemusterten Szenen liefern durchgehende Kanten stabilere Grenzen.
export function suggest(p: Pixels, bg = backdrop(p)): Settings["mode"] {
  if (!bg) return "objects";
  const c = channels(bg), step = Math.max(1, Math.floor(p.width * p.height / 8192));
  let plain = 0, total = 0;
  for (let i = 0; i < p.data.length; i += step * 4) {
    if (distance(p.data, i, c) <= defaults.threshold) plain++;
    total++;
  }
  return plain / total > 0.35 ? "objects" : "edges";
}

export function grid(width: number, height: number, cols: number, rows: number) {
  if (cols > width || rows > height || cols * rows > limit || cols < 1 || rows < 1)
    throw new Error("Raster zu gross. Maximal 120 Felder, mindestens 1 Pixel je Seite.");
  return Array.from({ length: cols * rows }, (_, i) => {
    const c = i % cols, r = Math.floor(i / cols);
    const x = Math.round(c * width / cols), y = Math.round(r * height / rows);
    return { x, y, w: Math.round((c + 1) * width / cols) - x, h: Math.round((r + 1) * height / rows) - y };
  });
}

function overlap(a: Box, b: Box) {
  return Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) *
    Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
}

// Nimmt den häufigsten Randfarbton, bei transparenten Sprites den Alpha-Kanal.
export function backdrop(p: Pixels) {
  const { width: w, height: h, data } = p;
  let transparent = 0;
  for (let i = 0; i < w; i++) {
    if (data[4 * i + 3] < 16) transparent++;
    if (data[4 * ((h - 1) * w + i) + 3] < 16) transparent++;
  }
  for (let i = 0; i < h; i++) {
    if (data[4 * i * w + 3] < 16) transparent++;
    if (data[4 * ((i + 1) * w - 1) + 3] < 16) transparent++;
  }
  return transparent > (w + h) * 0.6 ? null : palette(p, { x: 0, y: 0, w, h }, true)[0] ?? null;
}

export function detect(p: Pixels, options: Settings, bg = backdrop(p)): Box[] {
  const { mode, min, threshold } = options;
  const { width, height, data } = p;
  if (mode === "grid") return grid(width, height, options.cols, options.rows);
  if (mode === "edges") return rowsOf(rectangles(p, threshold, min)).flat();
  const n = width * height, seen = new Uint8Array(n), queue = new Int32Array(n);
  const color = bg && channels(bg);
  const panels = mode === "panels";
  const found: Box[] = [];
  const fragments: Box[] = [];
  for (let i = 0; i < n; i++) {
    if (data[i * 4 + 3] <= (panels ? 30 : threshold) ||
        (!panels && color && distance(data, i * 4, color) <= threshold)) seen[i] = 1;
  }
  // Zusammenhängende Vordergrundinseln bzw. lokal homogene UI-Flächen.
  let tail = 0;
  const visit = (i: number, k: number) => {
    if (seen[i]) return;
    if (panels) {
      const a = k * 4, b = i * 4;
      if (Math.abs(data[a] - data[b]) > threshold || Math.abs(data[a + 1] - data[b + 1]) > threshold ||
          Math.abs(data[a + 2] - data[b + 2]) > threshold || Math.abs(data[a + 3] - data[b + 3]) > threshold) return;
    }
    queue[tail++] = i;
    seen[i] = 1;
  };
  for (let seed = 0; seed < n; seed++) {
    if (seen[seed]) continue;
    let left = width, top = height, right = -1, bottom = -1;
    tail = 0;
    visit(seed, seed);
    for (let j = 0; j < tail; j++) {
      const i = queue[j], x = i % width, y = Math.floor(i / width);
      left = Math.min(left, x); top = Math.min(top, y);
      right = Math.max(right, x); bottom = Math.max(bottom, y);
      if (x) visit(i - 1, i);
      if (x + 1 < width) visit(i + 1, i);
      if (y) visit(i - width, i);
      if (y + 1 < height) visit(i + width, i);
    }
    const w = right - left + 1, h = bottom - top + 1, area = w * h;
    if (area > n * 0.94 || tail < area * (panels ? 0.38 : 0.025)) continue;
    if (w < min || h < min) {
      if (!panels && tail >= 6 && fragments.length < 6000) fragments.push({ x: left, y: top, w, h });
      continue;
    }
    found.push({ x: left, y: top, w, h });
  }
  // Innenkanten desselben Rahmens zusammenfassen. Grosse Container mit
  // mehreren Kindern durch diese ersetzen, damit der Umbruch sinnvoll bleibt.
  const selected: Box[] = [];
  for (const b of found.sort((a, b) => b.w * b.h - a.w * a.h)) {
    if (!panels && selected.some(s => b.w * b.h < s.w * s.h * 0.15 && overlap(b, s) > 0)) {
      fragments.push(b);
      continue;
    }
    if (selected.some(s => overlap(b, s) >= b.w * b.h * 0.88 && (!panels || b.w * b.h > s.w * s.h * 0.7))) continue;
    selected.push(b);
    if (selected.length >= limit * 2) break;
  }
  // Abgesetzte Details eines Icons (Funken, Federn) nicht verlieren.
  // Keine Kettenbildung über benachbarte Schriftzeichen hinweg.
  if (!panels) for (const s of selected) {
    const pad = Math.min(10, Math.round(Math.min(s.w, s.h) * 0.09));
    const area = { x: s.x - pad, y: s.y - pad, w: s.w + pad * 2, h: s.h + pad * 2 };
    let l = s.x, t = s.y, r = s.x + s.w, b = s.y + s.h;
    for (const f of fragments) {
      if (f.w * f.h > s.w * s.h * 0.15 || !overlap(area, f)) continue;
      l = Math.min(l, f.x); t = Math.min(t, f.y);
      r = Math.max(r, f.x + f.w); b = Math.max(b, f.y + f.h);
    }
    Object.assign(s, { x: l, y: t, w: r - l, h: b - t });
  }
  const result = panels ? selected.filter(b => selected.filter(s => s !== b &&
    s.w * s.h < b.w * b.h && overlap(b, s) > s.w * s.h * 0.92).length < 2) : selected;
  return rowsOf(result.slice(0, limit)).flat();
}

// Strukturgruppen sind Layout-Vorschläge. Pixelgleichheit wird separat geprüft.
export function groups(boxes: Box[]) {
  const bins: Box[][] = [];
  const ids = boxes.map(b => {
    const bin = bins.find(([a]) => Math.abs(a.w - b.w) <= Math.max(2, a.w * 0.1) &&
      Math.abs(a.h - b.h) <= Math.max(2, a.h * 0.1) &&
      (Math.abs(a.x - b.x) < a.w * 0.2 || Math.abs(a.y - b.y) < a.h * 0.2 ||
        Math.abs(a.w - b.w) + Math.abs(a.h - b.h) <= 2));
    if (bin) { bin.push(b); return bin; }
    const newBin = [b];
    bins.push(newBin);
    return newBin;
  });
  const repeated = bins.filter(bin => bin.length > 1);
  return ids.map(bin => repeated.indexOf(bin) + 1);
}

// Eine Auswahl an allen Pixelpositionen suchen. Erst markante Stichproben,
// dann mittlere absolute Abweichung auf einem dichteren Raster prüfen.
export function matches(p: Pixels, box: Box, threshold: number): Box[] {
  const { width, height, data: d } = p, { w, h } = box;
  const start = (box.y * width + box.x) * 4;
  const offsets: number[] = [];
  for (let y = 0; y < h; y += Math.ceil(h / 24))
    for (let x = 0; x < w; x += Math.ceil(w / 24)) offsets.push((y * width + x) * 4);
  const delta = (a: number, b: number) => Math.max(Math.abs(d[a] - d[b]), Math.abs(d[a + 1] - d[b + 1]),
    Math.abs(d[a + 2] - d[b + 2]), Math.abs(d[a + 3] - d[b + 3]));
  const distinct = offsets.reduce((a, b) => delta(start, start + a) > delta(start, start + b) ? a : b);
  if (delta(start, start + distinct) < 10) throw new Error("Mehr Kontur auswählen. Diese Fläche ist zu einfarbig.");
  const probes = [distinct, 0, ...Array.from({ length: 10 }, (_, i) => offsets[Math.floor(offsets.length * (i + 0.5) / 10)])];
  const candidates: (Box & { score: number })[] = [];
  for (let y = 0; y <= height - h; y++) {
    scan: for (let x = 0; x <= width - w; x++) {
      const pos = (y * width + x) * 4;
      let error = 0;
      for (const k of probes) {
        error += delta(start + k, pos + k);
        if (error > threshold * 4) continue scan;
      }
      error = 0;
      for (const k of offsets) {
        error += delta(start + k, pos + k);
        if (error > offsets.length * threshold / 2) continue scan;
      }
      candidates.push({ x, y, w, h, score: error });
      if (candidates.length > 10000) throw new Error("Zu viele Treffer. Eine grössere Auswahl oder tiefere Toleranz verwenden.");
    }
  }
  const result: Box[] = [box];
  for (const { x, y } of candidates.sort((a, b) => a.score - b.score)) {
    const b = { x, y, w, h };
    if (!result.some(s => overlap(s, b) > 0.3 * w * h)) result.push(b);
    if (result.length >= limit) break;
  }
  return result.slice(1);
}
