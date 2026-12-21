import { useEffect, useState } from "react";
import { collect, instantiate, storage, type Component } from "./library";
import { limit } from "./detect";
import type { Slice, Source } from "./model";

export function Library({source,parts,active,add}:{
  source:Source;parts:Slice[];active?:Slice;add:(items:Slice[])=>void;
}){
  const [list,set]=useState<Component[]>([]);
  const [notice,inform]=useState("");
  useEffect(()=>{storage("list").then(set).catch(e=>inform(e.message));},[]);
  async function execute(action:"save"|"remove"|"use",item?:Component){
    try{
      if(action==="use" && item){
        if(parts.length+item.items.length>limit)throw new Error("Mehr als 120 Elemente.");
        const copy=instantiate(source,item,(active?.x??0)+12,(active?.y??0)+12);
        if([...parts,...copy].reduce((n,b)=>n+b.w*b.h,0)>33554432)throw new Error("Ausschnitte zu gross.");
        add(copy); inform("Kopie eingefügt. Im Zuschnitt positionieren.");
      }else if(action==="save" && active){
        set(await storage("save",collect(source,parts,active)));
        inform("Lokal gespeichert.");
      }else if(action==="remove" && item && confirm("«"+item.name+"» aus der Bibliothek löschen?")){
        set(await storage("remove",item));inform("");
      }
    }catch(e){inform((e as Error).message);}
  }
  return <section>
    <strong>Component library</strong>
    <small>Speichert die Auswahl mit Unterelementen und deren Grafiken in diesem Browser. Bildausschnitte können persönliche Daten enthalten.</small>
    <button disabled={!active||active.locked} onClick={()=>execute("save")}>Save selection</button>
    {notice && <small role="status">{notice}</small>}
    {list.map(v=><div key={v.id} className="rs-tools">
      <button onClick={()=>execute("use",v)}>＋ {v.name} ({v.items.length})</button>
      <button aria-label={v.name+" löschen"} onClick={()=>execute("remove",v)}>×</button>
    </div>)}
  </section>;
}
