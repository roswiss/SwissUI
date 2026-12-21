import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Design } from "./layout";
import { Mockup } from "./Mockup";

const { design, images }: { design: Design; images: Record<string,string> } =
  JSON.parse(document.getElementById("data")!.textContent!);

function Player() {
  const [hint,setHint]=useState("");
  useEffect(()=>{
    if (!hint) return;
    const timer=window.setTimeout(()=>setHint(""),1600);
    return ()=>window.clearTimeout(timer);
  },[hint]);
  return <div className={design.adaptive ? "sui-safe" : undefined}
    style={{height:"100%",background:design.background}}>
    <Mockup design={design} images={images} onAction={id=>{
      const item=design.items.find(b=>b.id===id);
      setHint(item && !item.link ? "Aktion · "+item.name : "");
    }}/>
    <output style={{position:"fixed",bottom:"8%",left:"50%",transform:"translateX(-50%)",
      pointerEvents:"none",font:"600 15px system-ui",borderRadius:12,padding:hint?"12px 20px":0,
      background:"#121621",color:"#fff"}}>{hint}</output>
  </div>;
}
createRoot(document.querySelector("main")!).render(<Player/>);
