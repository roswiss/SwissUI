// Typen und Hilfen rund um das Roblox UI Document und den Browser-Renderer (renderer/renderer.js)

export interface RuiNode {
  id: string;
  className: string;
  name?: string;
  tags?: unknown[];
  properties?: Record<string, unknown>;
  children?: RuiNode[];
  styleLink?: string;
  repeat?: { $state?: string; as?: string; key?: string };
  conditions?: Record<string, unknown>;
  events?: Record<string, unknown>;
}

export interface RuiDoc {
  schemaVersion?: number;
  meta?: { name?: string; description?: string };
  themes?: { default?: string; available?: string[] };
  stylesheets?: { id: string; name?: string; role?: string }[];
  root?: RuiNode;
  screens?: RuiNode[];
  [k: string]: unknown;
}

export interface DocEntry {
  id: string;
  label: string;
  root: string;
  own: boolean;
  name: string;
  mtime: number;
}

// Heartbeat einer KI-Sitzung (.rui-live/<thread>.json, siehe tools/rui-live.mjs)
export interface LiveEntry {
  key: string;
  thread: string;
  doc: string | null;
  focus: string | null;
  note: string | null;
  status: "working" | "done";
  updatedAt: string;
}
export const LIVE_TIMEOUT_MS = 120_000;
export const isActive = (l: LiveEntry, now = Date.now()) => l.status === "working" && now - Date.parse(l.updatedAt) < LIVE_TIMEOUT_MS;
export const agoLabel = (ms: number) => {
  const s = Math.max(0, Math.round(ms / 1000));
  return s < 5 ? "gerade eben" : s < 60 ? `vor ${s} s` : s < 3600 ? `vor ${Math.round(s / 60)} min` : `vor ${Math.round(s / 3600)} h`;
};

export type StyleSources=Partial<Record<"Position"|"Size"|"TextSize"|"Visible"|"ZIndex",{sheet:string;id:string;value:unknown}>>;
export interface LayoutEntry {
  sources?:StyleSources;
  scale?:number;
  id: string;
  class: string;
  screen?: string;
  x: number;
  y: number;
  w: number;
  h: number;
  text?: string;
}

export interface RenderResult {
  layout: LayoutEntry[];
  log: string[];
  activeQueries: string[];
  zones: { id: string; label: string; kind: string }[];
  screens: { id: string; name: string; displayOrder: number; enabled: boolean }[];
}

export interface RenderOptions {
  fxLive?: boolean;
  fxInteractive?: boolean;
  fxTimeMs?: number;
  editSources?:boolean;
  width: number;
  height: number;
  insetTop?: number;
  useFontMetrics?: boolean;
  theme?: string | null;
  preferredInput?: "KeyboardAndMouse" | "Touch" | "Gamepad";
  pressIds?: string[] | null;
  manualInput?: boolean;
  hoverIds?: string[];
  play?: boolean;
  notch?: number;
  touch?: boolean;
  zones?: boolean;
  assetBase?: string; // URL-Praefix fuer lokale Bild-Assets (doc.assets[].source.file), z. B. /rui/asset?file=
}

declare global {
  interface Window {
    SwissUIFx?: {
      sound(p:unknown,event:string):void;
      seek(host:Element,id:string,ms:number,play:boolean):void;
    };
    RobloxUIRenderer?: {
      render(doc: RuiDoc, host: HTMLElement, opts: RenderOptions): RenderResult;
      paintCss?(gradient: unknown, width?: number, height?: number): string;
    };
    __rui?: RenderResult;
  }
}

export interface Device {
  id: string;
  label: string;
  hint: string;
  w: number;
  h: number;
  touch: boolean;
}

// Gleiche Bildschirme wie die E2E-Szenarien, die gegen Roblox Studio gemessen sind
export const DEVICES: Device[] = [
  { id: "desktop", label: "Desktop", hint: "1920 × 1080, Maus", w: 1920, h: 1080, touch: false },
  { id: "tablet", label: "Tablet", hint: "1024 × 768, Maus", w: 1024, h: 768, touch: false },
  { id: "phone", label: "Phone", hint: "844 × 390, Maus", w: 844, h: 390, touch: false },
  { id: "touch", label: "Touch", hint: "736 × 414, Touch-Eingabe", w: 736, h: 414, touch: true },
  { id: "portrait", label: "Hochformat", hint: "390 × 844, Touch-Eingabe", w: 390, h: 844, touch: true },
  { id: "small", label: "Klein", hint: "320 × 568, Touch-Eingabe", w: 320, h: 568, touch: true },
];

export const rootsOf = (doc: RuiDoc | null): RuiNode[] => (doc ? doc.screens ?? (doc.root ? [doc.root] : []) : []);

export function findNode(doc: RuiDoc | null, id: string): RuiNode | null {
  const walk = (n: RuiNode): RuiNode | null => {
    if (n.id === id) return n;
    for (const c of n.children ?? []) { const f = walk(c); if (f) return f; }
    return null;
  };
  for (const r of rootsOf(doc)) { const f = walk(r); if (f) return f; }
  return null;
}

export function pathTo(doc: RuiDoc | null, id: string): string[] {
  const walk = (n: RuiNode, acc: string[]): string[] | null => {
    if (n.id === id) return [...acc, n.id];
    for (const c of n.children ?? []) { const f = walk(c, [...acc, n.id]); if (f) return f; }
    return null;
  };
  for (const r of rootsOf(doc)) { const f = walk(r, []); if (f) return f; }
  return [];
}

export const countNodes = (doc: RuiDoc | null): number => {
  const c = (n: RuiNode): number => 1 + (n.children ?? []).reduce((s, k) => s + c(k), 0);
  return rootsOf(doc).reduce((s, r) => s + c(r), 0);
};

// Kopien aus repeat heissen "<id>[<key>]"
export const baseId = (renderedId: string) => renderedId.replace(/\[[^\]]*\]$/, "");
export const matchesId = (renderedId: string, id: string) => renderedId === id || renderedId.startsWith(id + "[");

const num = (v: unknown) => (typeof v === "number" ? String(Math.round(v * 1000) / 1000) : String(v));

// Dokumentwerte lesbar machen: {"$type":"UDim2","value":[...]} usw.
export function formatValue(v: unknown): string {
  if (v === null || v === undefined) return "–";
  if (typeof v === "string") return v === "" ? '""' : v;
  if (typeof v === "number" || typeof v === "boolean") return num(v);
  if (Array.isArray(v)) return v.map(formatValue).join(", ");
  if (typeof v === "object") {
    const o = v as Record<string, unknown>;
    if ("$token" in o) return "Token " + String(o.$token);
    if ("$state" in o) return "State " + String(o.$state) + (o.format ? ` (${String(o.format)})` : "") + (o.map ? " → Zuordnung" : "");
    if ("$asset" in o) return "Asset " + String(o.$asset);
    if ("$type" in o) {
      const t = String(o.$type), val = o.value;
      if (t === "UDim2" && Array.isArray(val)) return `{${num(val[0])}, ${num(val[1])}}, {${num(val[2])}, ${num(val[3])}}`;
      if (t === "UDim" && Array.isArray(val)) return `{${num(val[0])}, ${num(val[1])}}`;
      if (t === "Color3") return String(val);
      if (t === "Enum") return `${o.enum ? String(o.enum) + "." : ""}${String(val)}`;
      if (t === "LocalizedString") return `"${String(o.source ?? "")}" (${String(o.key ?? "")})`;
      if (t === "Content") return o.asset ? "Asset " + String(o.asset) : formatValue(val ?? o.uri);
      if ((t === "ColorSequence" || t === "NumberSequence") && Array.isArray(o.keypoints))
        return (o.keypoints as Record<string, unknown>[]).map((k) => `${num(k.time)}: ${formatValue(k.color ?? k.value)}`).join(" · ");
      if (t === "Font" && val && typeof val === "object") { const f = val as Record<string, unknown>; return [f.family, f.weight, f.style].filter(Boolean).join(" "); }
      if (Array.isArray(val)) return `${t}(${val.map(formatValue).join(", ")})`;
      if (val && typeof val === "object") return `${t} ${JSON.stringify(val)}`;
      return `${t} ${formatValue(val)}`;
    }
    const s = JSON.stringify(o);
    return s.length > 80 ? s.slice(0, 77) + "…" : s;
  }
  return String(v);
}

// Farbwert aus einer Property, falls es eine feste Farbe ist (fuer Farbfelder in den Properties)
export function colorOf(v: unknown): string | null {
  if (typeof v === "string" && /^#[0-9a-f]{6}$/i.test(v)) return v;
  if (v && typeof v === "object" && (v as Record<string, unknown>).$type === "Color3") {
    const val = (v as Record<string, unknown>).value;
    if (typeof val === "string" && /^#[0-9a-f]{6}$/i.test(val)) return val;
  }
  return null;
}

// Kurzes Zeichen je Klasse fuer den Instance-Baum
export function classBadge(cls: string): { t: string; c: string } {
  if (cls === "ScreenGui") return { t: "SG", c: "#60a5fa" };
  if (cls === "Frame" || cls === "CanvasGroup") return { t: "F", c: "#a78bfa" };
  if (cls === "ScrollingFrame") return { t: "SF", c: "#a78bfa" };
  if (cls.startsWith("Text")) return { t: "T", c: "#34d399" };
  if (cls.startsWith("Image")) return { t: "I", c: "#f472b6" };
  if (cls === "StyleQuery") return { t: "Q", c: "#fbbf24" };
  if (cls.startsWith("UI")) return { t: "UI", c: "#94a3b8" };
  return { t: cls.slice(0, 2), c: "#94a3b8" };
}

export const timeLabel = (d: Date) => d.toLocaleTimeString("de-CH", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
