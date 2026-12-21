import {clamp,prop,type Frame} from "./model";

// Nur opt-in im Prototyp. Scrollpositionen bleiben lokal und werden nicht im
// Dokument gespeichert. Bei einer Auswahl baut der Renderer die Ansicht neu auf.
export class PrototypeScroll {
  private views = new Map<string,{clip:HTMLElement;offset:number;set:(y:number)=>void}>();
  bind(host:HTMLElement, frames:Map<string,Frame>, playing:boolean){
    const prev=this.views;
    this.views=new Map();
    if(!playing)return;
    for(const clip of host.querySelectorAll<HTMLElement>("[data-canvas-clip]")){
      const id=clip.dataset.canvasClip!;
      const node=frames.get(id)?.node;
      if(node?.className!=="ScrollingFrame"||!node.tags?.includes("PrototypeScroll")||!prop(node,"ScrollingEnabled",true))continue;
      const body=clip.firstElementChild, thumb=clip.nextElementSibling;
      if(!(body instanceof HTMLElement)||!(thumb instanceof HTMLElement)||!thumb.classList.contains("scrollbar"))continue;
      const height=parseFloat(clip.style.height), grip=parseFloat(thumb.style.height);
      if(!(height>grip&&grip>0))continue;
      const ratio=grip/height;
      const view={clip,offset:0,set(y:number){
        this.offset=clamp(y,0,height/ratio-height);
        body.style.translate="0 "+(-this.offset)+"px";
        thumb.style.translate="0 "+(this.offset*ratio)+"px";
      }};
      view.set(prev.get(id)?.offset??0);
      this.views.set(id,view);
    }
  }
  at(e:{clientX:number;clientY:number}){
    for(const view of this.views.values()){
      const b=view.clip.getBoundingClientRect();
      if(e.clientX>=b.left&&e.clientX<b.right&&e.clientY>=b.top&&e.clientY<b.bottom)return view;
    }
  }
}
