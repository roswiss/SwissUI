import { makeZip } from "../lib/zip";
import { offlineHTML } from "./offline";
import { home, menuOf, page, restKey, validateMenus, arrange, backgroundBox, isAsset, isSurface, isText, type Design } from "./layout";
import { audit, guide, guides, prompt, specification, tokens } from "./brief";
import { toScene } from "./scene";
import { canvas, png, raster, remainder, type Slice, type Source } from "./model";
import { roblox } from "./roblox";
import component from "./Mockup.tsx?raw";
import layout from "./layout.ts?raw";
import css from "./mockup.css?raw";

type Size = { w: number; h: number };

export function code(design: Design) {
  const assets = design.items.filter(b => b.kind === "image" || b.kind === "button");
  return [
    'import { Mockup } from "./Mockup";',
    'import type { Design } from "./layout";',
    '',
    'export const design: Design = ' + JSON.stringify(design, null, 2) + ';',
    '',
    'const images: Record<string, string> = {',
    ...(design.menus ?? [home]).filter(m=>page(design,m.id).rest).map(m=>
      '  "'+restKey(m.id)+'": new URL("./assets/'+restKey(m.id)+'.png", import.meta.url).href,'),
    ...assets.map(b => '  "' + b.id + '": new URL("./assets/' + b.id + '.png", import.meta.url).href,'),
    '};',
    '',
    'export default function ReferenceUI({ value = design, onAction }: { value?: Design; onAction?: (id: string) => void }) {',
    '  return <div className={value.adaptive ? "sui-safe" : undefined} style={{ width: "100%", height: "100%", background: value.background }}>',
    '    <Mockup design={value} images={images} onAction={onAction} />',
    '  </div>;',
    '}',
    '',
  ].join("\n");
}

function textLines(c: CanvasRenderingContext2D, text: string, width: number) {
  const lines: string[] = [];
  let line = "";
  for (const word of text.split(/(\s+)/)) {
    if (line && c.measureText(line + word).width > width) {
      lines.push(line.trimEnd());
      line = "";
    }
    for (const char of word) {
      if (line && c.measureText(line + char).width > width) {
        lines.push(line);
        line = "";
      }
      line += char;
    }
  }
  return [...lines, line];
}

export function drawMock(source: Source, slices: Slice[], design: Design, size: Size) {
  const plan = arrange(design, size.w, size.h);
  if (plan.height > 16384 || size.w * plan.height > 24000000)
    throw new Error("Mockup zu lang für ein PNG. Weniger Elemente oder breiteres Gerät wählen.");
  const c = canvas(size.w, Math.ceil(plan.height));
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = design.background;
  ctx.fillRect(0, 0, c.width, c.height);
  if (design.rest && !design.adaptive) {
    const box = backgroundBox(design, size.w, size.h);
    ctx.drawImage(remainder(source, slices), box.x, box.y, box.w, box.h);
  }
  for (const b of plan.items) {
    const { x, y, w, h } = b;
    ctx.globalAlpha=(b.opacity??100)/100;
    if (!isAsset(b)) {
      ctx.save();
      ctx.beginPath();
      ctx.roundRect(x, y, w, h, isSurface(b) ? b.radius : 0);
      ctx.clip();
      if (isSurface(b)) {
        ctx.fillStyle = b.color;
        if(b.gradient){
          const horizontal=b.gradient.axis==="x";
          const paint=ctx.createLinearGradient(x,y,x+(horizontal?w:0),y+(horizontal?0:h));
          paint.addColorStop(0,b.color);paint.addColorStop(1,b.gradient.end);
          ctx.fillStyle=paint;
        }
        ctx.fill();
        if(b.outline){
          ctx.lineWidth=2*b.outline.width;
          ctx.strokeStyle=b.outline.color;
          ctx.stroke();
        }
      }
      if (!isText(b)) { ctx.restore(); continue; }
      const font = b.fontSize ?? 16;
      ctx.font = (b.weight??600)+" " + font + "px "+(b.family??"system-ui");
      ctx.textBaseline = "middle";
      ctx.textAlign = b.align??"center";
      ctx.fillStyle = b.ink;
      const lines = textLines(ctx, b.name, w - (b.fontSize ? 0 : 16));
      const anchor=b.align==="left"?x:b.align==="right"?x+w:x+w/2;
      lines.forEach((line, i) => ctx.fillText(line, anchor, y + h / 2 + font * 1.2 * (i - (lines.length - 1) / 2)));
      ctx.restore();
    } else {
      const img = raster(source, slices.find(s => s.id === b.id)!);
      const scale = Math.min(w / img.width, h / img.height);
      const dw = img.width * scale, dh = img.height * scale;
      ctx.drawImage(img, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh);
    }
  }
  return c;
}

export function mockPNG(source: Source, slices: Slice[], design: Design, size: Size) {
  return png(drawMock(source, slices, design, size));
}

const bytes = async (blob: Blob) => new Uint8Array(await blob.arrayBuffer());

type Sources = Map<string,Source>;
export async function bundle(base: Source, slices: Slice[], design: Design, size: Size, colors: string[], sources?: Sources) {
  validateMenus(design);
  const files: Record<string, string | Uint8Array> = {
    "ReferenceUI.tsx": code(design), "Mockup.tsx": component,
    "layout.ts": layout, "mockup.css": css,
    "design.json": JSON.stringify({ design, colors, viewport: size }, null, 2),
    "documents/referenz.json": JSON.stringify(roblox(design, size.w, size.h, "assets"), null, 2),
    "README.md": [
      "# Referenz-UI", "",
      "## React im Web", "",
      "Den Ordner in ein React-Projekt mit TypeScript, JSX und CSS-Importen kopieren (z. B. Vite).",
      "Die umgebende Fläche braucht eine Höhe. Das Layout reagiert auf die Grösse dieses Containers.", "",
      "```tsx", 'import ReferenceUI from "./ReferenceUI";', "",
      'export function App() {', '  return <div style={{ height: "100dvh" }}>',
      '    <ReferenceUI onAction={id => console.log(id)} />', '  </div>;', '}', "```", "",
      "Für eigene Texte oder Daten das exportierte design anpassen und als value übergeben.",
      "Part aus Mockup.tsx kann einzeln verwendet werden. group verbindet geometrisch ähnliche Elemente.",
      "Bildtasten brauchen aussagekräftige Namen. Die Anwendungslogik gehört in onAction.", "",
      "## Menüs", "",
      "Ein Klick öffnet das verknüpfte Menü. Zurück oder Escape folgt dem Besuchsverlauf (bis zu 16 Ebenen).",
      "Die Startseite hat die ID main. Das Feld link enthält die Ziel-ID oder back. onAction erhält auch Klicks mit Menüwechsel.",
      "mockup.png und analyse zeigen das Hauptmenü. Weitere Seiten liegen unter menues/<ID>.", "",
      "## Roblox", "",
      "documents/referenz.json enthält im responsiven Modus breitenabhängige StyleQuery-Regeln. PNG-Pfade sind relativ zum Repository.",
      "analyse enthält die ref2ui-Szene, Geräteprüfung, Designwerte, Bildaufträge und drei Ansichten.",
      "Beim Übertragen die Pfade auf freie Dateinamen anpassen. Am einfachsten im Bildstudio direkt als neues Dokument öffnen.",
      "Die Menüwechsel sind als Activated-Aktionen und lokale Zustände im Dokument enthalten.",
      "Bilder für das Spiel separat auf Roblox hochladen und die Asset-IDs eintragen. Aktionen im Spiel ergänzen.",
    ].join("\n"),
  };
  for (const m of design.menus ?? [home]) {
    const view = page(design,m.id);
    const source = sources?.get(m.id) ?? base;
    const parts = slices.filter(b=>menuOf(b)===m.id);
    const prefix = m.id===home.id ? "" : "menues/"+m.id+"/";
    files[prefix+"mockup.png"] = await bytes(await mockPNG(source, parts, view, size));
    const dir = prefix+"analyse/";
    files[dir+"szene.json"] = JSON.stringify(toScene(source,view.items),null,2);
    files[dir+"tokens.json"] = JSON.stringify(tokens(view),null,2);
    files[dir+"geraete.json"] = JSON.stringify(audit(view),null,2);
    files[dir+"aufbau.txt"] = specification(view);
    for (const mode of guides) files[dir+mode+".png"] = await bytes(await png(guide(view,mode)));
    for (const b of parts) {
      if(!view.items.some(item=>item.id===b.id))continue;
      if (isAsset(b) || b.locked) files[dir+"prompts/"+b.id+".txt"] = prompt(view,b);
      if (isAsset(b) && !b.locked) files["assets/" + b.id + ".png"] = await bytes(await png(raster(source, b)));
    }
    if (view.rest) files["assets/"+restKey(m.id)+".png"] = await bytes(await png(remainder(source, parts)));
  }
  return makeZip(files);
}

function imageData(source: Source, slices: Slice[], design: Design, sources?: Sources, resize=false) {
  const images: Record<string, string> = {};
  if (design.rest) for (const m of design.menus ?? [home]) {
    if (page(design,m.id).rest) images[restKey(m.id)]=remainder(sources?.get(m.id) ?? source,
      slices.filter(b=>menuOf(b)===m.id)).toDataURL("image/png").split(",")[1];
  }
  for (const b of slices) {
    const target=design.items.find(item=>item.id===b.id);
    if (!target || !isAsset(b))continue;
    let image=raster(sources?.get(menuOf(b)) ?? source,b);
    if(resize && (target.w!==image.width || target.h!==image.height)){
      const dest=canvas(target.w,target.h);
      const scale=Math.min(target.w/image.width,target.h/image.height);
      const w=image.width*scale,h=image.height*scale;
      dest.getContext("2d")!.drawImage(image,(target.w-w)/2,(target.h-h)/2,w,h);
      image=dest;
    }
    images[b.id]=image.toDataURL("image/png").split(",")[1];
  }
  return images;
}

export async function playable(source: Source, slices: Slice[], design: Design, sources?: Sources) {
  const {default:js}=await import("virtual:swissui-player");
  const images=imageData(source,slices,design,sources);
  for (const key of Object.keys(images)) images[key]="data:image/png;base64,"+images[key];
  return offlineHTML(design,images,js,css);
}

export async function saveStudio(source: Source, slices: Slice[], design: Design, size: Size, sources?: Sources) {
  const images=imageData(source,slices,design,sources,true);
  const body = JSON.stringify({ design, images, width: size.w, height: size.h });
  if (new Blob([body]).size > 32 * 1024 * 1024) throw new Error("Über 32 MB. Bitte als ZIP exportieren.");
  const res = await fetch("/api/reference", { method: "POST", body,
    headers: { "Content-Type": "application/json", "X-RUI-Client": "reference" } });
  const response = await res.json();
  if (!res.ok || !response.id) throw new Error(response.error || "Speichern fehlgeschlagen");
  return response.id as string;
}
