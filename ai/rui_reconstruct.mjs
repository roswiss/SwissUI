// Same image analysis, project encoding and navigation rules as Bildstudio.
// stdin = little-endian header length, UTF-8 header, RGBA screens or a .swissui.
import fs from "node:fs";
import {backdrop, defaults, detect, limit} from "../app/src/reference/detect.ts";
import {arrange, isAsset, isSurface, isText, page, readable} from "../app/src/reference/layout.ts";
import {linkScreens, scanScreen, targetFor} from "../app/src/reference/linkScreens.ts";
import {combine, linkChange, routes} from "../app/src/reference/menus.ts";
import {presets, slice} from "../app/src/reference/model.ts";
import {channels, smartMask} from "../app/src/reference/pixels.ts";
import {unpackProject, writeProject} from "../app/src/reference/project.ts";
import {infer, iou} from "../app/src/reference/scene.ts";

const area = r => r.w*r.h;
const intersection = (a,b) =>
  Math.max(0,Math.min(a.x+a.w,b.x+b.w)-Math.max(a.x,b.x)) *
  Math.max(0,Math.min(a.y+a.h,b.y+b.h)-Math.max(a.y,b.y));
const menuId = index => index===0 ? "main" : "menu-"+(index+1);
const title = (value,i) => value.replace(/[\x00-\x1f]/g," ").trim().slice(0,64) || "Menü "+(i+1);

// The object detector also emits plain rectangles as images on flat backgrounds.
// Promote only very uniform rectangles. Complex art remains a real image slice.
function flatColor(p,b,labels=[]) {
  if(b.w<28 || b.h<18 || area(b)<800) return;
  const blocked=labels.filter(t=>intersection(t,b)>.8*area(t));
  const colors = new Map();
  let n=0, max=0, value;
  for(let y=0;y<b.h;y+=Math.max(1,Math.floor(b.h/24))) {
    for(let x=0;x<b.w;x+=Math.max(1,Math.floor(b.w/36))) {
      if(blocked.some(t=>x+b.x>=t.x&&x+b.x<t.x+t.w&&y+b.y>=t.y&&y+b.y<t.y+t.h)) continue;
      const k=((b.y+y)*p.width+b.x+x)*4;
      n++;
      if(p.data[k+3]!==255) continue;
      const rgb=(p.data[k]<<16)+(p.data[k+1]<<8)+p.data[k+2];
      const count=(colors.get(rgb)??0)+1;
      colors.set(rgb,count);
      if(count>max){max=count;value=rgb;}
    }
  }
  return n>=48 && max>=n*.89 ? "#"+value.toString(16).padStart(6,"0") : undefined;
}

// Require consistent boundaries along an edge, not a single high-contrast
// feature. Photographic textures often produce spurious "panels" on two sides.
function edgeSupport(p,b) {
  const {width,height,data}=p;
  function edge(start,length,vertical,pos) {
    if(pos===0 || pos===(vertical?width:height)) return 1;
    let strong=0;
    for(let n=0;n<24;n++) {
      const t=start+Math.floor(length*(.12+.76*n/24));
      const a=4*(vertical ? t*width+pos : pos*width+t);
      const z=a-(vertical?4:4*width);
      if(Math.max(...[0,1,2,3].map(c=>Math.abs(data[a+c]-data[z+c])))>=19) strong++;
    }
    return strong>=16 ? 1 : 0;
  }
  return edge(b.y,b.h,true,b.x)+edge(b.y,b.h,true,b.x+b.w)+
         edge(b.x,b.w,false,b.y)+edge(b.x,b.w,false,b.y+b.h);
}

// OCR may locate the baseline below the actual glyphs. Find the nearest
// coherent band of matching foreground pixels before making a clickable label.
function refineText(p,b,items) {
  const ink=channels(b.ink);
  const bands=[];
  for(let y=Math.max(0,b.y-b.h); y<Math.min(p.height,b.y+2*b.h); y++) {
    let count=0;
    for(let x=b.x;x<b.x+b.w;x++){
      const k=(p.width*y+x)*4;
      if(p.data[k+3]>128 && Math.abs(p.data[k]-ink[0])+Math.abs(p.data[k+1]-ink[1])+
          Math.abs(p.data[k+2]-ink[2])<130) count++;
    }
    if(count<Math.max(2,.04*b.w))continue;
    let band=bands.at(-1);
    if(!band || band.end<y-2)bands.push(band={start:y,end:y,pixels:0});
    band.end=y;
    band.pixels+=count;
  }
  const center=b.y+b.h/2;
  const rank=a=>Math.abs((a.start+a.end+1)/2-center)-Math.min(b.h,a.pixels/b.w)*.4;
  const band=bands.filter(a=>a.end-a.start>=.23*b.h && a.end-a.start<b.h*1.15)
    .sort((a,c)=>rank(a)-rank(c))[0];
  if(band) {
    b.y=Math.max(0,Math.min(p.height-b.h,Math.round((band.start+band.end+1-b.h)/2)));
    if(/^[A-Z]{2,}$/.test(b.name) && band.pixels>(band.end-band.start+1)*b.w*.24) {
      b.family="Arial";
      b.weight=800;
      b.fontSize=Math.min(96,Math.round(1.33*(band.end-band.start+1)));
    }
  }
  const owner=items.find(n=>n.id===b.parent);
  if(owner && !b.link && /^[oO]$/.test(b.name) && b.w>.75*b.h && b.w<1.5*b.h &&
     Math.max(...ink)-Math.min(...ink)>55 && b.x<owner.x+owner.w*.22 &&
     items.some(t=>t!==b && isText(t) && t.parent===owner.id && t.x>b.x+b.w)) {
    Object.assign(b,{kind:"image",role:"Symbol",name:"Symbol "+b.id,mask:smartMask(p,b),tentative:true});
    return;
  }
  const units=Array.from(b.name).reduce((n,c)=>n+(/[ilI.,' ]/.test(c)?.33:/[MWmw@]/.test(c)?.95:
      /[A-ZÄÖÜ]/.test(c)?.76:.61),0);
  b.fontSize=Math.max(8,Math.min(b.fontSize??16,Math.floor((b.w-2)/Math.max(units,.3)),Math.floor(b.h*.87)));
}

function layers(p,analysis) {
  const found=infer(p,analysis.words??[],undefined,analysis.regions??[]);
  const items=found.filter((b,i)=>{
    if(isText(b)) return !found.slice(0,i).some(a=>isText(a) && a.name===b.name &&
      intersection(a,b)>.42*Math.min(area(a),area(b)));
    if(!["panel","action"].includes(b.kind) || b.origin!=="shape" || b.h<15 || b.w<20) return true;
    if(edgeSupport(p,b)>=3) return true;
    const inside=found.filter(t=>isText(t)&&intersection(b,t)>.7*area(t));
    if(inside.length && !found.some(a=>a!==b && isSurface(a) && !isText(a) &&
       area(a)<area(b)*.81 && intersection(a,b)>.7*area(a))) return true;
    return Boolean(flatColor(p,b,inside));
  });
  for(const b of items) if(b.parent && !items.some(a=>a.id===b.parent)) delete b.parent;
  const labels=items.filter(isText);
  // A merged OCR region can hide individual settings rows. Recover only
  // independently bounded, labelled controls, not arbitrary background edges.
  if(analysis.regions?.length && labels.length && items.length<limit) {
    for(const box of detect(p,{...defaults,mode:"edges",threshold:8,min:12})) {
      if(items.length>=limit) break;
      if(box.w<box.h*1.2 || box.h<18 || area(box)>area({w:p.width,h:p.height})*.20 ||
         edgeSupport(p,box)<3 || !labels.some(t=>intersection(t,box)>.75*area(t)) ||
         items.some(a=>iou(a,box)>.65)) continue;
      const b=infer(p,[],[box])[0];
      if(b) items.push({...b,kind:"panel",role:"Fläche",origin:"shape"});
    }
  }
  for(const b of items) {
    if(b.kind!=="image" || b.tentative) continue;
    const color=flatColor(p,b,labels);
    if(color) Object.assign(b,{kind:"panel",name:"Fläche "+b.id,role:"Fläche",color,ink:readable(color),radius:0});
  }
  // When OCR or OpenCV is unavailable, also look for flat children of a panel.
  if(!analysis.regions?.length && items.length<limit) {
    // Hide text from the connected-component pass. Otherwise a label's letters
    // look like separate children and the panel detector discards its button.
    const cleaned={...p,data:p.data.slice()};
    for(const t of labels) {
      for(let y=t.y;y<t.y+t.h;y++){
        const base=4*(y*p.width+t.x);
        const start=t.x>0 ? base-4 : base;
        for(let i=0;i<t.w;i++) cleaned.data.set(p.data.subarray(start,start+4),base+i*4);
      }
    }
    for(const box of detect(cleaned,{...defaults,mode:"panels",min:18}).sort((a,b)=>area(b)-area(a))) {
      if(items.length>=limit) break;
      if(area(box)>p.width*p.height*.87 || items.some(b=>iou(box,b)>.72 ||
         (isText(b) && intersection(box,b)>.4*area(box)))) continue;
      const color=flatColor(p,box,labels);
      if(!color) continue;
      const b=infer(p,[],[box])[0]??slice(p,box);
      Object.assign(b,{kind:"panel",name:"Fläche "+b.id,role:"Fläche",origin:"shape",
                       color,ink:readable(color)});
      items.push(b);
    }
  }
  for(const b of items) {
      if(b.parent && !isText(b)) continue;
      const parent=items.filter(a=>a!==b && isSurface(a) && !isText(a) &&
        area(a)>area(b)*1.15 && intersection(a,b)>=.98*area(b)).sort((a,b)=>area(a)-area(b))[0];
      if(parent) b.parent=parent.id;
  }
  for(const b of items) {
      const texts=labels.filter(t=>t.parent===b.id);
      if(!analysis.regions?.length && b.kind==="action" && (texts.length!==1 || texts[0].name!==b.name || b.h>texts[0].h*4))
        Object.assign(b,{kind:"panel",role:"Fläche",name:"Fläche "+b.id});
      if(b.kind==="panel" && texts.length===1 && texts[0].role==="Aktion" && b.h<=texts[0].h*4)
        Object.assign(b,{kind:"action",role:"Taste",name:texts[0].name});
  }
  return {items,filtered:found.length-items.filter(b=>found.includes(b)).length};
}

function recoverRows(screens) {
  // A shared layout is only a proposal. Check the destination screen itself:
  // require visible row boundaries, a label, and no existing equivalent.
  const proposals=screens.map(s=>s.items.filter(b=>isSurface(b)&&!isText(b)&&b.w>=b.h*1.5&&
    s.items.some(t=>isText(t)&&t.parent===b.id)&&edgeSupport(s.source,b)>=3));
  for(const [i,s] of screens.entries()) for(const [j,rows] of proposals.entries()) {
    if(i===j || s.source.width!==screens[j].source.width || s.source.height!==screens[j].source.height) continue;
    for(const row of rows) {
      if(s.items.length>=limit || s.items.some(a=>iou(a,row)>.64)) continue;
      const labels=s.items.filter(t=>isText(t)&&!t.parent&&intersection(t,row)>=.8*area(t));
      if(!labels.length || edgeSupport(s.source,row)<3) continue;
      const {x,y,w,h}=row;
      const panel={...slice(s.source,{x,y,w,h}),kind:"panel",name:"Zeile "+labels[0].name,
        role:"Fläche",origin:"shape",radius:row.radius,tentative:true};
      for(const t of s.items) if(!t.parent && (isText(t)||isAsset(t)) && intersection(t,row)>=.80*area(t))
        t.parent=panel.id;
      s.items.push(panel);
    }
  }
}

function associate(items, button) {
  let result, best=.31;
  for(const b of items) {
    if(b.link || b.hollow || b.locked) continue;
    const overlap=intersection(b,button);
    if(!overlap || overlap<Math.min(area(b),area(button))*.55) continue;
    const similarity=iou(b,button);
    const sameText=b.name.toLowerCase()===button.name.toLowerCase();
    if(similarity<.14 && !sameText) continue;
    const score=similarity+(sameText?.2:0)+(isSurface(b)?.16:0);
    if(score>best){result=b;best=score;}
  }
  if(result && isText(result) && result.parent) {
    const parent=items.find(b=>b.id===result.parent);
    if(parent && isSurface(parent) && !parent.link && !parent.locked &&
       parent.h<result.h*3.3 && parent.w<Math.max(result.w*5,result.h*8)) return parent;
  }
  return result;
}

function connect(project, scans) {
  const batch={...linkScreens(scans),start:0}, suggestions=[];
  for(const [index,screen] of batch.screens.entries()) {
    const sheet=project.sheets[index];
    for(const button of screen.buttons) {
      const target=targetFor(batch,index,button);
      const options=button.options.slice(0,3).map(o=>({
        target:o.target==="back"?"back":o.target==="home"?"main":menuId(Number(o.target)),
        score:Math.round(o.score*1000)/1000,reason:o.reason
      }));
      if(!target && !options.length) continue;
      const match=associate(sheet.items,button);
      if(target && match) {
        Object.assign(match,linkChange(match,target));
      } else if(suggestions.length<48) {
        suggestions.push({menu:sheet.id,layer:match?.id,name:button.name,
          box:[button.x,button.y,button.w,button.h],options,unmatched:!match});
      }
    }
  }
  return suggestions;
}

// Respect the global project limit, preserve parent chains and give every
// menu a share before handing unused capacity to the remaining menus.
function balance(sheets) {
  const rank=b=>b.link?0:isText(b)?1:b.kind==="action"?2:b.tentative?5:isAsset(b)?4:3;
  const queues=sheets.map(s=>s.items.slice().sort((a,b)=>rank(a)-rank(b)));
  const keep=new Set(), byId=new Map(sheets.flatMap(s=>s.items.map(b=>[b.id,b])));
  while(keep.size<limit && queues.some(q=>q.length)) {
    for(const queue of queues) {
      while(queue.length && keep.has(queue[0].id)) queue.shift();
      if(!queue.length) continue;
      const chain=new Set();
      for(let b=queue.shift();b&&!keep.has(b.id);b=byId.get(b.parent)) {
        if(chain.has(b.id)) throw Error("Zyklische Ebenenbeziehung");
        chain.add(b.id);
      }
      if(keep.size+chain.size<=limit) for(const id of chain) keep.add(id);
    }
  }
  for(const s of sheets) s.items=s.items.filter(b=>keep.has(b.id));
  return byId.size-keep.size;
}

function reconstruct(header,bytes) {
  let offset=0;
  const scans=[], warnings=[], origins=[];
  const screens=header.views.map((v,index)=>{
    const {name,width,height,analysis}=v;
    const data=new Uint8ClampedArray(bytes.buffer,bytes.byteOffset+offset,width*height*4);
    offset+=data.length;
    const source={name,width,height,data,url:""};
    let nameHint=v.title || name.replace(/\.[^.]+$/,"");
    if(header.links && header.views.length>1) {
      const screen=scanScreen(source,analysis,index);
      if(v.title) {
        screen.title=v.title;
        screen.aliases=[...new Set([v.title,...screen.aliases])];
      }
      nameHint=screen.title;
      scans.push(screen);
    }
    const {items,filtered}=layers(source,analysis);
    if(analysis.warning) warnings.push(menuId(index)+" · "+analysis.warning);
    if(!items.length) warnings.push(menuId(index)+" · Keine Ebenen erkannt.");
    if(items.length===limit) warnings.push(menuId(index)+" · Ebenengrenze erreicht. Vollständigkeit prüfen.");
    origins.push({id:menuId(index),name,rgbaSha256:v.sha256,ocrWords:analysis.words?.length??0,filtered});
    return {id:menuId(index),name:title(nameHint,index),source,items};
  });
  if(screens.length>1) recoverRows(screens);
  const source=screens[0].source;
  delete screens[0].source;
  const project={source,sheets:screens,current:"main",rest:header.rest,adaptive:header.adaptive,
                 gap:12,device:presets.length,colors:[],background:backdrop(source)??"#101218"};
  const suggestions=scans.length?connect(project,scans):[];
  // Match buttons in the original OCR coordinate system first; aligning a label
  // to its glyphs can move it outside the OCR candidate's small bounding box.
  for(const s of screens) for(const b of s.items.filter(isText))
    refineText(s.source??source,b,s.items);
  const dropped=balance(project.sheets);
  if(dropped) warnings.push("Projektgrenze von 120 Ebenen. "+dropped+" Vorschläge ausgelassen.");
  const kept=new Set(project.sheets.flatMap(s=>s.items.map(b=>b.id)));
  for(const s of suggestions) if(s.layer && !kept.has(s.layer)){delete s.layer;s.unmatched=true;}
  return {project,info:{origins,warnings,suggestions,dropped}};
}

const categories=["uncovered","native","raster","rest"];
function counts(values) {
  const pixels=values.reduce((a,b)=>a+b,0);
  const result={pixels};
  categories.forEach((name,i)=>{
    result[name+"Px"]=values[i];
    result[name+"Pct"]=Math.round(values[i]*10000/pixels)/100;
  });
  return result;
}

// Classify the topmost design rectangle once. This deliberately does not
// interpret glyph shapes, alpha mattes or true pixel similarity as structure.
function measure(view, sheet, items) {
  const {width,height}=view, plane=new Uint8Array(width*height);
  function paint(b,category) {
    const left=Math.max(0,b.x), right=Math.min(width,b.x+b.w);
    if(right<=left) return;
    for(let y=Math.max(0,b.y);y<Math.min(height,b.y+b.h);y++)
      plane.fill(category,y*width+left,y*width+right);
  }
  if(view.rest) {
    plane.fill(3);
    for(const b of sheet.items) if(!b.overlay) paint(b,0);
  }
  for(const b of items) {
    if(b.opacity===0) continue;
    if(isAsset(b)) paint(b,2);
    else if(isSurface(b)||isText(b)) paint(b,1);
  }
  const values=[0,0,0,0];
  for(const category of plane) values[category]++;
  return values;
}

function report(project, selected, detail) {
  const {design}=combine(project), paths=routes(project.sheets);
  const menus=[], totals=[0,0,0,0];
  for(const sheet of project.sheets) {
    if(selected && selected!==sheet.id) continue;
    const view=page(design,sheet.id);
    const items=arrange({...view,adaptive:false},view.width,view.height).items;
    const values=measure(view,sheet,items);
    values.forEach((n,i)=>totals[i]+=n);
    const links=items.filter(b=>b.link).map(b=>({id:b.id,target:b.link}));
    const layers=detail ? items.map(b=>({
      id:b.id,parent:b.parent,kind:b.kind,name:b.name,role:b.role,origin:b.origin,
      box:[b.x,b.y,b.w,b.h],link:b.link,tentative:b.tentative,color:b.color,
      ink:isText(b)?b.ink:undefined,fontSize:b.fontSize,radius:b.radius
    })) : undefined;
    menus.push({id:sheet.id,name:sheet.name,width:view.width,height:view.height,
      visibleLayers:items.length,editableLayers:items.filter(b=>!isAsset(b)).length,
      rasterLayers:items.filter(isAsset).length,textLayers:items.filter(isText).length,
      coverage:counts(values),links,reachable:paths.has(sheet.id),layers});
  }
  if(!menus.length) throw Error("Unbekanntes Menü");
  return {menus,coverage:counts(totals),adaptive:design.adaptive,rest:design.rest,
    measurement:"source-boxes",note:"Oberste Ebenenrechtecke in Originalgrösse. Keine Pixelähnlichkeit, Alpha- oder Schriftmessung."};
}

async function main(){
  const input=fs.readFileSync(0);
  const size=input.readUInt32LE(0);
  const header=JSON.parse(input.subarray(4,4+size).toString("utf8"));
  const bytes=input.subarray(4+size);
  if(header.inspect) {
    const project=await unpackProject(new Blob([bytes]));
    return report(project,header.menu,false);
  }
  const {project,info}=reconstruct(header,bytes);
  // Use the same schema/encoder for preview and commit. No user path is
  // ever passed to this writer, only a newly allocated temporary file.
  const data=await writeProject(project);
  const result={...report(project,null,true),...info};
  if(process.argv[2]) fs.writeFileSync(process.argv[2],Buffer.from(await data.arrayBuffer()),{flag:"wx"});
  return result;
}

try {
  process.stdout.write(JSON.stringify(await main()));
} catch(err) {
  process.stderr.write(String(err?.message??err));
  process.exitCode=1;
}
