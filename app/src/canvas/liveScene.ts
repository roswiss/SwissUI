import {baseId,rootsOf,type RuiDoc,type RuiNode} from "../lib/rui.ts";
import {clamp,tree,type Box,type Frame} from "./model.ts";

export type LayoutContext = Pick<RuiDoc,"themes"|"stylesheets"> & {
 assets?:Array<{id:string}>;
 state?:{variables?:Record<string,Variable>};
 links?:Record<string,string>;
 queries?:Record<string,RuiNode[]>;
};
type Variable={default?:unknown;mock?:unknown;type?:string};
type Binding={$state?:string;map?:{cases?:Array<{when:unknown;value:unknown}>;default?:unknown}};

// This operates exclusively on the cloned draft. Keep resolved library entries.
export function applyLayoutContext(doc:RuiDoc,ctx?:LayoutContext){
 if(!ctx)return;
 for(const field of ["stylesheets","assets"] as const){
   if(!ctx[field])continue;
   const merged=new Map(((doc[field]??[]) as {id:string}[]).map(v=>[v.id,v]));
   for(const item of ctx[field])merged.set(item.id,structuredClone(item));
   Object.assign(doc,{[field]:[...merged.values()]});
 }
 if(ctx.themes)doc.themes=structuredClone(ctx.themes);
 if(ctx.state){
   const state=(doc.state??={}) as NonNullable<LayoutContext["state"]>;
   Object.assign(state.variables??={},structuredClone(ctx.state.variables??{}));
 }
 for(const screen of rootsOf(doc)){
   const link=ctx.links?.[screen.id];
   if(typeof link==="string")screen.styleLink=link;
 }
 if(ctx.queries){
   const layers=tree(doc);
   for(const [key,queries] of Object.entries(ctx.queries)){
     const node=layers.get(key)?.node;
     if(!node)continue;
     const children=node.children??=[];
     for(const query of queries){
       const i=children.findIndex(c=>c.id===query.id);
       children[i<0?children.length:i]=structuredClone(query);
     }
   }
 }
}

function visibleValue(binding:Binding,variable:Variable){
 const value=variable.mock!==undefined?variable.mock:variable.default;
 const map=binding.map;
 if(!map)return true;
 const cases=map.cases??[];
 const visible=(v:unknown)=>(cases.find(c=>c.when===v)?.value??map.default)===true;
 if(visible(value))return value;
 const match=cases.find(c=>c.value===true);
 if(match)return match.when;
 if(typeof value==="boolean"&&visible(!value))return !value;
 return undefined;
}

// Infer the local route from the ancestors of the current drawing target.
// Never execute a button, dispatch a signal, or change the saved starting view.
export function drawingView(doc:RuiDoc,ids:string[]){
 const layers=tree(doc);
 const variables=(doc.state as LayoutContext["state"])?.variables??{};
 const values=new Map<string,unknown>(),reveal=new Set<string>(),path=new Set<string>();
 let title="";
 for(const id of ids){
   let layer=layers.get(id);
   const chain:RuiNode[]=[];
   while(layer){chain.unshift(layer.node);layer=layer.parent&&layers.get(layer.parent.id);}
   for(const n of chain){
     path.add(n.id);
     const key=n.className==="ScreenGui"?"Enabled":"Visible";
     const binding=n.properties?.[key] as boolean|Binding|undefined;
     if(binding===false){reveal.add(n.id);title||=n.name||n.id;continue;}
     if(!binding||typeof binding!=="object"||!binding.$state)continue;
     const variable=variables[binding.$state];
     if(!variable){reveal.add(n.id);continue;}
     if(values.has(binding.$state))continue;
     const value=visibleValue(binding,variable);
     if(value===undefined){reveal.add(n.id);continue;}
     values.set(binding.$state,value);
     if(key==="Visible")title||=n.name||n.id;
   }
 }
 const changed=[...values].filter(([key,value])=>{
   const v=variables[key];
   return (v.mock!==undefined?v.mock:v.default)!==value;
 });
 const selected=JSON.stringify([changed,[...reveal]]);
 function project(source:RuiDoc){
   const copy=structuredClone(source);
   const vars=(copy.state as LayoutContext["state"])?.variables??{};
   for(const [key,value] of values){
     if(!vars[key])continue;
     vars[key].default=value;
     delete vars[key].mock;
   }
   if(path.size){
     const nodes=tree(copy);
     for(const id of path){
       const n=nodes.get(id)?.node;
       if(!n)continue;
       const prop=n.className==="ScreenGui"?"Enabled":"Visible";
       // An explicitly hidden layer or a style query must not mask the working branch.
       if(reveal.has(id)||n.properties?.[prop]===undefined)(n.properties??={})[prop]=true;
     }
   }
   return copy;
 }
 return {selected,title,project};
}

// Renderer paint order is flat, even for deeply nested menu frames. Only move
// obstructions out of the viewer's way. Never rewrite document visibility or ZIndex.
export function uncover(host:HTMLElement,layers:Map<string,Frame>,ids:string[],boxes:Map<string,Box>){
 for(const e of host.querySelectorAll("[data-live-obstacle]"))e.removeAttribute("data-live-obstacle");
 const elements=[...host.querySelectorAll<HTMLElement>("[data-rui-id],[data-paint-group],[data-canvas-clip]")];
 const key=(e:HTMLElement)=>baseId(e.dataset.strokeOwner??e.dataset.ruiId??e.dataset.paintGroup??e.dataset.canvasClip??"");
 const chains=new Map<string,string[]>();
 function chain(id:string){
   if(!chains.has(id)){
     const list:string[]=[];
     for(let node=layers.get(id);node;node=node.parent&&layers.get(node.parent.id))list.push(node.node.id);
     chains.set(id,list);
   }
   return chains.get(id)!;
 }
 const keep=new Set(ids.flatMap(chain)),hidden=new Set<string>();
 for(const id of ids){
   const b=boxes.get(id);
   if(!b||!b.w||!b.h)continue;
   const index=elements.findIndex(e=>key(e)===id);
   if(index<0)continue;
   for(let j=index+1;j<elements.length;j++){
     const other=key(elements[j]),a=boxes.get(other);
     if(!a||keep.has(other)||chain(other).includes(id))continue;
     const w=Math.min(a.x+a.w,b.x+b.w)-Math.max(a.x,b.x);
     const h=Math.min(a.y+a.h,b.y+b.h)-Math.max(a.y,b.y);
     if(w<=0||h<=0||w*h<b.w*b.h*.12)continue;
     const node=layers.get(other)?.node;
     if(!node||node.className==="Frame"&&node.properties?.BackgroundTransparency===1&&!node.children?.length)continue;
     hidden.add(other);
   }
 }
 if(hidden.size)for(const e of elements)if(chain(key(e)).some(k=>hidden.has(k)))e.dataset.liveObstacle="";
}

export function followCamera(view:{x:number;y:number;z:number},b:Box,w:number,h:number){
 if(w<100||h<120||!b.w||!b.h)return;
 const margin=Math.min(48,w*.1),top=Math.min(66,h*.20),bottom=Math.min(98,h*.25);
 const {x,y,z}=view;
 if(x+b.x*z>=margin-1&&x+(b.x+b.w)*z<=w-margin+1&&y+b.y*z>=top-1&&y+(b.y+b.h)*z<=h-bottom+1)return;
 const next=clamp(Math.min(z,(w-2*margin)/b.w,(h-top-bottom)/b.h),.015,32);
 return {x:Math.round(w/2-(b.x+b.w/2)*next),y:Math.round((h+top-bottom)/2-(b.y+b.h/2)*next),z:next};
}
