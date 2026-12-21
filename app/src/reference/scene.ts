import { backdrop, detect, defaults, groups, limit, suggest } from "./detect.ts";
import { contrast, isAsset, isSurface, isText, readable, validateTree, type Box, type Item } from "./layout.ts";
import { bound, clamp, palette, smartMask, cut, type Pixels } from "./pixels.ts";
import { slice, type Slice } from "./model.ts";

type Word = Box & { text: string; line: number };
type Node = { id: string; parent: string | null; kind: string; box: number[]; text?: string;
  description?: string; layout?: string; slot_kind?: string; protected?: boolean; z: number };
export type Scene = { version: number; image: { width: number; height: number }; nodes: Node[] };
type Region = Box & {role:string; kind:Item["kind"]; text?:string; parent:number|null; tentative:boolean};
export type Analysis = { scene?: Scene; words?: Word[]; regions?:Region[]; error?: string; warning?: string };

const area = (b: Box) => b.w * b.h;
const overlap = (a: Box, b: Box) =>
  Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) *
  Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
export function iou(a: Box, b: Box) {
  const cross = overlap(a, b);
  return cross / (area(a) + area(b) - cross);
}

function corners(p: Pixels, b: Box, color: string) {
  const max = Math.min(64, Math.floor(Math.min(b.w, b.h) / 3));
  const estimates: number[] = [];
  const rgb = [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16));
  for (const x of [b.x, b.x + b.w - 1]) for (const y of [b.y, b.y + b.h - 1]) {
    for (let r = 0; r < max; r++) {
      const i = ((y + (y === b.y ? r : -r)) * p.width + x + (x === b.x ? r : -r)) * 4;
      if (p.data[i + 3] > 128 && rgb.every((c, j) => Math.abs(p.data[i + j] - c) < 28)) {
        estimates.push(Math.round(r * 3.41));
        break;
      }
    }
  }
  return estimates.length < 2 ? 0 : Math.min(max, estimates.sort((a, b) => a - b)[Math.floor(estimates.length / 2)]);
}

const actionName = /^(buy|sell|play|feed|view|shop|equip|unequip|close|ok|cancel|confirm|open|upgrade|kaufen|spielen|verkaufen|schliessen|ausrüsten|ansehen|x)$/i;
export function textRole(text: string, b: Box) {
  if (actionName.test(text)) return "Aktion";
  if (/^(search|suche|suchen)/i.test(text)) return "Suchfeld";
  if (/^[\d.,$€% /:+-]+$/.test(text)) return "Wert";
  return b.h >= 32 ? "Titel" : "Beschriftung";
}

function configure(p: Pixels, b: Slice, kind: Item["kind"], role: string, name: string, origin: Item["origin"]) {
  b.name = name.trim().replace(/[\u0000-\u001f]/g, " ").slice(0, 100) || role;
  b.kind = kind; b.role = role; b.origin = origin;
  b.radius = isSurface(b) ? corners(p, b, b.color) : 0;
  if (isText(b)) {
    b.fontSize = clamp(Math.round(Math.min(b.h * (origin === "ocr" ? 0.86 : 0.72), 1.8*b.w/Math.max(1,b.name.length))), 10, 72);
    const colors = palette(p, b);
    const edge=palette(p,b,true)[0]??b.color;
    b.ink = colors.reduce((best,c)=>contrast(c,edge)>contrast(best,edge)?c:best,colors[0]??readable(edge));
    if(contrast(b.ink,edge)<1.25)b.ink=readable(edge);
  }
  return b;
}

export function importScene(p: Pixels, scene: Scene): Slice[] {
  const { image, nodes } = scene;
  if (scene.version !== 1 || !Number.isInteger(image?.width) || !Number.isInteger(image?.height) ||
      image.width <= 0 || image.height <= 0 || !Array.isArray(nodes) || !nodes.length || nodes.length > 500)
    throw new Error("Bitte eine gültige ref2ui-Szene (Version 1) wählen.");
  if (Math.abs(image.width / image.height / (p.width / p.height) - 1) > 0.02)
    throw new Error("Die Szene hat ein anderes Seitenverhältnis als die Vorlage.");
  const found = new Map<string, Slice>();
  const source = new Map(nodes.map(n => [n.id, n]));
  if (source.size !== nodes.length) throw new Error("Doppelte ID in der Szene.");
  for (const n of nodes) {
    if (typeof n.id !== "string" || !/^[a-z][a-z0-9]*(-[a-z0-9]+)*$/.test(n.id) || !Array.isArray(n.box) ||
        (n.layout !== undefined && !["free","grid","list-horizontal","list-vertical"].includes(n.layout)) ||
        (n.text !== undefined && typeof n.text !== "string") ||
        n.box.length !== 4 || !n.box.every(Number.isFinite) || n.box[2] < 1 || n.box[3] < 1 ||
        !["panel", "group", "bar", "text", "slot", "divider"].includes(n.kind))
      throw new Error("Ungültiger Szenenknoten.");
    const seen = new Set([n.id]);
    let parent = n.parent;
    while (parent !== null) {
      if (!source.has(parent) || seen.has(parent)) throw new Error("Fehlende oder zyklische Elternbeziehung.");
      seen.add(parent); parent = source.get(parent)!.parent;
    }
    if (n.kind === "group") continue;
    const [x,y,w,h] = n.box.map((v, i) => v * (i % 2 ? p.height / image.height : p.width / image.width));
    if (x >= p.width || y >= p.height || x + w <= 0 || y + h <= 0) throw new Error("Element liegt ausserhalb des Bildes.");
    const b = slice(p, bound({ x, y, w, h }, p));
    const isAction = n.id === "close" || /^btn-part-\d+$/.test(n.id) || (n.kind === "panel" && /^(btn-|button-|filter$)/.test(n.id));
    const kind = n.kind === "slot" ? (isAction ? "button" : "image") : n.kind === "text" ? (isAction ? "label" : "text") :
      isAction ? "action" : "panel";
    const role = n.kind === "slot" ? n.slot_kind ?? "Grafik" : n.kind === "text" ? textRole(n.text ?? "", b) :
      isAction ? "Taste" : /pill/.test(n.id) ? "Abzeichen" : /card/.test(n.id) ? "Karte" :
      /tooltip/.test(n.id) ? "Tooltip" : n.kind === "bar" ? "Fortschritt" : n.kind === "divider" ? "Trennlinie" : "Fläche";
    configure(p, b, n.protected ? "panel" : kind, role, n.text ?? n.id, "scene");
    b.ref = n.id;
    b.locked = !!n.protected;
    b.description = b.locked ? "" : String(n.description ?? "").slice(0, 350);
    found.set(n.id, b);
  }
  if (found.size > limit || !found.size) throw new Error("Die Szene muss zwischen 1 und 120 sichtbare Elemente enthalten.");
  const ordered: Slice[] = [];
  function visit(id: string | null, parent?: string, section?: string, pattern?: string) {
    for (const n of nodes.filter(n => n.parent === id).sort((a,b) => a.z - b.z)) {
      const item = found.get(n.id);
      if (item) {
        item.parent = parent; item.section = section; item.pattern = pattern;
        ordered.push(item);
      }
      visit(n.id, item?.id ?? parent, item ? section : n.id, n.layout ?? pattern);
    }
  }
  visit(null);
  validateTree(ordered);
  return ordered;
}

// Hinweise der Bildschirmaufnahme werden vor der Zuordnung ausgenommen.
function readLines(p: Pixels, words: Word[]) {
  const lines: Word[] = [], ignored: Box[] = [];
  for (const w of words) {
    if (!w.text.trim() || w.h < 7 || w.w < 2) continue;
    if ((/vollbild|fullscreen|^esc$|^x\.com$|full screen/i.test(w.text) && w.y < p.height * 0.18) ||
        (/^\d+:\d\d$/.test(w.text) && w.y > p.height * 0.93)) {
      ignored.push({ x: 0, y: w.y - w.h, w: p.width, h: w.h * 3 });
    }
  }
  for (const w of words) {
    if (w.h < 7 || !/[\p{L}\d]/u.test(w.text) || ignored.some(r => overlap(r,w) > area(w)*0.6)) continue;
    if (w.text.length === 1 && !/\d/.test(w.text) && w.w < p.width * 0.022) continue;
    const last = lines.at(-1);
    if (last && last.line === w.line && w.x - last.x - last.w < w.h * 0.65 && w.x >= last.x &&
        textRole(last.text, last) === textRole(w.text,w)) {
      last.w = w.x + w.w - last.x;
      const bottom = Math.max(w.y + w.h, last.y + last.h);
      last.y = Math.min(w.y, last.y); last.h = bottom - last.y;
      last.text += " " + w.text;
    } else lines.push({ ...w });
  }
  return { lines, ignored };
}

// Bei weichen Verläufen sind schwächere Kanten oft vollständiger. Kleine
// Kapseln mit Beschriftung werden beim stärkeren Kontrast sichtbar.
function edgeLayers(p:Pixels, lines:Word[]) {
  const boxes:Box[]=[];
  const min=Math.max(12,Math.round(Math.min(p.width,p.height)*0.02));
  for (const threshold of [8,16,24]) {
    for (const b of detect(p,{...defaults,mode:"edges",threshold,min})) {
      const text=lines.some(l=>overlap(l,b)>area(l)*0.7);
      if (threshold>8 && !text) continue;
      if (threshold===24 && b.w<1.4*b.h) continue;
      if (boxes.some(a=>iou(a,b)>0.43)) continue;
      boxes.push(b);
    }
  }
  return boxes;
}

export function infer(p: Pixels, words: Word[], geometry?: Box[], regions:Region[] = []) {
  const { lines, ignored } = readLines(p, words);
  const bg=backdrop(p);
  const mode = suggest(p,bg);
  const boxes = geometry ?? (mode==="edges" ? edgeLayers(p,lines) : detect(p, { ...defaults, mode },bg));
  const result: Slice[] = [];
  for (const b of boxes) {
    if (ignored.some(r => overlap(r, b) > 0.35 * area(b)) ||
        lines.some(l => iou(l,b) > 0.52) || area(b) > p.width*p.height*0.87) continue;
    const inside = lines.filter(l => overlap(l, b) > area(l) * 0.72);
    const action = inside.find(l => actionName.test(l.text));
    const icon = mode === "objects" && !inside.length;
    const role = icon ? "Icon" : action ? "Taste" : b.w > 1.8 * b.h ? "Fläche" : "Karte";
    result.push(configure(p, slice(p, b, icon ? bg : null), icon ? "image" : action ? "action" : "panel", role,
      action?.text ?? role + " " + (result.length + 1), "shape"));
  }
  for (const line of lines) {
    const role = textRole(line.text, line);
    const owner = result.filter(b => isSurface(b) && overlap(line,b) > area(line)*0.7).sort((a,b) => area(a)-area(b))[0];
    const pad = Math.round(line.h * 0.23);
    const box = bound({ x: line.x - pad, y: line.y - pad, w: line.w + 2*pad, h: line.h + 2*pad }, p);
    const b = configure(p, slice(p,box), !owner && role === "Aktion" ? "label" : "text", role, line.text, "ocr");
    b.parent = owner?.id;
    result.push(b);
  }
  if (regions.length && !geometry) {
    const measured:Slice[]=[];
    for (const r of regions.slice(0,limit)) {
      const b=configure(p,slice(p,bound(r,p)),r.kind,r.role,r.text || r.role+" "+(measured.length+1),r.text?"ocr":"shape");
      b.parent=r.parent===null ? undefined : measured[r.parent]?.id;
      b.tentative=r.tentative;
      if(b.kind==="image" && b.role==="Icon" && b.w*b.h<=160000){
        const mask=smartMask(p,b);
        const alpha=cut(p,b,mask);
        let visible=0;
        for(let i=3;i<alpha.length;i+=4)visible+=alpha[i]/255;
        if(visible>b.w*b.h*.13 && visible<b.w*b.h*.91)b.mask=mask;
      }
      measured.push(b);
    }
    const overlays=result.filter(a=>isSurface(a) && a.w>a.h*1.55 && !measured.some(b=>iou(a,b)>.4) &&
      result.filter(c=>c.parent===a.id).length>=3);
    const remaining=result.filter(a=>overlays.includes(a) || overlays.some(b=>a.parent===b.id && a.y>b.y+b.h*.4) ||
      !measured.some(b=>overlap(a,b)>area(a)*.62 || iou(a,b)>.43 ||
        (a.kind==="action" && b.kind==="action" && a.name===b.name && overlap(a,b)>area(a)*.38)));
    const combined=[...measured,...remaining].slice(0,limit);
    for(const b of combined) if(b.parent && !combined.some(a=>a.id===b.parent)) b.parent=undefined;
    return combined;
  }
  const text = result.filter(isText).slice(0,limit);
  const shapes = result.filter(b=>!isText(b)).slice(0,limit-text.length);
  for (const b of text) if (!shapes.some(s=>s.id===b.parent)) b.parent=undefined;
  return [...shapes,...text];
}

export function toScene(p: Pixels, items: Item[]) {
  validateTree(items);
  const ids = new Map<string,string>();
  const used = new Set<string>();
  function unique(key:string) {
    let id = key;
    for (let i=2;used.has(id);i++) id=key+"-"+i;
    used.add(id);
    return id;
  }
  for (const b of items) {
    const button = ["action","button","label"].includes(b.kind);
    const ref = b.origin === "scene" ? b.ref : undefined;
    ids.set(b.id,unique(ref ?? (button ? "btn-" : "")+b.id));
  }
  const sections = [...new Set(items.map(b => b.section).filter(Boolean))];
  const groupIds = sections.map((key,i)=>unique(key || "group-"+i));
  const nodes: Node[] = [];
  sections.forEach((key,i) => {
    const group = items.filter(s => s.section === key);
    const x = Math.min(...group.map(b=>b.x)), y = Math.min(...group.map(b=>b.y));
    nodes.push({ id: groupIds[i], parent:null, z:i+1, kind:"group", layout: group[0].pattern ?? "free",
      description:key, box:[x,y,Math.max(...group.map(b=>b.x+b.w))-x,Math.max(...group.map(b=>b.y+b.h))-y] });
  });
  items.forEach((s,i) => {
    const node: Node = { id:ids.get(s.id)!, parent:s.parent ? ids.get(s.parent)! : (s.section ? groupIds[sections.indexOf(s.section)] : null),
      z:i+1, box:[s.x,s.y,s.w,s.h], kind:isAsset(s) || s.locked ? "slot" : isText(s) ? "text" :
        s.role === "Fortschritt" ? "bar" : s.role === "Trennlinie" ? "divider" : "panel", description:s.description || s.role || s.name };
    if (isText(s)) node.text=s.name;
    if (node.kind==="slot") {
      node.slot_kind=["figure","portrait","icon","effect","background","decor"].includes(s.role ?? "") ? s.role : "icon";
      node.protected=!!s.locked;
    }
    nodes.push(node);
  });
  return { version:1,image:{width:p.width,height:p.height},font_family:"Montserrat",ignore:[],
    background:{description:"UI-Hintergrund",protected:false},nodes };
}

function matching(items: Box[], expected: Box[]) {
  const a = new Set<number>(), b = new Set<number>();
  const hits: {i:number;j:number;score:number}[]=[];
  const pairs = items.flatMap((v,i)=>expected.map((w,j)=>({i,j,score:iou(v,w)}))).sort((l,r)=>r.score-l.score);
  for (const pair of pairs) {
    if (pair.score < 0.5) break;
    if (a.has(pair.i) || b.has(pair.j)) continue;
    a.add(pair.i); b.add(pair.j); hits.push(pair);
  }
  return hits;
}

export function benchmark(items: Box[], expected: Box[]) {
  return {hits:matching(items,expected).length, proposed:items.length, expected:expected.length};
}

export function structuralScore(items:Item[], expected:Item[]) {
  const pairs=matching(items,expected);
  const ids=new Map(pairs.map(({i,j})=>[items[i].id,expected[j].id]));
  const clean=(s:string)=>s.trim().toLowerCase().replace(/\s+/g," ");
  const text=items.filter(isText), labels=expected.filter(isText);
  const words=matching(text,labels).filter(({i,j})=>clean(text[i].name)===clean(labels[j].name));
  const parents=pairs.filter(({i,j})=>expected[j].parent && items[i].parent &&
    ids.get(items[i].parent!)===expected[j].parent);
  return {
    iouMinimum:0.5,geometry:{hits:pairs.length,proposed:items.length,expected:expected.length},
    texts:{hits:words.length,proposed:text.length,expected:labels.length},
    parents:{hits:parents.length,expected:expected.filter(b=>b.parent).length},
    editable:items.filter(b=>!isAsset(b)&&!b.locked).length,
    missing:expected.filter((_,j)=>!pairs.some(v=>v.j===j)).map(b=>b.ref??b.name),
    additional:items.filter(b=>!ids.has(b.id)).map(b=>b.id),
    matches:pairs.map(({i,j,score})=>({id:items[i].id,reference:expected[j].ref??expected[j].id,iou:score}))
  };
}

export function templates(items: Slice[]) {
  const keys = items.map(b => [b.kind, b.role ?? "", ...items.filter(c=>c.parent===b.id).map(c=>c.kind).sort()].join("/"));
  const ids = groups(items);
  const sizes = ids.map((v,i)=>v ? keys[i]+"-"+v : "");
  const patterns = [...new Set(sizes.filter(key=>key && sizes.filter(k=>k===key).length>1))];
  return items.map((s,i)=>({...s, group: patterns.indexOf(sizes[i])+1}));
}
