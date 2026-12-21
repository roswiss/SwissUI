// Verwendet den Projektleser und die Layoutlogik der App. Keine Screenshots als Referenzszene.
import fs from "node:fs";
import {unpackProject,writeProject} from "../app/src/reference/project.ts";
import {combine} from "../app/src/reference/menus.ts";
import {slice,reserveIds,presets} from "../app/src/reference/model.ts";
import {stackBoxes,inspectLayout,arrange,page,validateTree} from "../app/src/reference/layout.ts";

const [source,dest]=process.argv.slice(2);
const {ops=[],menu}=JSON.parse(fs.readFileSync(0,"utf8"));
const project=await unpackProject(new Blob([fs.readFileSync(source)]));
const sheet=project.sheets.find(s=>s.id===(menu??project.current));
if(!sheet)throw Error("Unbekanntes Menü");
const pixels=sheet.source??project.source;
reserveIds(project.sheets.flatMap(s=>s.items));
const get=id=>{
  const b=sheet.items.find(v=>v.id===id);
  if(!b)throw Error("Unbekannte Ebene "+id);
  return b;
};
const rect=b=>b.placement??b;
function place(b,{x,y,w,h}){
  if(b.pinned || b.locked)throw Error("Fixierte Ebene "+b.id);
  const r=rect(b),sx=w/r.w,sy=h/r.h;
  for(const c of sheet.items.filter(q=>q.parent===b.id)){
    const v=rect(c);
    place(c,{x:Math.round(x+(v.x-r.x)*sx),y:Math.round(y+(v.y-r.y)*sy),
      w:Math.max(1,Math.round(v.w*sx)),h:Math.max(1,Math.round(v.h*sy))});
  }
  b.placement={x,y,w,h};
}
function flow(b){
  const kids=sheet.items.filter(c=>c.parent===b.id&&!c.hidden);
  if(b.stack){
    const next=stackBoxes(rect(b),kids.map(rect),b.stack);
    kids.forEach((c,i)=>{if(Object.keys(next[i]).some(k=>rect(c)[k]!==next[i][k]))place(c,next[i]);});
  }
  kids.forEach(flow);
}
const allowed=["color","gradient","outline","ink","opacity","align","name","radius","fontSize","family",
  "weight","stack","hidden","pinned","hollow","parent","link"];
const created=[];
for(const op of ops){
  if(op.op==="settings"){
    for(const key of ["adaptive","background","gap","rest","device"])if(key in op)project[key]=op[key];
    continue;
  }
  if(op.op==="create"){
    if(!["panel","label","text","action"].includes(op.kind))throw Error("panel, label, text oder action angeben");
    const b={...slice(pixels,{x:0,y:0,w:1,h:1}),kind:op.kind,name:op.name??"Element",overlay:true,origin:"manual"};
    sheet.items.push(b);created.push(b.id);
    op.id=b.id;
  }
  if(!["create","edit","move","order","duplicate"].includes(op.op))throw Error("Unbekannte Bildstudio-Operation");
  const b=get(op.id);
  if(b.locked || (b.pinned&&op.pinned!==false))throw Error("Gesperrte Ebene "+b.id);
  if(op.op==="order"){
    sheet.items.splice(sheet.items.indexOf(b),1);
    sheet.items.splice(op.index,0,b);
    continue;
  }
  if(op.op==="duplicate"){
    const list=sheet.items.slice();
    function clone(n,parent){
      if(n.locked)throw Error("Geschütztes Element");
      const id=slice(pixels,{x:0,y:0,w:1,h:1}).id;
      const dup={...n,parent,id,overlay:true,pinned:false};
      sheet.items.push(dup);created.push(id);
      list.filter(child=>child.parent===n.id).forEach(c=>clone(c,id));
      return dup;
    }
    const r=rect(b);place(clone(b,b.parent),{...r,x:r.x+(op.dx??0),y:r.y+(op.dy??0)});
    continue;
  }
  for(const key of allowed)if(key in op)b[key]=op[key]??undefined;
  validateTree(sheet.items);
  if(op.op==="move"||op.box){
    const r=rect(b);
    place(b,op.box??{...r,x:r.x+(op.dx??0),y:r.y+(op.dy??0)});
  } else if(op.op==="create")throw Error("box fehlt");
}
if(ops.length)sheet.items.filter(b=>!b.parent).forEach(flow);
const {design}=combine(project),view=page(design,sheet.id);
const bytes=await writeProject(project);
if(ops.length)fs.writeFileSync(dest,Buffer.from(await bytes.arrayBuffer()),{flag:"wx"});
const report={menu:sheet.id,menus:project.sheets.map(s=>[s.id,s.name]),width:pixels.width,height:pixels.height,created,
  layers:sheet.items.map(({mask,replacement,swatches,...item})=>item),
  checks:presets.map(({name,w,h})=>({name,issues:inspectLayout(arrange(view,w,h),project.background)}))};
process.stdout.write(JSON.stringify(report));
