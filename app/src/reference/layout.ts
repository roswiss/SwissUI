// Diese Datei wird auch der exportierten React-Komponente beigelegt.
export type Box = { x: number; y: number; w: number; h: number };
export type Stack = { axis:"x"|"y"; pad:number; gap:number; align:"start"|"center"|"end"|"stretch" };
export type Item = Box & {
  stack?: Stack;
  hollow?: boolean;
  align?: "left"|"center"|"right";
  opacity?: number;
  id: string;
  menu?: string;
  link?: string;
  name: string;
  kind: "image" | "button" | "text" | "label" | "panel" | "action";
  parent?: string;
  section?: string;
  role?: string;
  origin?: "ocr" | "scene" | "shape" | "manual";
  description?: string;
  swatches?: string[];
  gradient?: {end:string; axis:"x"|"y"};
  outline?: {color:string; width:number};
  weight?: 400|600|800;
  family?: "system-ui"|"Arial"|"Georgia";
  fontSize?: number;
  locked?: boolean;
  tentative?: boolean;
  ref?: string;
  pattern?: string;
  color: string;
  ink: string;
  radius: number;
  group: number;
};
export type Design = {
  width: number;
  height: number;
  background: string;
  adaptive: boolean;
  rest?: boolean;
  gap: number;
  items: Item[];
  menus?: Menu[];
};

export type Menu = { id: string; name: string; frame?: {width:number; height:number} };
export function restKey(id:string) { return id==="main" ? "rest" : "rest-"+id; }
export const home: Menu = { id: "main", name: "Hauptmenü" };
export const historyLimit = 16;
export const menuOf = (b: Item) => b.menu ?? home.id;

export function page(design: Design, id: string): Design {
  const { menus, items, ...options } = design;
  const frame = menus?.find(m=>m.id===id)?.frame;
  return { ...options, width:frame?.width ?? design.width, height:frame?.height ?? design.height,
    rest: (id === home.id || !!frame) && design.rest, items: items.filter(b => menuOf(b) === id) };
}

// Start bleibt auch bei zyklischen Verknüpfungen immer erreichbar.
export function navigate(path: string[], target: string) {
  if (target === home.id) return [home.id];
  if (target === "back") return path.length > 1 ? path.slice(0, -1) : path;
  if (target === path.at(-1)) return path;
  return [home.id, ...path.slice(1).slice(1-historyLimit), target];
}

export function validateMenus(design: Design) {
  const menus = design.menus ?? [home];
  if (!Array.isArray(menus) || menus[0]?.id !== home.id || menus.length > 32 ||
      menus.some(m => !m || typeof m.id !== "string" || !/^(main|menu-[0-9]{1,8})$/.test(m.id) ||
        typeof m.name !== "string" || !m.name.trim() || m.name.length > 64 || /[\x00-\x1f]/.test(m.name)) ||
      new Set(menus.map(m => m.id)).size !== menus.length) throw new Error("Ungültige Menüliste.");
  const ids = new Set(menus.map(m => m.id));
  for (const m of menus) {
    if (m.frame!==undefined && (m.id===home.id || !m.frame ||
        ![m.frame.width,m.frame.height].every(v=>Number.isInteger(v) && v>0 && v<=8192) ||
        m.frame.width*m.frame.height>16777216)) throw new Error("Ungültige Menügrösse.");
  }
  validateTree(design.items);
  for (const b of design.items) {
    if (!ids.has(menuOf(b)) || (b.parent && !design.items.some(p => p.id === b.parent && menuOf(p) === menuOf(b))))
      throw new Error("Ein Element gehört zum falschen Menü.");
    if (b.link !== undefined && (!interactive(b) || (b.link !== "back" && !ids.has(b.link)) ||
      b.link === menuOf(b) || (b.link === "back" && menuOf(b) === home.id))) throw new Error("Ungültiges Klickziel.");
  }
}

export function interactive(item: Item) {
  return item.kind === "button" || item.kind === "label" || item.kind === "action";
}

export const isAsset = (b: Item) => b.kind === "image" || b.kind === "button";
export const isSurface = (b: Item) => (b.kind === "panel" && !b.hollow) || b.kind === "action" || b.kind === "label";
export const isText = (b: Item) => b.kind === "text" || b.kind === "label";

export function validateTree(items: Item[]) {
  const byId = new Map(items.map(b => [b.id, b]));
  if (byId.size !== items.length) throw new Error("Doppelte Element-ID.");
  for (const item of items) {
    let node = item;
    const seen = new Set([node.id]);
    while (node.parent) {
      const parent = byId.get(node.parent);
      if (!parent || seen.has(parent.id)) throw new Error("Ungültige Elternbeziehung.");
      seen.add(parent.id);
      node = parent;
    }
  }
}

export function contrast(a: string, b: string) {
  const y = (c: string) => [0.2126, 0.7152, 0.0722].reduce((sum, weight, i) => {
    const v = parseInt(c.slice(1 + i * 2, 3 + i * 2), 16) / 255;
    return sum + weight * (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  }, 0);
  const x = y(a), z = y(b);
  return (Math.max(x, z) + 0.05) / (Math.min(x, z) + 0.05);
}

export function readable(bg: string) {
  return contrast(bg, "#ffffff") >= 4.5 ? "#ffffff" : "#000000";
}

// Zeilen anhand vertikaler Überdeckung erkennen, auch bei leicht versetzten Karten.
export function rowsOf<T extends Box>(items: T[]) {
  const rows: T[][] = [];
  for (const box of [...items].sort((a, b) => a.y - b.y || a.x - b.x)) {
    const row = rows.find(([b]) =>
      Math.min(b.y + b.h, box.y + box.h) - Math.max(b.y, box.y) >= 0.6 * Math.min(b.h, box.h));
    if (row) row.push(box);
    else rows.push([box]);
  }
  return rows.map(row => row.sort((a, b) => a.x - b.x));
}

// Bei wiederholten Karten die Bereiche unabhängig umbrechen. Breite Geräte
// erhalten eine eigene Spalte für das Raster, schmale Geräte eine Scrollfläche.
function collection(d:Design,width:number,height:number) {
  const roots=d.items.filter(b=>!b.parent);
  const cards=roots.filter(b=>b.role==="Karte");
  if(cards.length<4 || !cards.some(c=>d.items.some(b=>b.parent===c.id))) return;
  const margin=width<600?14:24, gap=Math.max(8,d.gap);
  const space=Math.max(1,width-2*margin), wide=space>=690;
  const left=wide?Math.min(440,Math.round(space*.4)):space;
  const right=wide?space-left-gap:space;
  const items:Item[]=[];
  const place=(b:Item,x:number,y:number,w:number,h:number)=>items.push({...b,x,y,w:Math.max(1,w),h:Math.max(1,h)});
  const header=roots.filter(b=>b.role==="Filter"||b.role==="Suchfeld"||b.name.toLowerCase()==="x");
  let y=margin;
  if(header.length){
    let x=margin;
    const field=header.find(b=>b.role==="Suchfeld");
    const count=header.length-(field?1:0);
    for(const b of header.sort((a,b)=>a.x-b.x)){
      const w=b===field?Math.max(60,space-count*(48+gap)):48;
      if(x+w>width-margin && x>margin){x=margin;y+=48+gap;}
      place(b,x,y,w,48);x+=w+gap;
    }
    y+=48+gap;
  }
  const top=y;
  const hero=roots.filter(b=>b.role==="Motiv"||b.role==="figure");
  const tooltip=roots.filter(b=>b.role==="Tooltip");
  const other=roots.filter(b=>![...header,...cards,...hero,...tooltip].includes(b));
  const buttons=other.filter(b=>interactive(b));
  const lines=other.filter(b=>!interactive(b));
  const rows=rowsOf(lines).sort((a,b)=>Math.min(...a.map(v=>v.y))-Math.min(...b.map(v=>v.y)));
  const grid=(start:number)=>{
    const n=Math.min(cards.length,Math.max(1,Math.floor((right+gap)/(128+gap))));
    const w=Math.min(176,Math.floor((right-(n-1)*gap)/n));
    const x=(wide?margin+left+gap:margin)+(right-n*w-(n-1)*gap)/2;
    cards.sort((a,b)=>Math.abs(a.y-b.y)<Math.min(a.h,b.h)*.35?a.x-b.x:a.y-b.y)
      .forEach((b,i)=>place(b,x+i%n*(w+gap),start+Math.floor(i/n)*(w+gap),w,w));
    return start+Math.ceil(cards.length/n)*(w+gap);
  };
  for(const row of rows){
    const fixed=row.length===1 && isSurface(row[0]);
    const widths=row.map(b=>isText(b)?Math.max(26,Math.min(b.w,b.name.length*(b.fontSize??16)*.87+12)):b.w);
    const total=widths.reduce((a,b)=>a+b,0);
    const scale=Math.min(1,Math.max(.25,(left-(row.length-1)*gap)/total));
    let x=margin;
    const h=fixed?Math.max(3,Math.min(62,Math.round(row[0].h*Math.min(1,left/row[0].w)))):36;
    for(const [i,b] of row.entries()){
      const w=fixed?left:Math.min(left,Math.max(isText(b)?Math.min(100,b.name.length*8+8):2,widths[i]*scale));
      if(x+w>margin+left+1 && x>margin){x=margin;y+=h+gap;}
      place(b,x,y,w,h);x+=w+gap;
    }
    y+=h+gap;
  }
  for(const b of hero){
    const h=Math.min(260,left*.67),w=Math.min(left,h*b.w/b.h);
    place(b,margin+(left-w)/2,y,w,h);y+=h+gap;
  }
  for(const b of buttons.sort((a,b)=>a.y-b.y)){
    place(b,margin,y,left,52);y+=52+gap;
  }
  let end=grid(wide?top:y);
  for(const b of tooltip){
    const w=Math.min(460,right),h=w*b.h/b.w;
    place(b,(wide?margin+left+gap:margin)+(right-w)/2,end,w,h);end+=h+gap;
  }
  const content=Math.max(y,end)+margin-gap;
  const offset=Math.max(0,(height-content)/2);
  return {height:Math.max(height,content),items:items.map(b=>({...b,y:b.y+offset}))};
}

// Absolut positionierte Kinder bleiben auch im React-Export und im
// Roblox-Renderer in derselben Reihenfolge. Erst bei Platzmangel verkleinern.
export function stackBoxes(frame:Box, children:Box[], stack:Stack):Box[] {
  if (!children.length) return [];
  const horizontal=stack.axis==="x", n=children.length;
  const length=horizontal?frame.w:frame.h, cross=horizontal?frame.h:frame.w;
  const pad=Math.min(stack.pad,Math.max(0,Math.floor((Math.min(length-n+1,cross)-1)/2)));
  const gap=Math.min(stack.gap,Math.max(0,Math.floor((length-2*pad-n)/Math.max(1,n-1))));
  const room=Math.max(1,length-2*pad-(n-1)*gap);
  const total=children.reduce((sum,c)=>sum+(horizontal?c.w:c.h),0);
  const scale=Math.min(1,room/total);
  let pos=pad;
  return children.map((child,i)=>{
    const size=Math.max(1,Math.min(length-pos-pad-(n-1-i)*(gap+1),
      Math.round((horizontal?child.w:child.h)*scale)));
    const breadth=Math.max(1,cross-2*pad);
    const span=stack.align==="stretch"?breadth:Math.min(horizontal?child.h:child.w,breadth);
    const shift=stack.align==="center"?Math.round((breadth-span)/2):stack.align==="end"?breadth-span:0;
    const at=Math.min(length-size,pos);
    pos+=size+gap;
    return horizontal?{x:frame.x+at,y:frame.y+pad+shift,w:size,h:span}:
      {x:frame.x+pad+shift,y:frame.y+at,w:span,h:size};
  });
}

export function arrange(design: Design, width: number, height: number) {
  if (!design.items.some(b => b.parent)) return flow(design, width, height);
  validateTree(design.items);
  const roots = design.items.filter(b => !b.parent);
  if (!design.adaptive) {
    const items:Item[]=[];
    function add(b:Item) {
      items.push(b);
      design.items.filter(s=>s.parent===b.id).forEach(add);
    }
    roots.forEach(add);
    return flow({...design,items},width,height);
  }
  const plan = collection(design,width,height)??flow({ ...design, items: roots }, width, height);
  const placed: Item[] = [];
  function place(b: Item) {
    const orig = design.items.find(s => s.id === b.id)!;
    if(isText(b)){
      const units=Array.from(b.name).reduce((s,c)=>s+(/[MWmw@]/.test(c) ? 1.04 : /[iltI., /]/.test(c) ? .42 : .76),.16);
      const fontSize=Math.max(8,Math.floor(Math.min(b.fontSize??16,b.h*.81,b.w/Math.max(1,units))));
      b={...b,fontSize};
    }
    placed.push(b);
    const children=design.items.filter(s => s.parent === b.id);
    if(b.stack){
      const cells=stackBoxes(b,children,b.stack);
      children.forEach((child,i)=>place({...child,...cells[i]}));
      return;
    }
    for (const c of children) {
      const min = interactive(c) ? 48 : 1;
      const label=b.role==="Karte"&&c.role==="Name";
      const badge=b.role==="Karte"&&c.role==="Abzeichen";
      const portrait=b.role==="Karte"&&c.role==="Porträt";
      const field=b.role==="Suchfeld"&&isText(c);
      const w = Math.min(b.w,field?Math.max(30,b.w*.76):badge?b.w*.59:Math.max(min,c.w*b.w/orig.w));
      const h = Math.min(b.h,portrait?b.h*.61:badge?b.h*.18:Math.max(min,c.h*b.h/orig.h));
      const x = b.x+(badge?(b.w-w)/2:Math.min(b.w-w,Math.max(0,(c.x-orig.x)*b.w/orig.w)));
      const y = b.y+(label?b.h*.61:badge?b.h*.81:Math.min(b.h-h,Math.max(0,(c.y-orig.y)*b.h/orig.h)));
      place({ ...c, x, y, w, h });
    }
  }
  plan.items.forEach(place);
  return { ...plan, items: placed };
}

function flow(design: Design, width: number, height: number): { height: number; items: Item[] } {
  const { items, adaptive, gap } = design;
  if (!adaptive) {
    const s = Math.min(width / design.width, height / design.height);
    const left = (width - design.width * s) / 2, top = (height - design.height * s) / 2;
    return { height, items: items.map(b => ({ ...b, x: left + b.x * s, y: top + b.y * s, w: b.w * s, h: b.h * s,
      radius:Math.round(b.radius*s), ...(isText(b) && s!==1 ? {fontSize:Math.max(1,Math.round((b.fontSize??16)*s))} : {}) })) };
  }
  // Ein einzelnes grosses Motiv und seine Navigation in zwei Spalten
  // aufteilen. Beide Spalten bleiben auch bei langen Beschriftungen scrollbar.
  if (width >= 640 && items.some(b=>b.link)) {
    const media = items.filter(b=>!interactive(b) && !isText(b));
    if (media.length===1 && media[0].w>=160 && media[0].h>=150) {
      const column = Math.min(432,Math.floor((width-Math.max(8,gap))/2));
      const left = flow({...design,items:media},column,1);
      const right = flow({...design,items:items.filter(b=>b!==media[0])},column,1);
      const total = Math.max(height,left.height,right.height);
      const place = (side:typeof left,x:number)=>side.items.map(b=>({...b,
        x:b.x+x,y:b.y+(total-side.height)/2}));
      return {height:total,items:[
        ...place(left,(width-Math.max(8,gap))/2-column),
        ...place(right,(width+Math.max(8,gap))/2),
      ]};
    }
  }
  const margin = Math.min(width * 0.08, width < 600 ? 16 : 28);
  const available = width - 2 * margin;
  const placed: Item[] = [];
  let y = margin;
  // Breite vor dem Umbruch begrenzen. Touch-Flächen bleiben mindestens 48 px hoch.
  const headings = items.filter(b => b.kind === "text" && b.w >= design.width * 0.45);
  const rows = rowsOf(items.filter(b => !headings.includes(b))).concat(headings.map(b => [b]));
  rows.sort((a, b) => Math.min(...a.map(s => s.y)) - Math.min(...b.map(s => s.y)));
  for (let index = 0; index < rows.length; index++) {
    const row = rows[index];
    // Aufeinanderfolgende Reihen von Icons als gemeinsames Raster behandeln.
    const iconRow = (line: Item[]) => line.length >= 2 && line.every(b =>
      (isAsset(b) || b.role === "Karte") && b.w / b.h >= 0.65 && b.w / b.h <= 1.85 &&
      Math.abs(b.w - row[0].w) < row[0].w * 0.4);
    if (iconRow(row) && rows[index + 1] && iconRow(rows[index + 1])) {
      const cells = [...row];
      let columns = row.length;
      while (rows[index + 1] && iconRow(rows[index + 1])) {
        const next = rows[++index];
        cells.push(...next);
        columns = Math.max(columns, next.length);
      }
      const max = Math.max(48, ...cells.map(b => Math.max(b.w, b.h)));
      const min = Math.max(48, Math.min(100, max * 0.63));
      columns = Math.max(1, Math.min(columns, Math.floor((available + gap) / (min + gap))));
      const side = Math.min(max, Math.floor((available + gap) / columns) - gap);
      for (let i = 0; i < cells.length; i += columns) {
        const line = cells.slice(i, i + columns);
        let x = (width - line.length * side - (line.length - 1) * gap) / 2;
        for (const cell of line) {
          placed.push({ ...cell, x, y, w: side, h: side });
          x += side + gap;
        }
        y += side + gap;
      }
      continue;
    }
    const natural = row.reduce((sum, b) => sum + b.w, 0);
    const scale = Math.min(1, Math.max(0.62, (available - (row.length - 1) * gap) / natural));
    let line: Item[] = [], used = 0;
    const flush = () => {
      if (!line.length) return;
      const tallest = Math.max(...line.map(b => b.h));
      let x = (width - used) / 2;
      for (const b of line) {
        placed.push({ ...b, x, y: y + (tallest - b.h) / 2 });
        x += b.w + gap;
      }
      y += tallest + gap;
      line = [];
      used = 0;
    };
    for (const b of row) {
      const liveText = b.kind === "text" || b.kind === "label";
      const min = interactive(b) ? 48 : 1;
      const w = Math.min(available, Math.max(min, Math.round(b.w * scale), liveText ? Math.min(260, b.name.length * 9 + 24) : 0));
      const lines = Math.ceil(b.name.length / Math.max(1, Math.floor((w - 16) / 9)));
      const h = Math.max(min, Math.round(b.h * Math.min(1, w / b.w)), liveText ? lines * 20 + 12 : 0);
      if (used && used + gap + w > available) flush();
      used += (used ? gap : 0) + w;
      line.push({ ...b, w, h });
    }
    flush();
  }
  const content = y - gap + margin;
  const offset = Math.max(0, (height - content) / 2);
  return { height: Math.max(height, content), items: placed.map(b => ({ ...b, y: b.y + offset })) };
}

export function backgroundBox(design: Design, width: number, height: number) {
  const s = Math.min(width / design.width, height / design.height);
  const w = design.width * s, h = design.height * s;
  return { x: (width - w) / 2, y: (height - h) / 2, w, h };
}

export function inspectLayout(layout: ReturnType<typeof arrange>, background: string) {
  const issues: { id: string; message: string }[] = [];
  for (const [i, b] of layout.items.entries()) {
    const report = (message: string) => issues.push({ id: b.id, message });
    if (interactive(b) && Math.min(b.w, b.h) < 44) report("Touch-Fläche unter 44 px");
    if (b.kind === "label" || b.kind === "text") {
      const surface = b.kind==="label"?b:layout.items.find(s => s.id === b.parent);
      const ratio = Math.min(contrast(b.ink,surface?.color??background),
        surface?.gradient?contrast(b.ink,surface.gradient.end):Infinity);
      if (ratio < 4.5) report("Textkontrast " + ratio.toFixed(1) + "∶1");
      const font = b.fontSize ?? 16;
      if (b.h < font || b.w < font * 0.5 * b.name.length / Math.max(1, Math.floor(b.h / (font * 1.2)))) report("Text könnte abgeschnitten werden");
    }
    if (interactive(b) && layout.items.slice(0, i).some(a => interactive(a) &&
      Math.max(a.x - b.x - b.w, b.x - a.x - a.w, a.y - b.y - b.h, b.y - a.y - a.h) < 7.99))
      report("Weniger als 8 px Abstand zwischen Tasten");
  }
  return issues;
}
