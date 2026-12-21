// Only primitive, local prototype state is shared. No document edits or event replay.
export type Preview={revision:string;values:Record<string,string|boolean|number>;theme?:string};
export type Aim={id:string;u:number;v:number};
const scalar=(v:unknown)=>typeof v==="boolean"||typeof v==="number"&&Number.isFinite(v)||typeof v==="string"&&v.length<=512;
export function previewOf(data:unknown):Preview|undefined{
 if(!data||typeof data!=="object")return;
 const {revision,values,theme}=data as Preview;
 if(typeof revision!=="string"||!revision||revision.length>128||
   !values||typeof values!=="object"||Array.isArray(values))return;
 const entries=Object.entries(values);
 if(entries.length>256||entries.some(([k,v])=>!k||k.length>140||["__proto__","prototype","constructor"].includes(k)||!scalar(v)))return;
 return {revision,values:Object.fromEntries(entries),
   ...(typeof theme==="string"&&theme.length<=128?{theme}:{})};
}
export function aimOf(data:unknown):Aim|undefined{
 if(!data||typeof data!=="object")return;
 const {id,u,v}=data as Aim;
 if(typeof id==="string"&&id&&id.length<=140&&Number.isFinite(u)&&Number.isFinite(v))
   return {id,u:Math.min(1,Math.max(0,u)),v:Math.min(1,Math.max(0,v))};
}
export function peerPoint(aim:Aim|undefined,point:number[]|undefined,boxes:Map<string,{x:number;y:number;w:number;h:number}>){
 if(!aim)return point;
 const box=boxes.get(aim.id);
 // The clicked button may already belong to a previous screen. Never draw it over an unrelated layer.
 return box?[box.x+box.w*aim.u,box.y+box.h*aim.v]:undefined;
}
