import { isAsset, validateTree } from "./layout.ts";
import { slice, type Slice } from "./model.ts";
import { clean, cut, type Pixels } from "./pixels.ts";

export type Component={id:string;name:string;items:Slice[]};

export function collect(p:Pixels, parts:Slice[], active:Slice):Component {
  validateTree(parts);
  const items:Slice[]=[];
  function include(b:Slice){
    if(b.locked) throw new Error("Geschützte Platzhalter lassen sich nicht als Grafik speichern.");
    const replacement=isAsset(b)? b.replacement??{data:cut(p,b,b.mask),width:b.w,height:b.h}:undefined;
    items.push({...b,menu:undefined,link:undefined,mask:clean,replacement,parent:b===active?undefined:b.parent,
      ref:undefined,section:undefined,group:0,origin:"manual"});
    parts.filter(c=>c.parent===b.id).forEach(include);
  }
  include(active);
  return {id:crypto.randomUUID(),name:active.name||"Komponente",items};
}

export function instantiate(p:Pixels, component:Component,x:number,y:number) {
  validateTree(component.items);
  const left=Math.min(...component.items.map(b=>b.x));
  const top=Math.min(...component.items.map(b=>b.y));
  const w=Math.max(...component.items.map(b=>b.x+b.w))-left;
  const h=Math.max(...component.items.map(b=>b.y+b.h))-top;
  const scale=Math.min(1,p.width/w,p.height/h);
  const l=Math.max(0,Math.min(x,p.width-Math.round(w*scale)));
  const t=Math.max(0,Math.min(y,p.height-Math.round(h*scale)));
  const ids=new Map<string,string>();
  const items=component.items.map(b=>{
    const x=Math.min(p.width-1,l+Math.round((b.x-left)*scale));
    const y=Math.min(p.height-1,t+Math.round((b.y-top)*scale));
    const box={x,y,w:Math.max(1,Math.min(p.width-x,Math.round(b.w*scale))),
      h:Math.max(1,Math.min(p.height-y,Math.round(b.h*scale)))};
    const id=slice(p,box).id;
    ids.set(b.id,id);
    return {...b,...box,id,radius:Math.round(b.radius*scale),
      fontSize:b.fontSize?Math.max(8,Math.round(b.fontSize*scale)):undefined};
  });
  for(const b of items)if(b.parent)b.parent=ids.get(b.parent);
  validateTree(items);
  return items;
}

export function storage(action:"list"|"save"|"remove",target?:Component) {
  return new Promise<Component[]>((resolve,reject)=>{
    const db=indexedDB.open("swissui-components",1);
    db.onupgradeneeded=()=>db.result.createObjectStore("parts",{keyPath:"id"});
    db.onerror=()=>reject(new Error("Lokaler Speicher ist nicht verfügbar."));
    db.onsuccess=()=>{
      const tx=db.result.transaction("parts",action==="list"?"readonly":"readwrite");
      const store=tx.objectStore("parts");
      if(action==="save" && target)store.put(target);
      if(action==="remove" && target)store.delete(target.id);
      const req=store.getAll();
      tx.oncomplete=()=>{db.result.close();resolve(req.result);};
      tx.onabort=()=>{db.result.close();reject(new Error("Bibliothek konnte nicht aktualisiert werden. Speicher prüfen."));};
    };
  });
}
