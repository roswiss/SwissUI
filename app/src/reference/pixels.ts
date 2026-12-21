import type { Box } from "./layout";

export type Pixels = { data: Uint8ClampedArray; width: number; height: number };
export type Stroke = { restore: boolean; size: number; points: [number, number][] };
export type Mask = { key: string | null; tolerance: number; soft: number; holes: boolean; strokes: Stroke[];
  matte?: number[][] };
export const clean: Mask = { key: null, tolerance: 20, soft: 22, holes: false, strokes: [] };
export const clamp = (x: number, a: number, b: number) => Math.min(b, Math.max(a, x));
export function bound(b: Box, p: Pick<Pixels, "width" | "height">): Box {
  const x = clamp(Math.round(b.x), 0, p.width - 1), y = clamp(Math.round(b.y), 0, p.height - 1);
  return { x, y, w: clamp(Math.round(b.w), 1, p.width - x), h: clamp(Math.round(b.h), 1, p.height - y) };
}

export function hexAt(d: Uint8ClampedArray, i: number) {
  return "#" + (0x1000000 + (d[i] << 16) + (d[i + 1] << 8) + d[i + 2]).toString(16).slice(1);
}

export function palette(p: Pixels, box: Box, border = false, limit = 10) {
  const { x, y, w, h } = box;
  const bins = new Map<number, { n: number; color: string }>();
  function add(cx: number, cy: number) {
    const i = (cy * p.width + cx) * 4, d = p.data;
    if (d[i + 3] < 128) return;
    const k = ((d[i] >> 4) << 8) | ((d[i + 1] >> 4) << 4) | (d[i + 2] >> 4);
    const hit = bins.get(k);
    if (hit) hit.n++;
    else bins.set(k, { n: 1, color: hexAt(d, i) });
  }
  if (border) {
    for (let i = x; i < x + w; i++) { add(i, y); add(i, y + h - 1); }
    for (let j = y + 1; j < y + h - 1; j++) { add(x, j); add(x + w - 1, j); }
  } else {
    const step = Math.max(1, Math.floor(Math.sqrt(w * h / 20000)));
    for (let j = y; j < y + h; j += step) for (let i = x; i < x + w; i += step) add(i, j);
  }
  return [...bins.values()].sort((a, b) => b.n - a.n).slice(0, limit).map(b => b.color);
}

export function channels(key: string) {
  const n = parseInt(key.slice(1), 16);
  return [n >> 16, (n >> 8) & 255, n & 255];
}

// Sichtbare RGB-Werte auf derselben Hintergrundfarbe vergleichen.
export function diff(source: Uint8ClampedArray, result: Uint8ClampedArray, background: string) {
  if (source.length !== result.length) throw new Error("Bildgrössen weichen ab.");
  const map = new Uint8ClampedArray(source.length), bg = channels(background);
  let count = 0;
  for (let k = 0; k < source.length; k += 4) {
    const alpha = source[k + 3] / 255;
    let distance = 0;
    for (let j = 0; j < 3; j++) {
      const a = Math.round(source[k + j] * alpha + bg[j] * (1 - alpha));
      distance = Math.max(distance, Math.abs(a - result[k + j]));
    }
    if (distance) count++;
    map[k] = distance ? 130 + distance * 4 : source[k] * 0.2;
    map[k + 1] = distance ? 34 : source[k + 1] * 0.2;
    map[k + 2] = distance ? 96 : source[k + 2] * 0.2;
    map[k + 3] = 255;
  }
  return { map, count };
}

export function distance(d: Uint8ClampedArray, i: number, c: number[]) {
  return Math.max(Math.abs(d[i] - c[0]), Math.abs(d[i + 1] - c[1]), Math.abs(d[i + 2] - c[2]));
}

// Eckfelder statt einzelner Pixel abtasten. Schatten bleiben als anteilige Deckung erhalten.
export function smartMask(p:Pixels,b:Box):Mask {
  const side=Math.max(1,Math.round(Math.min(b.w,b.h)*.07));
  const corners:number[][]=[];
  for(const y of [b.y,b.y+b.h-side])for(const x of [b.x,b.x+b.w-side]){
    const color=palette(p,{x,y,w:side,h:side})[0];
    if(!color) return {...clean};
    corners.push(channels(color));
  }
  const key=hexAt(new Uint8ClampedArray(corners[0]),0);
  return {...clean,key,tolerance:5,soft:52,matte:corners};
}

// Flutfüllung nur von den Aussenkanten. Standardmässig bleiben eingeschlossene
// Flächen (z. B. weisse Augen vor weissem Hintergrund) unangetastet.
export function cut(p: Pixels, box: Box, mask: Mask) {
  const { x, y, w, h } = box, n = w * h;
  const out = new Uint8ClampedArray(n * 4);
  for (let j = 0; j < h; j++) {
    const start = ((y + j) * p.width + x) * 4;
    out.set(p.data.subarray(start, start + w * 4), j * w * 4);
  }
  if (mask.key) {
    const key = channels(mask.key), seen = new Uint8Array(n), queue = new Int32Array(n);
    let tail = 0;
    const visit = (i: number) => {
      if (seen[i]) return;
      seen[i] = 1;
      const k = i * 4;
      if(mask.matte){
        const [tl,tr,bl,br]=mask.matte;
        const u=(i%w)/Math.max(1,w-1), v=Math.floor(i/w)/Math.max(1,h-1);
        for(let j=0;j<3;j++)key[j]=Math.round((tl[j]*(1-u)+tr[j]*u)*(1-v)+(bl[j]*(1-u)+br[j]*u)*v);
      }
      const diff = distance(out, k, key);
      if (out[k + 3] === 0 || diff <= mask.tolerance) {
        out[k + 3] = 0;
        queue[tail++] = i;
      } else if (diff < mask.tolerance + mask.soft) {
        let a = (diff - mask.tolerance) / mask.soft;
        if(mask.matte){
          for(let j=0;j<3;j++){
            const delta=out[k+j]-key[j];
            a=Math.max(a,Math.abs(delta)/Math.max(1,delta<0?key[j]:255-key[j]));
          }
        }
        // Hintergrundfarbe aus teiltransparenten Randpixeln herausrechnen.
        for (let c = 0; c < 3; c++) out[k + c] = key[c] + (out[k + c] - key[c]) / a;
        out[k + 3] *= a;
        queue[tail++] = i;
      }
    };
    if (mask.holes) {
      for (let i = 0; i < n; i++) visit(i);
    } else {
      for (let i = 0; i < w; i++) { visit(i); visit(n - w + i); }
      for (let j = 0; j < n; j += w) { visit(j); visit(j + w - 1); }
      for (let k = 0; k < tail; k++) {
        const i = queue[k];
        if (i % w) visit(i - 1);
        if ((i + 1) % w) visit(i + 1);
        if (i >= w) visit(i - w);
        if (i < n - w) visit(i + w);
      }
    }
  }
  // Absolute Bildkoordinaten erhalten Korrekturen auch nach Kantenänderungen.
  for (const { restore, size, points } of mask.strokes) {
    const r = size / 2;
    const stamp = (cx: number, cy: number) => {
      for (let j = Math.max(y, Math.ceil(cy - r)); j <= Math.min(y + h - 1, cy + r); j++)
        for (let i = Math.max(x, Math.ceil(cx - r)); i <= Math.min(x + w - 1, cx + r); i++) {
          if ((i - cx) ** 2 + (j - cy) ** 2 > r ** 2) continue;
          const k = ((j - y) * w + i - x) * 4, src = (j * p.width + i) * 4;
          if (restore) out.set(p.data.subarray(src, src + 4), k);
          else out[k + 3] = 0;
        }
    };
    points.forEach(([cx, cy], i) => {
      const [px, py] = points[i - 1] ?? points[i];
      const steps = Math.max(1, Math.ceil(Math.hypot(cx - px, cy - py) / Math.max(0.5, r / 2)));
      for (let k = 1; k <= steps; k++) stamp(Math.round(px + (cx - px) * k / steps), Math.round(py + (cy - py) * k / steps));
    });
  }
  return out;
}

export function trim(data: Uint8ClampedArray, b: Box): Box | null {
  let x = b.w, y = b.h, right = -1, bottom = -1;
  for (let i = 0; i < b.w * b.h; i++) {
    if (!data[i * 4 + 3]) continue;
    const u = i % b.w, v = Math.floor(i / b.w);
    x = Math.min(x, u); y = Math.min(y, v);
    right = Math.max(right, u); bottom = Math.max(bottom, v);
  }
  return right < 0 ? null : { x: b.x + x, y: b.y + y, w: right - x + 1, h: bottom - y + 1 };
}
