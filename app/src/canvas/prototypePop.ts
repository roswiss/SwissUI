import type {RuiDoc} from "../lib/rui";
import type {Frame} from "./model";

// Nur Buttons mit PrototypePop. Die Vorschau nutzt die UIScale-Regeln
// direkt auf den gerenderten Ebenen, ohne bei jeder Mausbewegung das
// gesamte Dokument mit mehreren hundert Ebenen neu zu zeichnen.
type Rule={selector:string;properties?:{Scale?:number}};
export class PrototypePop {
  private host?:HTMLElement;
  private frames=new Map<string,Frame>();
  private hoverScale=1;
  private pressScale=1;
  private hovered="";
  private pressed="";
  private released="";
  bind(host:HTMLElement,doc:RuiDoc,frames:Map<string,Frame>,playing:boolean){
    this.host=host;
    this.frames=frames;
    if(!playing){this.hovered=this.pressed=this.released="";return;}
    const rules=doc.stylesheets?.flatMap(sheet=>(sheet as {rules?:Rule[]}).rules??[])??[];
    const factor=(phase:string)=>rules.find(r=>r.selector===".PrototypePop:"+phase+"::UIScale")?.properties?.Scale??1;
    this.hoverScale=factor("Hover");
    this.pressScale=factor("Press");
    if(this.released)this.draw(this.released,130,this.pressScale);
    else if(this.hovered)this.draw(this.hovered,0);
    this.released="";
  }
  enabled(id:string){return !!this.frames.get(id)?.node.tags?.includes("PrototypePop");}
  private element(id:string){
    return this.host?.querySelector<HTMLElement>('[data-rui-id="'+CSS.escape(id)+'"]');
  }
  private draw(id:string,ms:number,from?:number){
    const card=this.element(id), node=this.frames.get(id)?.node;
    if(!card||!node)return;
    const scale=id===this.pressed?this.pressScale:id===this.hovered?this.hoverScale:1;
    const cx=parseFloat(card.style.left)+parseFloat(card.style.width)/2;
    const cy=parseFloat(card.style.top)+parseFloat(card.style.height)/2;
    const ids=new Set([id]);
    const add=(n:typeof node)=>n.children?.forEach(c=>{ids.add(c.id);add(c);});
    add(node);
    // Der Renderer legt Text, Bild und Rand als Geschwister an.
    const reduce=matchMedia("(prefers-reduced-motion: reduce)").matches;
    for(const el of card.parentElement!.children){
      if(!(el instanceof HTMLElement)||!ids.has(el.dataset.ruiId??""))continue;
      const x=cx-parseFloat(el.style.left), y=cy-parseFloat(el.style.top);
      el.style.transformOrigin=x+"px "+y+"px";
      const before=from===undefined?getComputedStyle(el).scale:String(from);
      el.style.scale=String(scale);
      if(!reduce&&ms)el.animate([{scale:before==="none"?"1":before},{scale:String(scale)}],
        {duration:ms,easing:from===undefined?"ease-out":"cubic-bezier(.23,1.16,.42,1)"});
    }
  }
  over(id:string){
    const next=this.enabled(id)?id:"", old=this.hovered;
    if(old===next)return;
    this.hovered=next;
    if(old)this.draw(old,100);
    if(next)this.draw(next,110);
  }
  press(id:string){this.pressed=id;this.draw(id,55);}
  release(commit:boolean){
    const id=this.pressed;
    if(!id)return;
    this.pressed="";
    this.released=commit?id:"";
    this.draw(id,120);
  }
}
