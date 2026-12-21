import test from "node:test";
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {mkdtemp, readFile, readdir, rm, writeFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {presets, slice} from "../src/reference/model.ts";
import {cut} from "../src/reference/pixels.ts";
import {combine, routes} from "../src/reference/menus.ts";
import {arrange, home, stackBoxes} from "../src/reference/layout.ts";
import {unpackProject, writeProject} from "../src/reference/project.ts";

const script=fileURLToPath(new URL("../../ai/bildstudio.mjs",import.meta.url));
const row={axis:"x",pad:2,gap:2,align:"center"};
const box=({x,y,w,h})=>({x,y,w,h});

function fixture() {
  const source={name:"Quelle.png",url:"",width:32,height:24,data:new Uint8ClampedArray(32*24*4)};
  for(let i=0;i<source.data.length;i+=4) source.data.set([i/4%32,Math.floor(i/128),12,255],i);
  const frame={...slice(source,{x:2,y:2,w:18,h:12}),kind:"panel"};
  const icon={...slice(source,{x:4,y:4,w:4,h:4}),parent:frame.id};
  const label={...slice(source,{x:10,y:4,w:6,h:4}),kind:"label",name:"Start",parent:frame.id};
  const project={source,background:"#172233",rest:false,device:0,gap:4,adaptive:false,colors:[],
    current:home.id,sheets:[{...home,items:[frame,icon,label]}]};
  return {project,frame,icon,label};
}

// Nur Projektdateien in einem eigenen temporären Verzeichnis. Kein Browser und keine Bilddateien.
async function studio(t,project) {
  const dir=await mkdtemp(join(tmpdir(),"swissui-design-"));
  t.after(()=>rm(dir,{recursive:true,force:true}));
  const src=join(dir,"original.swissui"),dest=join(dir,"kopie.swissui");
  const raw=Buffer.from(await (await writeProject(project)).arrayBuffer());
  await writeFile(src,raw);
  function run(ops,to=dest) {
    const result=spawnSync(process.execPath,[script,src,to],{
      input:JSON.stringify({ops}),encoding:"utf8",timeout:10000
    });
    assert.ifError(result.error);
    return result;
  }
  return {dir,src,dest,run,raw};
}

test("Die Platzierung ändert das Layout und erhält den ursprünglichen Pixelausschnitt",()=>{
  const {project,icon}=fixture();
  const pixels=cut(project.source,icon,icon.mask);
  icon.placement={x:11,y:5,w:7,h:6};
  const {parts,design}=combine(project);
  const part=parts.find(b=>b.id===icon.id);
  assert.deepEqual(box(design.items.find(b=>b.id===icon.id)),icon.placement);
  assert.deepEqual(box(part),{x:4,y:4,w:4,h:4});
  assert.deepEqual(cut(project.source,part,part.mask),pixels);
});

test("Stacks zentrieren horizontal, strecken vertikal und begrenzen die Breite bei Platzmangel",()=>{
  const {frame,icon,label}=fixture();
  assert.deepEqual(stackBoxes(frame,[icon,label],row),[
    {x:4,y:6,w:4,h:4},{x:10,y:6,w:6,h:4}
  ]);
  assert.deepEqual(stackBoxes(frame,[icon,label],{axis:"y",pad:1,gap:2,align:"stretch"}),[
    {x:3,y:3,w:16,h:4},{x:3,y:9,w:16,h:4}
  ]);
  assert.deepEqual(stackBoxes({...frame,w:11},[icon,label],row),[
    {x:4,y:6,w:2,h:4},{x:8,y:6,w:3,h:4}
  ]);
});

test("Das adaptive Layout hält die Abstände eines Stacks auf allen Gerätegrössen ein",()=>{
  const {project,frame,icon,label}=fixture();
  frame.stack=row;
  project.adaptive=true;
  const {design}=combine(project);
  for(const {name,w,h} of presets) {
    const {items}=arrange(design,w,h);
    const [group,image,text]=[frame,icon,label].map(layer=>items.find(b=>b.id===layer.id));
    assert.equal(image.x,group.x+row.pad,name);
    assert.equal(text.x,image.x+image.w+row.gap,name);
    assert.ok(text.x+text.w<=group.x+group.w-row.pad,name);
    assert.ok(Math.abs(image.y+image.h/2-group.y-group.h/2)<=0.5,name);
  }
});

test("Versteckte Gruppen entfernen auch ihre Untermenülinks aus den erreichbaren Routen",()=>{
  const {project,frame,label}=fixture();
  label.link="shop";
  project.sheets.push({id:"shop",name:"Shop",items:[]});
  assert.deepEqual(routes(project.sheets).get("shop"),[home.id,"shop"]);
  frame.hidden=true;
  const {parts,design}=combine(project);
  assert.equal(parts.length,3);
  assert.deepEqual(design.items,[]);
  assert.equal(routes(project.sheets).has("shop"),false);
});

test("SwissUI erhält Stacks, Platzierung, Sichtbarkeit, Fixierung und Pixel beim Speichern und Laden",async()=>{
  const {project,frame,icon,label}=fixture();
  frame.stack=row;
  icon.placement={x:4,y:6,w:4,h:4};
  icon.pinned=true;
  Object.assign(label,{hidden:true,overlay:true,opacity:43,align:"right"});
  const copy=await unpackProject(await writeProject(project));
  assert.deepEqual(copy.sheets[0].items,[frame,icon,label]);
  assert.deepEqual(copy.source.data,project.source.data);
});

test("Ungültige Positionen, Stackwerte und Ebenenflags werden zurückgewiesen",async()=>{
  for(const change of [{placement:{x:30,y:0,w:4,h:4}},{stack:{...row,gap:-1}},{hidden:1},{pinned:"false"}]) {
    const {project,frame}=fixture();
    Object.assign(frame,change);
    await assert.rejects(writeProject(project),/Ungültige/);
  }
});

test("Bildstudio liest ohne Ausgabeprojekt und speichert einen bearbeiteten Stack als neue Kopie",async t=>{
  const {project,frame,icon}=fixture();
  const {dir,src,dest,run,raw}=await studio(t,project);
  const read=run([]);
  assert.equal(read.status,0,read.stderr);
  assert.deepEqual(await readdir(dir),["original.swissui"]);
  const result=run([{op:"edit",id:frame.id,stack:row},{op:"move",id:frame.id,dx:2,dy:3}]);
  assert.equal(result.status,0,result.stderr);
  const report=JSON.parse(result.stdout);
  assert.deepEqual(report.checks.map(c=>c.name),presets.map(p=>p.name));
  assert.deepEqual(await readFile(src),raw);
  const copy=await unpackProject(new Blob([await readFile(dest)]));
  const [group,image,text]=copy.sheets[0].items;
  assert.deepEqual(group.placement,{x:4,y:5,w:18,h:12});
  assert.deepEqual(image.placement,{x:6,y:9,w:4,h:4});
  assert.deepEqual(text.placement,{x:12,y:9,w:6,h:4});
  assert.deepEqual(box(image),box(icon));
  assert.deepEqual(copy.source.data,project.source.data);
});

test("Ein fixiertes Kind blockiert das Verschieben der Gruppe ohne Teilkopie",async t=>{
  const {project,frame,icon,label}=fixture();
  icon.pinned=true;
  const {dir,src,run,raw}=await studio(t,project);
  const result=run([{op:"edit",id:label.id,name:"Geändert"},{op:"move",id:frame.id,dx:1}]);
  assert.notEqual(result.status,0);
  assert.match(result.stderr,/Fixierte Ebene|Gesperrte Ebene/);
  assert.deepEqual(await readFile(src),raw);
  assert.deepEqual(await readdir(dir),["original.swissui"]);
});

test("Bildstudio überschreibt weder die Quelle noch eine vorhandene Zieldatei",async t=>{
  const {project,label}=fixture();
  const {src,dest,run,raw}=await studio(t,project);
  await writeFile(dest,"vorhanden");
  for(const path of [src,dest]) {
    const result=run([{op:"edit",id:label.id,name:"Neu"}],path);
    assert.notEqual(result.status,0);
  }
  assert.deepEqual(await readFile(src),raw);
  assert.equal(await readFile(dest,"utf8"),"vorhanden");
});
