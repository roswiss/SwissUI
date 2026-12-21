import { backdrop, detect, defaults } from "./detect.ts";
import { home, interactive, validateTree, type Design, type Menu } from "./layout.ts";
import { slice, type Slice, type Source } from "./model.ts";
import { bound, clean, cut, type Pixels } from "./pixels.ts";
import { templates } from "./scene.ts";

export type Sheet = Pick<Menu,"id"|"name"> & { items: Slice[]; source?: Source };
export type Workspace = { sheets: Sheet[]; current: string };
export type Project = Workspace & {
  source: Source; background: string; adaptive: boolean; rest: boolean; gap: number; device: number; colors: string[];
};

export function visibleLayers<T extends Slice>(items:T[]) {
  validateTree(items);
  const hidden=new Set(items.filter(b=>b.hidden).map(b=>b.id));
  for(const id of hidden)for(const b of items)if(b.parent===id)hidden.add(b.id);
  return items.filter(b=>!hidden.has(b.id));
}

export function combine(project: Project) {
  const {source, sheets, background, adaptive, rest, gap} = project;
  const parts = sheets.flatMap(s=>templates(s.items).map(b=>({...b, menu:s.id})));
  const design: Design = {
    width:source.width,height:source.height,background,adaptive,rest:rest && !adaptive,gap,
    menus:sheets.map(({id,name,source:p})=>({id,name,...(p && {frame:{width:p.width,height:p.height}})})),
    items:visibleLayers(parts).map(({mask,replacement,placement,pinned,hidden,overlay,...b})=>({
      ...b,...(placement && {x:placement.x,y:placement.y,w:placement.w,h:placement.h}),name:b.name.trim() || b.id
    })),
  };
  const sources=new Map(sheets.map(s=>[s.id,s.source ?? source]));
  return {parts,design,sources};
}

export function linkChange(b: Slice, link: string): Partial<Slice> {
  if (!link) return {link:undefined};
  const kind = interactive(b) ? b.kind : b.kind==="text" ? "label" : b.kind==="panel" ? "action" : "button";
  return {link, kind};
}

export function addControl(p: Pixels, items: Slice[], name: string, link?: string): Slice {
  const h = Math.min(56, Math.max(1,Math.floor(p.height*.11)));
  const w = Math.min(340, Math.max(1,Math.floor(p.width*.8)));
  const y = Math.max(16,...items.map(b=>b.y+b.h+12));
  const box = bound({x:(p.width-w)/2,y:Math.min(p.height-h,y),w,h},p);
  return {...slice(p,box), name, kind:"label", link, color:link==="back"?"#313453":"#5445cb",
    ink:"#ffffff", radius:14, fontSize:16, origin:"manual"};
}

export function submenu(p: Pixels, workspace: Workspace, active: Slice, title: string): Workspace {
  let n = 1;
  while (workspace.sheets.some(s=>s.id==="menu-"+n)) n++;
  const id = "menu-"+n;
  const name = title.trim().slice(0,64) || "Menü "+n;
  const heading: Slice = {...addControl(p,[],name),kind:"text",fontSize:24,weight:800};
  const back = addControl(p,[heading],"Zurück","back");
  const sheets = workspace.sheets.map(s=>s.id!==workspace.current ? s : {...s,
    items:s.items.map(b=>b.id===active.id ? {...b,name:b.name==="Neue Taste"?name:b.name,...linkChange(b,id)} : b)});
  return {current:id,sheets:[...sheets,{id,name,items:[heading,back]}]};
}

export function withoutMenu(workspace: Workspace, id: string): Workspace {
  if (id===home.id) throw new Error("Das Hauptmenü bleibt erhalten.");
  return {current:home.id,sheets:workspace.sheets.filter(s=>s.id!==id).map(s=>({...s,
    items:s.items.map(b=>b.link===id ? {...b,link:undefined} : b)}))};
}

// Kürzester Weg aus dem Startmenü, auch bei gemeinsam genutzten Unterseiten.
export function routes(sheets: Sheet[]) {
  const paths = new Map<string,string[]>([[home.id,[home.id]]]);
  for (const [id,path] of paths) {
    for (const b of visibleLayers(sheets.find(s=>s.id===id)?.items ?? [])) {
      if (b.link && b.link!=="back" && !paths.has(b.link)) paths.set(b.link,[...path,b.link]);
    }
  }
  return paths;
}

export function example(source: Source): Project {
  const key = backdrop(source);
  const boxes = detect(source, defaults, key);
  if (boxes.length < 15) throw new Error("Die Beispielmotive konnten nicht geladen werden.");
  const colors = ["#101126","#252753","#5642cf","#a79aff","#6cf4d1","#ffce74"];
  function build(id: string, name: string, overline: string, icon: number, sub: string, description: string,
    actions: [string,string][]): Sheet {
    const items: Slice[] = [];
    function add(kind: Slice["kind"], name: string, y: number, h: number, extra: Partial<Slice> = {}) {
      const b: Slice = {...slice(source,{x:310,y,w:340,h}),kind,name,radius:16,ink:"#fafaff",color:"#262846",
        origin:"manual",weight:800,...extra};
      items.push(b);
      return b;
    }
    add("text",overline,15,32,{ink:"#86f5da",fontSize:13});
    add("text",name,60,52,{fontSize:32});
    const card = add("panel",sub,132,276,{color:"#3d367f",gradient:{end:"#211e45",axis:"y"},
      outline:{color:"#574e98",width:2},radius:28});
    const raw = boxes[icon];
    const box = bound({x:raw.x-4,y:raw.y-4,w:raw.w+8,h:raw.h+8},source);
    add("image",sub,158,130,{parent:card.id,x:415,w:130,replacement:{width:box.w,height:box.h,
      data:cut(source,box,{...clean,key,soft:0,tolerance:16})}});
    add("text",sub,306,36,{parent:card.id,fontSize:22});
    add("text",description,349,28,{parent:card.id,fontSize:14,ink:"#d1cffa",weight:600});
    actions.forEach(([label,link],i)=>add("label",label,435+i*76,60,{link,fontSize:17,
      ...(i===0 ? {color:"#81f4d6",gradient:{axis:"x",end:"#4de2cf"},ink:"#101733"} :
        {outline:{color:"#42466d",width:1}})}));
    return {id,name,items};
  }
  return {source, colors, current:home.id, background:colors[0],adaptive:true,rest:false,gap:14,device:0,
    sheets:[
      build(home.id,"Abenteuer","WELT  01     /     MORGENROT",13,"Goldene Liga","Stufe 24   ·   1 280 Punkte",
        [["Inventar öffnen","menu-1"],["Direkt zum Kristall","menu-2"]]),
      build("menu-1","Inventar","SAMMLUNG     /     08 VON 24",1,"Dein Rucksack","1 epischer Gegenstand gefunden",
        [["Kristall ansehen","menu-2"],["Zurück","back"]]),
      build("menu-2","Sternkristall","GEGENSTAND     /     EPISCH",12,"Flügel aus Licht","+ 15 % Tempo   ·   Stufe 3",
        [["Zurück","back"],["Zum Hauptmenü",home.id]]),
    ]};
}
