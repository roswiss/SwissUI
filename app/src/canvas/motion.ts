import type {RuiDoc} from "../lib/rui.ts";
import {meta,tree} from "./model.ts";

export const transitions={none:"Sofort",smart:"Smart Animate",fade:"Überblenden",slideLeft:"Nach links",slideRight:"Nach rechts",slideUp:"Nach oben",slideDown:"Nach unten",scale:"Vergrössern"};
export const speeds={"ease-in-out":"Sanft","ease-out":"Abbremsen","ease-in":"Beschleunigen",ease:"Standard",linear:"Linear",spring:"Federn"};
export type Motion={kind:keyof typeof transitions;duration:number;easing:keyof typeof speeds;shrinkExit?:boolean};
export const motionFor=(doc:RuiDoc,id:string,event:string):Motion|undefined=>
 (meta(doc) as {transitions?:Record<string,Record<string,Motion>>}).transitions?.[id]?.[event];
const properties=["opacity","left","top","width","height","borderRadius","backgroundColor","transform","color","fontSize"] as const;
function read(el:HTMLElement){
 const computed=getComputedStyle(el);
 return Object.fromEntries(properties.map(k=>[k,computed[k]]));
}
function layers(host:HTMLElement){
 return [...host.querySelectorAll<HTMLElement>("[data-rui-id]")].filter(el=>el.getClientRects().length);
}
function direct(el:HTMLElement){
 return [...el.children].find(c=>c.tagName==="SPAN") as HTMLElement|undefined;
}
// Capture painted styles before the native renderer replaces its DOM. Only matching layers
// interpolate. Old-only layers remain inert until their exit animation finishes.
export function beforeRender(host:HTMLElement,motion:Motion|undefined,doc:RuiDoc){
 if(!motion||motion.kind==="none"||!motion.duration||matchMedia("(prefers-reduced-motion: reduce)").matches)return;
 const {kind,duration,easing}=motion;
 const timings={duration,easing:easing==="spring"?"cubic-bezier(.26,1.38,.5,1)":easing};
 const previous=layers(host);
 if(!previous.length)return;
 const frames=tree(doc);
 const name=(id:string)=>{const n=frames.get(id)?.node;return n?.name?n.className+" / "+n.name:""};
 const screen=host.getBoundingClientRect(),zoom=screen.width/(host.offsetWidth||1)||1;
 const old=previous.map(el=>{
   const id=el.dataset.ruiId!,rect=el.getBoundingClientRect(),text=direct(el);
   return {el,id,name:name(id),rect,style:read(el),text,ink:text&&read(text)};
 });
 const index=new Map(old.map(v=>[v.id,v]));
 const unique=new Map<string,typeof old[number]|null>();
 for(const v of old)if(v.name)unique.set(v.name,unique.has(v.name)?null:v);
 const ghost=host.cloneNode(true) as HTMLElement;
 ghost.className="cv-motion-ghost";
 ghost.removeAttribute("style");
 ghost.inert=true;ghost.setAttribute("aria-hidden","true");
 Object.assign(ghost.style,{position:"absolute",inset:"0",zIndex:"2147483000",overflow:"hidden",pointerEvents:"none"});
 const copies=[...ghost.querySelectorAll<HTMLElement>("[data-rui-id]")];
 const oldCopies=new Map(copies.map(el=>[el.dataset.ruiId!,el]));
 for(const el of copies)el.removeAttribute("data-rui-id");
 return ()=>{
   const next=layers(host);
   const exit=(node:HTMLElement,from:Keyframe,to:Keyframe)=>{
     host.appendChild(node);
     const animation=node.animate([from,to],timings);
     animation.onfinish=animation.oncancel=()=>node.remove();
   };
   if(kind!=="smart"){
     const x=kind==="slideLeft"?100:kind==="slideRight"?-100:0;
     const y=kind==="slideUp"?100:kind==="slideDown"?-100:0;
     const transform=kind==="scale"?"scale(.88)":"translate("+x+"%,"+y+"%)";
     const parent=host.getBoundingClientRect();
     const top=next.filter(el=>!el.parentElement?.closest("[data-rui-id]"));
     for(const el of top){
       const computed=getComputedStyle(el);
       const origin=computed.transform==="none"?"":computed.transform;
       el.animate([{opacity:0,transform:(kind==="scale"?transform:"translate("+x*parent.width/zoom/100+"px,"+y*parent.height/zoom/100+"px)")+" "+origin},{opacity:computed.opacity,transform:origin||"none"}],timings);
     }
     const outgoing=kind==="scale"&&motion.shrinkExit?transform:"translate("+(-x)+"%,"+(-y)+"%)";
     exit(ghost,{opacity:1,transform:"none"},{opacity:0,transform:outgoing});return;
   }
   const kept=new Set<string>(),ids=new Set(next.map(el=>el.dataset.ruiId!));
   const counts=new Map<string,number>();
   for(const el of next){const label=name(el.dataset.ruiId!);counts.set(label,(counts.get(label)??0)+1);}
   for(const el of next){
     const id=el.dataset.ruiId!,label=name(id);
     const candidate=counts.get(label)===1?unique.get(label):null;
     const prior=index.get(id)??(candidate&&!ids.has(candidate.id)?candidate:undefined);
     if(!prior){el.animate([{opacity:0},{opacity:getComputedStyle(el).opacity}],timings);continue;}
     kept.add(prior.id);
     const first={...prior.style},last=read(el);
     if(id!==prior.id){
       const rect=el.getBoundingClientRect();
       first.left=(parseFloat(last.left)+(prior.rect.left-rect.left)/zoom)+"px";
       first.top=(parseFloat(last.top)+(prior.rect.top-rect.top)/zoom)+"px";
     }
     if(properties.some(k=>first[k]!==last[k]))el.animate([first,last],timings);
     const text=direct(el);
     if(text&&prior.text&&prior.ink){
       const ink=read(text),different=text.textContent!==prior.text.textContent;
       if(different){
         // Keep the new label in place. A second inline span would shift both labels.
         const oldLabel=prior.text.cloneNode(true) as HTMLElement;
         const parentStyle=getComputedStyle(el);
         const overlay=document.createElement("div");
         overlay.setAttribute("aria-hidden","true");
         Object.assign(overlay.style,{position:"absolute",inset:"0",display:"flex",alignItems:parentStyle.alignItems,
           justifyContent:parentStyle.justifyContent,padding:parentStyle.padding,pointerEvents:"none"});
         overlay.appendChild(oldLabel);el.appendChild(overlay);
         const a=overlay.animate([{opacity:1},{opacity:0}],{duration:duration*.18,fill:"both"});
         a.onfinish=a.oncancel=()=>overlay.remove();
         text.animate([{opacity:0},{opacity:ink.opacity}],{delay:duration*.18,duration:duration*.28,fill:"backwards"});
       }else if(properties.some(k=>prior.ink![k]!==ink[k]))text.animate([prior.ink,ink],timings);
     }
   }
   for(const v of old){
     if(kept.has(v.id))continue;
     const ancestor=v.el.parentElement?.closest<HTMLElement>("[data-rui-id]");
     if(ancestor&&!kept.has(ancestor.dataset.ruiId!))continue;
     const copy=oldCopies.get(v.id);
     if(!copy)continue;
     copy.inert=true;copy.setAttribute("aria-hidden","true");
     Object.assign(copy.style,{position:"absolute",left:(v.rect.left-screen.left)/zoom+"px",top:(v.rect.top-screen.top)/zoom+"px",pointerEvents:"none"});
     exit(copy,{opacity:v.style.opacity},{opacity:0});
   }
 };
}
