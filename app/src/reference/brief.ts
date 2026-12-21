import { arrange, contrast, inspectLayout, isAsset, isSurface, isText, readable, type Design, type Item } from "./layout.ts";
import { canvas, presets, type Slice } from "./model.ts";

export type Guide = "Struktur" | "Material" | "Komponenten";
export const guides: Guide[] = ["Struktur", "Komponenten", "Material"];

export function guide(design: Design, mode: Guide) {
  const c = canvas(design.width, design.height);
  const ctx = c.getContext("2d")!;
  const material = mode === "Material";
  ctx.fillStyle = material ? design.background : "#111827";
  ctx.fillRect(0, 0, c.width, c.height);
  for (const [i,b] of design.items.entries()) {
    const { x, y, w, h } = b;
    const line = isText(b) ? "#82dab9" : isAsset(b) ? "#bcabff" : "#69bdfc";
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(x,y,w,h,Math.min(b.radius,w/2,h/2));
    ctx.fillStyle = material ? isText(b) && b.kind==="text" ? "transparent" : b.color :
      mode === "Komponenten" ? line+"42" : "#202d43";
    ctx.fill();
    if (!material) {
      ctx.strokeStyle = mode === "Komponenten" ? line : "#9faec5";
      ctx.lineWidth = Math.min(2, w, h);
      ctx.stroke();
    }
    ctx.clip();
    if (material && isAsset(b)) {
      const colors=(b.swatches??[]).filter(c=>contrast(c,design.background)>1.2);
      if (!colors.length) colors.push(b.color);
      colors.forEach((color,index)=>{
        ctx.fillStyle=color;
        ctx.fillRect(x+index*w/colors.length,y,Math.ceil(w/colors.length),h);
      });
      ctx.strokeStyle=readable(design.background)+"66";
      ctx.stroke();
    } else if (material && isText(b)) {
      ctx.fillStyle=b.ink;
      ctx.fillRect(x+w*0.1,y+h*0.39,w*0.8,h*0.22);
    } else if (mode === "Komponenten" && w >= 18 && h >= 12) {
      ctx.font = "bold "+Math.max(10,Math.min(18,Math.round(h*0.48)))+"px system-ui";
      ctx.fillStyle = line;
      const label = (i+1)+" · "+(b.role ?? b.kind);
      ctx.textBaseline="top";
      ctx.fillText(ctx.measureText(label).width < w-6 ? label : String(i+1), x+3, y+3);
    }
    ctx.restore();
  }
  return c;
}

export function tokens(d: Design) {
  function frequent<T>(values: T[]) {
    const counts = new Map<T, number>();
    for (const v of values) counts.set(v, (counts.get(v)??0)+1);
    return [...counts].sort((a,b)=>b[1]-a[1]).map(([value,count])=>({ value, count }));
  }
  return { background:d.background, spacing:d.gap, surfaces:frequent(d.items.filter(isSurface).map(b=>b.color)),
    text:frequent(d.items.filter(isText).map(b=>b.ink)), radius:frequent(d.items.filter(isSurface).map(b=>b.radius)),
    fontSizes:frequent(d.items.filter(isText).map(b=>b.fontSize??16)),
    families:frequent(d.items.filter(isText).map(b=>b.family??"system-ui")),
    gradients:d.items.filter(b=>b.gradient).map(b=>({id:b.id,start:b.color,...b.gradient})),
    outlines:d.items.filter(b=>b.outline).map(b=>({id:b.id,...b.outline})),
    assets:frequent(d.items.filter(isAsset).flatMap(b=>b.swatches?.length ? b.swatches : [b.color])),
    components:[...new Set(d.items.map(b=>b.group).filter(Boolean))].map(group=>({
      group, instances:d.items.filter(b=>b.group===group).map(b=>b.id)
    })) };
}

export function prompt(d:Design, b:Item) {
  const owner = d.items.find(p=>p.id===b.parent);
  const direction = b.locked ? "Eigenständiges Ersatzmotiv ohne fremde Figuren oder Marken. "+(b.description??"") :
    b.description || b.name;
  return [
    "Einzelgrafik für eine Roblox-Oberfläche. "+(b.role??"Motiv")+" · "+direction,
    "Zielfläche "+b.w+" × "+b.h+" px. Ansicht und Proportionen des Einzelmotivs beibehalten.",
    "Referenzfarben "+(b.swatches?.length ? b.swatches.join(", ") : b.color)+". Umgebungsfarbe "+(owner?.color ?? d.background)+".",
    b.role==="background" ? "Randfüllender Hintergrund ohne Bedienelemente." :
      "Transparenter Hintergrund. Motiv vollständig sichtbar, mittig, klare Silhouette, auch in kleiner Darstellung erkennbar.",
    "Keine Texte, Logos, Zusatzsymbole, Rahmen oder zusätzlichen Glanzsterne. Keine fremden Figuren übernehmen.",
    "Position und Beschriftung werden separat im Layout gesetzt."
  ].join("\n");
}

export function specification(d:Design) {
  return [
    "Vorlage "+d.width+" × "+d.height+" px. Koordinaten relativ zu links oben in Originalpixeln.",
    "Die Strukturansicht gibt die Positionen vor. Die Materialansicht zeigt Farben und Formen ohne Schrift.",
    "Texte separat und editierbar lassen. Keine weiteren Elemente erfinden. Einzelmotive anhand ihrer Bildaufträge erstellen.",
    "Hintergrund "+d.background+". Abstand im responsiven Layout "+d.gap+" px.",
    ...d.items.map((b,i)=>[i+1,b.id,b.role??b.kind,JSON.stringify(b.name),
      "Eltern "+(b.parent??b.section??"Bild"),"x/y "+b.x+"/"+b.y,"Grösse "+b.w+"×"+b.h,
      isText(b)?"Schrift "+(b.fontSize??16)+" px "+b.ink:"Farbe "+b.color,
      "Radius "+b.radius,"Gruppe "+(b.group||"–")].join(" · "))
  ].join("\n");
}

export function audit(d:Design) {
  return presets.map(({name,w,h})=>{
    const plan = arrange(d,w,h);
    return {name,w,h,scroll:plan.height>h,issues:inspectLayout(plan,d.background)};
  });
}

// Änderungen nur übernehmen, wenn die Anzahl der Warnungen über alle Geräte sinkt.
export function repair(d:Design, parts:Slice[]) {
  const count = (design: Design)=>audit(design).reduce((sum,v)=>sum+v.issues.length,0);
  const baseline=audit(d);
  const before=baseline.reduce((n,s)=>n+s.issues.length,0);
  let best=before, items=parts, gap=d.gap;
  const changed = parts.map(b=>{
    if (!isText(b)) return b;
    const surface=b.kind==="label"?b:parts.find(p=>p.id===b.parent);
    const bg=surface?.color??d.background;
    const problem = inspectLayout({height:d.height,items:[b]},bg);
    const ratio=(c:string)=>Math.min(contrast(c,bg),contrast(c,surface?.gradient?.end??bg));
    const ink=[b.ink,readable(bg),"#000000","#ffffff"].sort((a,b)=>ratio(b)-ratio(a))[0];
    return { ...b, ink:ratio(b.ink)<4.5?ink:b.ink,
      fontSize:problem.some(v=>v.message.includes("abgeschnitten")) ?
        Math.max(12,Math.min(b.fontSize??16,b.h,Math.floor(1.8*b.w/Math.max(1,b.name.length)))) : b.fontSize };
  });
  for (const g of [...new Set([Math.max(8,gap),12,16])]) {
    const plan={...d,adaptive:true,gap:g,items:changed};
    const next=count(plan);
    if (next<best && audit(plan).every((v,i)=>v.issues.length<=baseline[i].issues.length)) {
      best=next;items=changed;gap=g;
    }
  }
  return {items,before,best,gap};
}

export function compareViews(left:Item[], right:Item[]) {
  function unique(list:Item[], b:Item, key:"ref"|"name") {
    const value=b[key]?.trim().toLowerCase();
    if (!value || (key==="name" && /^(element|karte|fläche|icon) \d+$/.test(value))) return;
    const hits=list.filter(a=>a.kind===b.kind && a[key]?.trim().toLowerCase()===value);
    return hits.length===1 ? hits[0] : undefined;
  }
  const used = new Set<string>();
  return left.flatMap(a=>{
    const b=(unique(left,a,"ref") && unique(right,a,"ref")) ||
      (unique(left,a,"name") && unique(right,a,"name"));
    if (!b || used.has(b.id) || (a.ref && b.ref && a.ref!==b.ref)) return [];
    used.add(b.id);
    return [{ id:a.id, name:a.name, first:[a.x,a.y,a.w,a.h], second:[b.x,b.y,b.w,b.h],
      sameStyle:a.color===b.color && a.radius===b.radius && a.ink===b.ink }];
  });
}
