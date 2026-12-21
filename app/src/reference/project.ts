import { limit } from "./detect.ts";
import { isAsset, validateMenus } from "./layout.ts";
import { combine, type Project } from "./menus.ts";
import { canvas, png, presets, reserveIds, type Slice } from "./model.ts";
import type { Pixels } from "./pixels.ts";

const maximum = 200 * 1024 * 1024;
const headerMax = 4 * 1024 * 1024;
const validColor = (s: string) => typeof s==="string" && /^#[a-f0-9]{6}$/i.test(s);
const int = (n: number, min: number, max: number) => Number.isInteger(n) && n>=min && n<=max;
function check(ok: unknown): asserts ok {
  if (!ok) throw new Error("Ungültige oder unvollständige SwissUI-Projektdatei.");
}

function checkSlice(b: Slice, source: Pixels) {
  const f=b.placement;
  check(f===undefined || f && int(f.w,1,source.width) && int(f.h,1,source.height) &&
    int(f.x,0,source.width-f.w) && int(f.y,0,source.height-f.h));
  check([b.pinned,b.hidden,b.overlay,b.hollow].every(v=>v===undefined || typeof v==="boolean"));
  check(b.opacity===undefined || int(b.opacity,0,100));
  check(b.align===undefined || ["left","center","right"].includes(b.align));
  const a=b.stack;
  check(a===undefined || a && ["x","y"].includes(a.axis) && int(a.gap,0,256) && int(a.pad,0,256) &&
    ["start","center","end","stretch"].includes(a.align));
  check(typeof b.id==="string" && /^part-\d{1,9}$/.test(b.id) && typeof b.name==="string" && b.name.length<=120 &&
    ["image","button","text","label","panel","action"].includes(b.kind) && !(b.locked && isAsset(b)) &&
    validColor(b.color) && validColor(b.ink) && int(b.radius,0,100) &&
    int(b.w,1,source.width) && int(b.h,1,source.height) &&
    int(b.x,0,source.width-b.w) && int(b.y,0,source.height-b.h));
  check([b.role,b.ref,b.description,b.section,b.pattern,b.parent].every(s=>s===undefined || typeof s==="string"));
  check(b.swatches===undefined || (Array.isArray(b.swatches) && b.swatches.length<=32 && b.swatches.every(validColor)));
  check(!b.gradient || (validColor(b.gradient.end) && ["x","y"].includes(b.gradient.axis)));
  check(!b.outline || (validColor(b.outline.color) && int(b.outline.width,1,16)));
  check((b.weight===undefined || [400,600,800].includes(b.weight)) &&
    (b.family===undefined || ["system-ui","Arial","Georgia"].includes(b.family)) &&
    (b.fontSize===undefined || int(b.fontSize,8,96)));
  const m=b.mask;
  check(m && (m.key===null || validColor(m.key)) && int(m.soft,0,255) && int(m.tolerance,0,255) &&
    typeof m.holes==="boolean" && Array.isArray(m.strokes));
  if (m.matte) check(Array.isArray(m.matte) && m.matte.length===4 &&
    m.matte.every(c=>Array.isArray(c) && c.length===3 && c.every(v=>Number.isFinite(v) && v>=0 && v<=255)));
  let effort=0;
  for (const stroke of m.strokes) {
    check(typeof stroke.restore==="boolean" && int(stroke.size,1,80) && Array.isArray(stroke.points));
    for (const [i,point] of stroke.points.entries()) {
      check(Array.isArray(point) && point.length===2 && point.every(x=>Number.isFinite(x) && Math.abs(x)<=32768));
      const [x,y]=stroke.points[i-1] ?? point;
      effort += stroke.size**2 + 4*stroke.size*Math.hypot(point[0]-x,point[1]-y);
      check(effort<100000000);
    }
  }
}

function validate(project: Project) {
  const {source,sheets,colors} = project;
  check(typeof source.name==="string" && source.name.length<=1024 && Array.isArray(sheets) &&
    sheets.length<=32 && sheets.some(s=>s.id===project.current) &&
    sheets.every(s=>Array.isArray(s.items)) && sheets.flatMap(s=>s.items).length<=limit);
  check(typeof project.adaptive==="boolean" && typeof project.rest==="boolean" &&
    int(project.gap,0,64) && int(project.device,0,presets.length) && validColor(project.background) &&
    Array.isArray(colors) && colors.length<=256 && colors.every(validColor));
  for (const sheet of sheets) {
    const p=sheet.source ?? source;
    check(typeof p.name==="string" && p.name.length<=1024 && int(p.width,1,8192) && int(p.height,1,8192) &&
      p.width*p.height<=16777216);
    for (const b of sheet.items) checkSlice(b,p);
  }
  validateMenus(combine(project).design);
}

// Header und rohe RGBA-Daten zusammen komprimieren. Damit bleiben auch
// halbtransparente Kanten und Farben unter vollständig transparenten Pixeln erhalten.
export async function writeProject(project: Project) {
  validate(project);
  const buffers: BlobPart[] = [];
  function store(p: Pixels) {
    check(p.data.length===p.width*p.height*4);
    buffers.push(new Uint8Array(p.data));
    return {width:p.width,height:p.height};
  }
  const source={...store(project.source),name:project.source.name};
  const sheets=project.sheets.map(s=>({id:s.id,name:s.name,
    source:s.source ? {...store(s.source),name:s.source.name} : undefined,
    items:s.items.map(({replacement,menu,...b})=>({
    ...b, replacement:replacement ? store(replacement) : undefined,
  }))}));
  const header=new TextEncoder().encode(JSON.stringify({...project,format:"SwissUI/1",source,sheets}));
  const length=new DataView(new ArrayBuffer(4));
  length.setUint32(0,header.length,true);
  const raw=new Blob([length.buffer,header,...buffers]);
  if (raw.size>maximum || header.length>headerMax) throw new Error("Projekt zu gross. Bitte weniger Ersatzbilder oder Pinselstriche verwenden.");
  return new Response(raw.stream().pipeThrough(new CompressionStream("gzip"))).blob();
}

export async function unpackProject(file: Blob): Promise<Project> {
  check(file.size<=maximum+1024*1024);
  const reader=file.stream().pipeThrough(new DecompressionStream("gzip")).getReader();
  const chunks: BlobPart[]=[];
  let size=0;
  while (true) {
    const {done,value}=await reader.read();
    if (done) break;
    size+=value.byteLength;
    if (size>maximum) { await reader.cancel(); throw new Error("Projekt überschreitet 200 MB."); }
    chunks.push(value as BlobPart);
  }
  const raw=new Blob(chunks);
  check(size>=4);
  const n=new DataView(await raw.slice(0,4).arrayBuffer()).getUint32(0,true);
  check(n>0 && n<=headerMax && n+4<=size);
  let offset=n+4;
  const project=JSON.parse(await raw.slice(4,offset).text()) as Project & { format:string };
  check(project.format==="SwissUI/1");
  validate(project);
  async function restore(p: Pixels) {
    check(int(p.width,1,8192) && int(p.height,1,8192) && p.width*p.height<=16777216);
    const end=offset+p.width*p.height*4;
    check(end<=size);
    p.data=new Uint8ClampedArray(await raw.slice(offset,end).arrayBuffer());
    offset=end;
  }
  await restore(project.source);
  project.source.url="";
  const items=project.sheets.flatMap(s=>s.items);
  for (const s of project.sheets) {
    if (s.source) { await restore(s.source); s.source.url=""; }
    for (const b of s.items) if (b.replacement) await restore(b.replacement);
  }
  check(offset===size);
  reserveIds(items);
  return project;
}

export async function readProject(file: Blob) {
  const urls:string[]=[];
  try {
    const project=await unpackProject(file);
    for (const p of [project.source,...project.sheets.flatMap(s=>s.source?[s.source]:[])]) {
      const c=canvas(p.width,p.height);
      c.getContext("2d")!.putImageData(new ImageData(new Uint8ClampedArray(p.data),p.width,p.height),0,0);
      p.url=URL.createObjectURL(await png(c));
      urls.push(p.url);
    }
    return project;
  } catch {
    urls.forEach(url=>URL.revokeObjectURL(url));
    throw new Error("Projekt konnte nicht geöffnet werden. Die Datei ist beschädigt, zu gross oder hat eine andere Version.");
  }
}
