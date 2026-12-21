// Gleiche Masken, Ersatzbilder und Restflächen wie bei der Browser-Vorschau.
import {unpackProject} from "../app/src/reference/project.ts";
import {combine, routes} from "../app/src/reference/menus.ts";
import {raster, remainder} from "../app/src/reference/model.ts";
import {arrange, isAsset, page} from "../app/src/reference/layout.ts";

window.prepareNative = async () => {
  const project=await unpackProject(await (await fetch("/project")).blob());
  const {parts,design,sources}=combine(project), paths=routes(project.sheets);
  let pixels=0;
  const store=async c=>{
    pixels+=c.width*c.height;
    if(pixels>48*1024*1024) throw Error("Zu viele Bildpunkte in den Ausschnitten");
    return await window.storePNG(c.toDataURL("image/png").split(",")[1]);
  };
  const menus=[];
  for(const menu of design.menus) {
    const view=page(design,menu.id), source=sources.get(menu.id);
    const originals=parts.filter(b=>b.menu===menu.id);
    const layers=arrange({...view,adaptive:false},view.width,view.height).items;
    const rest=view.rest ? await store(remainder(source,originals)) : undefined;
    for(const b of layers) if(isAsset(b)) {
      const match=originals.find(item=>item.id===b.id);
      b.file=await store(raster(source,match));
    }
    menus.push({id:menu.id,name:menu.name,width:view.width,height:view.height,
      back:paths.get(menu.id)?.at(-2) || "main",rest,layers});
  }
  return {background:design.background,adaptive:design.adaptive,menus};
};
