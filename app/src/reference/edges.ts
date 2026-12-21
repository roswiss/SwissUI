import type { Box } from "./layout";
import type { Pixels } from "./pixels";

type Line = { start: number; end: number; at: number; strength: number };
type Candidate = Box & { score: number };

// Lange Helligkeits- oder Farbsprünge sind auch auf halbtransparenten
// Panels stabil. Kleine Unterbrechungen (Lichtreflexe) überbrücken.
function scan(p: Pixels, vertical: boolean, threshold: number, min: number) {
  const { width, height, data } = p;
  const length = vertical ? height : width, count = vertical ? width : height;
  const stride = vertical ? width * 4 : 4, across = vertical ? 4 : width * 4;
  const lines: Line[] = [];
  for (let k = 1; k < count; k++) {
    let start = -1, end = -1, sum = 0, hits = 0;
    for (let i = 0; i < length + 4; i++) {
      if (i < length) {
        const a = k * across + i * stride, b = a - across;
        const diff = Math.max(Math.abs(data[a] - data[b]), Math.abs(data[a + 1] - data[b + 1]),
          Math.abs(data[a + 2] - data[b + 2]), Math.abs(data[a + 3] - data[b + 3]));
        if (diff >= threshold) {
          if (start < 0) start = i;
          end = i + 1;
          sum += diff;
          hits++;
          continue;
        }
      }
      if (start < 0 || i - end < 3) continue;
      if (end - start >= min && hits >= 0.72 * (end - start)) {
        lines.push({ start, end, at: k, strength: sum / (end - start) });
      }
      start = -1; sum = hits = 0;
    }
  }
  return lines.sort((a, b) => (b.end - b.start) - (a.end - a.start)).slice(0, 600).sort((a, b) => a.at - b.at);
}

export function rectangles(p: Pixels, tolerance: number, minimum: number): Box[] {
  const threshold = Math.max(5, Math.round(tolerance * 0.65));
  const horizontal = scan(p, false, threshold, Math.max(24, minimum * 0.75));
  const vertical = scan(p, true, threshold, Math.max(12, minimum * 0.42));
  const boxes: Candidate[] = [];
  for (let i = 0; i < horizontal.length; i++) {
    const top = horizontal[i], span = top.end - top.start;
    for (let j = i + 1; j < horizontal.length; j++) {
      const bottom = horizontal[j], h = bottom.at - top.at;
      if (h < minimum || h > span * 4) continue;
      const radius = Math.max(5, Math.min(span * 0.24, h * 0.38));
      if (Math.abs(bottom.start - top.start) > radius || Math.abs(bottom.end - top.end) > radius) continue;
      const l = Math.min(top.start, bottom.start), r = Math.max(top.end, bottom.end);
      if (r - l < minimum) continue;
      let left: Line | undefined, right: Line | undefined;
      const cornerError = (line: Line) => {
        const curve = Math.min(Math.abs(line.at - l), Math.abs(line.at - r));
        return Math.abs(line.start - top.at - curve) + Math.abs(bottom.at - line.end - curve);
      };
      const rank = (line: Line) => Math.abs(line.start + line.end - top.at - bottom.at) + cornerError(line);
      for (const side of vertical) {
        if (side.at < l - radius || side.at > r + radius ||
            Math.abs(side.start - top.at) > radius + 3 || Math.abs(side.end - bottom.at) > radius + 3 ||
            side.end - side.start < h * 0.44 || side.start < top.at - 2 || side.end > bottom.at + 2 ||
            Math.abs(side.start + side.end - top.at - bottom.at) > Math.min(7, Math.max(3, h * 0.07))) continue;
        if (side.at <= l + 4 && (!left || rank(side) < rank(left))) left = side;
        if (side.at >= r - 4 && (!right || rank(side) < rank(right))) right = side;
      }
      if (!left && !right) continue;
      const x = left?.at ?? l - Math.max(0, right!.at - r);
      const w = (right?.at ?? r + Math.max(0, l - x)) - x;
      if (x < 0 || x + w > p.width || w < minimum || w * h > p.width * p.height * 0.94) continue;
      const error = Math.min(left ? cornerError(left) : Infinity, right ? cornerError(right) : Infinity);
      const quality = (left && right ? 1.25 : 1) * Math.min(1.2, 1 + Math.min(top.strength, bottom.strength) / 250) /
        (1 + error / Math.max(12, h * 0.3));
      boxes.push({ x, y: top.at, w, h, score: w * h * quality });
    }
  }
  // Mehrere Linien eines Rahmens und innere Dekoration zusammenführen.
  const selected: Box[] = [];
  for (const b of boxes.sort((a, b) => b.score - a.score)) {
    const inside = selected.some(a => Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x) >= b.w * 0.75 &&
      Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y) >= b.h * 0.75);
    if (!inside) selected.push({ x: b.x, y: b.y, w: b.w, h: b.h });
    if (selected.length === 120) break;
  }
  // Bei dicht gestapelten Tasten kann die Kante der nächsten Zeile
  // stärker sein als die eigene. Gleichmässige Zwischenräume bevorzugen.
  for (const b of selected) {
    if (b.w < b.h * 2) continue;
    const column = selected.filter(a => Math.abs(a.x - b.x) < b.w * 0.06 && Math.abs(a.w - b.w) < b.w * 0.12 &&
      Math.abs(a.h - b.h) < b.h * 0.25).sort((a, c) => a.y - c.y);
    if (column.length < 3) continue;
    const prev = column[column.indexOf(b) - 1];
    if (!prev || Math.abs(b.y - (prev.y + prev.h)) > 2) continue;
    const edge = horizontal.find(s => s.at > b.y + 2 && s.at < b.y + b.h * 0.23 &&
      Math.abs(s.start - prev.x) < prev.h * 0.35 && s.end - s.start > b.w * 0.7);
    if (edge) {
      b.h -= edge.at - b.y;
      b.y = edge.at;
      b.x = prev.x;
      b.w = prev.w;
    }
  }
  return selected;
}
