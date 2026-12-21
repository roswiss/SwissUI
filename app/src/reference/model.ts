import { readable, type Box, type Item } from "./layout.ts";
import { channels, clean, cut, palette, type Mask, type Pixels } from "./pixels.ts";

export type Slice = Item & {
  mask: Mask; replacement?: Pixels;
  // Zuschnitt bleibt in x/y/w/h. Das Design hat eine eigene Zielfläche.
  placement?: Box; pinned?: boolean; hidden?: boolean; overlay?: boolean;
};
export type Source = Pixels & { url: string; name: string };
export const presets = [
  { name: "Handy", w: 390, h: 844 },
  { name: "Klein", w: 320, h: 568 },
  { name: "Quer", w: 844, h: 390 },
  { name: "Tablet", w: 768, h: 1024 },
  { name: "Desktop", w: 1440, h: 900 },
];

let serial = 0;
export function reserveIds(items: Slice[]) {
  for (const b of items) serial = Math.max(serial, Number(b.id.slice(5)));
}
export function sampleColors(p: Pixels, b: Box, bg: string | null) {
  const colors = palette(p, b, false, 32);
  const swatches: string[] = [];
  for (const c of colors) {
    const rgb=channels(c);
    if ([bg,...swatches].some(v=>v && channels(v).every((n,i)=>Math.abs(n-rgb[i])<38))) continue;
    swatches.push(c);
    if (swatches.length===4) break;
  }
  return { color:colors[0] ?? "#555be8",swatches };
}

export function slice(p: Pixels, b: Box, bg: string | null = null, threshold = 16): Slice {
  const {color,swatches}=sampleColors(p,b,bg);
  const n = ++serial;
  return { x: b.x, y: b.y, w: b.w, h: b.h, id: "part-" + n, name: "Element " + n,
    kind: "image", color, swatches, ink: readable(color), radius: 10, group: 0,
    mask: { ...clean, key: bg, tolerance: threshold, soft: 0 } };
}

export function canvas(w: number, h: number) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  return c;
}

export async function decode(file: Blob, name: string): Promise<Source> {
  if (file.size > 32 * 1024 * 1024 || !/^image\/(png|jpeg|webp|avif|bmp)$/i.test(file.type))
    throw new Error("Bitte ein PNG, JPG, WebP, AVIF oder BMP bis 32 MB wählen.");
  const bitmap = await createImageBitmap(file).catch(() => { throw new Error("Bild konnte nicht gelesen werden."); });
  const { width, height } = bitmap;
  try {
    if (width * height > 16777216 || Math.max(width, height) > 8192)
      throw new Error("Maximal 16 Megapixel und 8192 Pixel pro Seite. Bild bitte aufteilen.");
    const c = canvas(width, height);
    const ctx = c.getContext("2d")!;
    ctx.drawImage(bitmap, 0, 0);
    // PNG-Vorschau und Pixeldaten nutzen dieselbe Ausrichtung (auch bei EXIF).
    const data = ctx.getImageData(0, 0, width, height).data;
    return { data, name, width, height, url: URL.createObjectURL(await png(c)) };
  } finally {
    bitmap.close();
  }
}

export function raster(p: Pixels, b: Slice) {
  const c = canvas(b.w, b.h);
  if (b.replacement) {
    const {width,height,data}=b.replacement;
    const raw=canvas(width,height);
    raw.getContext("2d")!.putImageData(new ImageData(new Uint8ClampedArray(data),width,height),0,0);
    const scale=Math.min(b.w/width,b.h/height);
    const ctx=c.getContext("2d")!;
    ctx.imageSmoothingQuality="high";
    ctx.drawImage(raw,(b.w-width*scale)/2,(b.h-height*scale)/2,width*scale,height*scale);
    return c;
  }
  c.getContext("2d")!.putImageData(new ImageData(cut(p, b, b.mask), b.w, b.h), 0, 0);
  return c;
}

// Freistehende Schrift durch zeilenweise interpolierten Hintergrund ersetzen.
// Andere Elemente später ausstanzen, damit sich überlappende Ebenen korrekt verhalten.
export function remainder(p: Pixels, boxes: (Box & Partial<Item> & {overlay?:boolean})[]) {
  boxes=boxes.filter(b=>!b.overlay);
  const c = canvas(p.width, p.height);
  const ctx = c.getContext("2d")!;
  ctx.putImageData(new ImageData(new Uint8ClampedArray(p.data), p.width, p.height), 0, 0);
  for(const b of boxes){
    if(b.kind!=="text" || b.parent) continue;
    const patch=ctx.createImageData(b.w,b.h);
    for(let y=0;y<b.h;y++){
      const row=(b.y+y)*p.width;
      const left=4*(row+Math.max(0,b.x-1)),right=4*(row+Math.min(p.width-1,b.x+b.w));
      for(let x=0;x<b.w;x++)for(let k=0;k<4;k++)
        patch.data[(y*b.w+x)*4+k]=p.data[left+k]+(p.data[right+k]-p.data[left+k])*(x+1)/(b.w+1);
    }
    ctx.putImageData(patch,b.x,b.y);
  }
  for (const b of boxes) if(b.kind!=="text" || b.parent)ctx.clearRect(b.x, b.y, b.w, b.h);
  return c;
}

export function png(c: HTMLCanvasElement) {
  return new Promise<Blob>((resolve, reject) => c.toBlob(b =>
    b ? resolve(b) : reject(new Error("PNG konnte nicht gespeichert werden.")), "image/png"));
}
