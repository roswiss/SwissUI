import type {RuiDoc} from "../lib/rui";

type State={variables?:Record<string,{default?:unknown;mock?:unknown}>};
type Route={id:string;name:string;value:string};
type Visibility={$state?:string;map?:{default?:unknown;cases?:{when?:unknown;value?:unknown}[]}};
export type Board=Route & {x:number;y:number;w:number;h:number};

// Mutually exclusive top-level menus are separate artboards only in the editor.
// The prototype, saved nodes and export keep one state machine and shared layers.
export function menuBoards(doc:RuiDoc,w:number,h:number):Board[]{
 const view=(doc.state as State)?.variables?.view;
 if(!doc.root||typeof view?.default!=="string")return [];
 const routes:Route[]=[];
 for(const layer of doc.root.children??[]){
   const visible=layer.properties?.Visible as Visibility|undefined;
   if(visible?.$state!=="view"||visible.map?.default!==false)continue;
   const cases=visible.map.cases?.filter(c=>c.value===true);
   const value=cases?.[0]?.when;
   if(cases?.length!==1||typeof value!=="string")continue;
   routes.push({id:layer.id,name:layer.name||value,value});
 }
 if(routes.length<2||new Set(routes.map(r=>r.value)).size!==routes.length)return [];
 routes.sort((a,b)=>a.name.localeCompare(b.name,"de",{numeric:true}));
 const columns=Math.ceil(Math.sqrt(routes.length*Math.min(2,h/w*1.8)));
 return routes.map((r,i)=>({...r,w,h,x:(i%columns)*(w+Math.max(72,w*.07)),y:Math.floor(i/columns)*(h+Math.max(104,w*.155))}));
}

export function projectBoard(doc:RuiDoc,boards:Board[],board:Board){
 const hidden=new Set(boards.filter(b=>b!==board).map(b=>b.id));
 const root=doc.root!;
 const copy:RuiDoc=structuredClone({...doc,root:{...root,children:root.children?.filter(n=>!hidden.has(n.id))}});
 const variable=(copy.state as State).variables!.view;
 variable.default=board.value;
 delete variable.mock;
 return copy;
}
