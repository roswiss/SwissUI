import test from "node:test";
import assert from "node:assert/strict";
import { editScene, parseVector, nearestSegment } from "../src/canvas/vectorGeometry.mjs";

const layer = d => ({type:"path", d, fill:null, stroke:{color:"#1734EA",width:3}});
const run = (source, ...ops) => editScene({width:200,height:100,layers:[source]}, ops).layers[0];
const coords = points => points.map(p=>[p.x,p.y]);
const straight=layer("M 0 0 L 100 0 L 100 100");
const cubic=layer("M 0 0 C 5 120 90 100 100 0");

function cubicAt(a,b,t){
  const u=1-t;
  return ["x","y"].map(k=>a[k]*u**3+3*(a.out??a)[k]*u*u*t+3*(b.in??b)[k]*u*t*t+b[k]*t**3);
}

test("Relative Befehle, verkettete Koordinaten, Quadratik und mehrere Teilpfade",()=>{
  const original=layer("m 5 2.5 5 -.5 h 4 v 8 q 3 3 6 0 t6 0 z m1 2 C1 3 4 7 8 9 s5 2 10 1");
  const [first,second]=parseVector(original);
  assert.equal(first.closed,true);
  assert.deepEqual(coords(first.points),[[5,2.5],[10,2],[14,2],[14,10],[20,10],[26,10]]);
  assert.deepEqual(first.points[3].out,{x:16,y:12});
  assert.deepEqual(first.points[4].out,{x:22,y:8});
  assert.deepEqual(second.points[1].out,{x:12,y:11});
  assert.deepEqual(second.points[2].in,{x:13,y:11});
  assert.deepEqual(coords(second.points),[[6,4.5],[8,9],[18,10]]);
  assert.equal(original.network,undefined);
});

test("Bézierteilung bewahrt die Kurve bei 101 Stichproben",()=>{
  const split=run(cubic,{action:"split",t:.23});
  const [p,q]=parseVector(cubic)[0].points;
  const [start,mid,end]=parseVector(split)[0].points;
  for(let i=0;i<=100;i++){
    const t=i/100;
    const before=cubicAt(p,q,t);
    const after=t<=.23?cubicAt(start,mid,t/.23):cubicAt(mid,end,(t-.23)/.77);
    assert.ok(Math.hypot(before[0]-after[0],before[1]-after[1])<1e-10);
  }
  const click=cubicAt(p,q,.35);
  const hit=nearestSegment(parseVector(cubic),{x:click[0],y:click[1]});
  assert.ok(Math.abs(hit.t-.35)<1e-5);
  const restored=parseVector(run(split,{action:"delete",index:1}))[0];
  const [l,r]=restored.points;
  assert.ok(Math.abs(l.out.x-p.out.x)<1e-8 && Math.abs(r.in.y-q.in.y)<1e-8);
});

test("Glatter und gespiegelter Anfasser, Griff lösen, Ecke und Verschieben",()=>{
  const mirror=run(straight,{action:"mode",index:1,mode:"mirror"},
    {action:"handle",index:1,side:"out",x:125,y:26});
  const middle=parseVector(mirror)[0].points[1];
  assert.deepEqual(middle.in,{x:75,y:-26});
  assert.equal(middle.mode,"mirror");
  const moved=run(mirror,{action:"move",index:1,x:90,y:40});
  assert.deepEqual(parseVector(moved)[0].points[1].out,{x:115,y:66});
  const free=run(mirror,{action:"mode",index:1,mode:"free"},{action:"handle",index:1,side:"out",x:100,y:18});
  assert.deepEqual(parseVector(free)[0].points[1].in,middle.in);
  const corner=run(mirror,{action:"line",index:1});
  assert.equal(parseVector(corner)[0].points[1].out,undefined);
  const smooth=run(straight,{action:"mode",index:1,mode:"smooth"},
    {action:"handle",index:1,side:"out",x:110,y:0});
  const grip=parseVector(smooth)[0].points[1].in;
  assert.ok(Math.abs(grip.x-(100-100/3))<1e-6 && grip.y===0);
});

test("Das schliessende Segment unterstützt Kurven, Einfügen und Richtungswechsel",()=>{
  const shape=run(straight,{action:"close",closed:true},{action:"curve",index:2,c1:{x:10,y:80},c2:{x:15,y:10}});
  const first=parseVector(shape)[0];
  assert.deepEqual(first.points[0].in,{x:15,y:10});
  assert.equal(first.points.length,3);
  const middle=run(shape,{action:"split",index:2},{action:"reverse"},{action:"reverse"});
  const after=parseVector(middle)[0];
  assert.equal(after.points.length,4);
  assert.deepEqual([after.points[3].x,after.points[3].y],cubicAt(first.points[2],first.points[0],.5));
  assert.equal(parseVector(run(shape,{action:"close",closed:false}))[0].points[0].in,undefined);
});

test("Verzweigtes Netz verschiebt alle verbundenen Knoten nach Indexwechseln",()=>{
  const network=run(straight,{action:"branch",index:1,x:30,y:40},{action:"branch",path:1,x:60,y:90},
    {action:"split",index:0},{action:"move",path:2,x:20,y:20});
  const paths=parseVector(network);
  assert.deepEqual(network.network.joins,[[[0,2],[1,0],[2,0]]]);
  assert.equal(paths[0].points[2].link,paths[2].points[0].link);
  assert.deepEqual(paths.map((s,i)=>s.points[i?0:2].x),[20,20,20]);
  const released=run(network,{action:"unlink",path:1},{action:"move",path:1,x:80,y:70},
    {action:"delete",path:0,index:1},{action:"removePath",path:2});
  assert.deepEqual(parseVector(released).map((s,i)=>s.points[i?0:1].x),[20,80]);
  assert.equal(released.network,undefined);
});

test("Offene Enden verbinden, Zweige verschweissen und lösen",()=>{
  const second=run(straight,{action:"subpath",d:"M 30 5 L 30 25"},{action:"append",path:1,x:50,y:20});
  const connected=run(second,{action:"connect",index:0,targetPath:1,targetIndex:0});
  assert.deepEqual(coords(parseVector(connected)[0].points),[[100,100],[100,0],[0,0],[30,5],[30,25],[50,20]]);
  const web=run(second,{action:"connect",index:1,targetPath:1,targetIndex:1});
  assert.equal(parseVector(web).length,3);
  const welded=run(second,{action:"weld",index:1,targetPath:1,targetIndex:1});
  assert.deepEqual(welded.network.joins,[[[0,1],[1,1]]]);
  assert.equal(parseVector(welded)[1].points[1].x,100);
});

test("Geschlossene Pfade behalten auch verschweisste Endpunkte separat adressierbar",()=>{
  const linked=run(layer("M0 0 L30 0 L30 30 L0 30 Z"),{action:"weld",index:0,targetIndex:3},
    {action:"move",index:3,x:3,y:5});
  const arr=parseVector(linked)[0].points;
  assert.equal(arr.length,4);
  assert.equal(arr[0].link,arr[3].link);
  assert.deepEqual(coords(arr),[[3,5],[30,0],[30,30],[3,5]]);
});

test("Trennen und Wiederverbinden lässt Béziergriffe und Kurven intakt",()=>{
  const open=run(straight,{action:"mode",index:1,mode:"smooth"});
  const cut=run(open,{action:"cut",index:1});
  assert.equal(parseVector(cut).length,2);
  const joined=run(cut,{action:"connect",index:1,targetPath:1,targetIndex:0});
  assert.equal(joined.d,open.d);
  const closed=run(open,{action:"close",closed:true},{action:"curve",index:2});
  const opened=run(closed,{action:"cut",index:0});
  assert.equal(parseVector(opened)[0].points.length,4);
  const loop=run(opened,{action:"connect",targetIndex:3});
  assert.equal(loop.d,closed.d);
});

test("Umwandlung von Stern, Ellipse, Rechteck, Polygon und Linie",()=>{
  for(const [type,count] of [["star",10],["ellipse",4],["rect",8],["polygon",5],["line",2]]){
    const changed=run({type,radius:4,box:[2,3,20,40],stroke:straight.stroke},{action:"toPath"});
    const [path]=parseVector(changed);
    assert.equal(path.points.length,count,type);
    assert.equal(path.closed,type!=="line",type);
    assert.deepEqual(changed.stroke,straight.stroke);
  }
});

test("Masken aktualisieren ihre Indizes beim Entfernen von Ebenen",()=>{
  const scene={width:200,height:100,layers:[straight,cubic,{type:"ellipse"}]};
  const masked=editScene(scene,[{action:"clip",layer:1,source:2},{action:"removeLayer",layer:0}]);
  assert.equal(masked.layers[0].clipSource,1);
  assert.equal(scene.layers[1].clipSource,undefined);
  assert.throws(()=>editScene(masked,[{action:"clip",layer:1,source:0}]),/verschachtelt/);
  assert.throws(()=>editScene(masked,[{action:"removeLayer",layer:1}]),/Maskenverknüpfung/);
  assert.equal(editScene(masked,[{action:"clip",source:null}]).layers[0].clipSource,undefined);
});

test("Alle vier SVG-Bogenvarianten haben korrekten Mittelpunkt, Winkel und Laufrichtung",()=>{
  for(const large of [0,1])for(const sweep of [0,1]){
    const original=layer("M20 0 A20 20 0 "+large+" "+sweep+" 0 20");
    const converted=run(original,{action:"toPath"});
    assert.ok(!/[Aa]/.test(converted.d));
    const [path]=parseVector(converted), points=path.points;
    assert.equal(points.length,large?7:3);
    const center=large===sweep?20:0;
    assert.deepEqual(coords([points[0],points.at(-1)]),[[20,0],[0,20]]);
    for(let i=1;i<points.length;i++){
      const a=points[i-1], b=points[i];
      const cross=(a.x-center)*(b.y-center)-(a.y-center)*(b.x-center);
      assert.equal(Math.sign(cross),sweep?1:-1);
      for(let j=0;j<=100;j++){
        const [x,y]=cubicAt(a,b,j/100);
        assert.ok(Math.abs(Math.hypot(x-center,y-center)-20)<0.00009);
      }
    }
  }
});

test("Gedrehte relative Ellipsenbögen werden bis zu den Endpunkten in das lokale Achsensystem zurückgerechnet",()=>{
  const r=37*Math.PI/180, c=Math.cos(r), s=Math.sin(r);
  const x=140+80*c, y=100+80*s;
  const dx=-24*s-80*c, dy=24*c-80*s;
  const source=layer(["M",x,y,"a 80 24 37 0 1",dx,dy].join(" "));
  const points=parseVector(run(source,{action:"toPath"}))[0].points;
  assert.equal(points.at(-1).x,x+dx);
  assert.equal(points.at(-1).y,y+dy);
  for(let i=1;i<points.length;i++)for(let j=0;j<=100;j++){
    const [u,v]=cubicAt(points[i-1],points[i],j/100);
    const rx=((u-140)*c+(v-100)*s)/80, ry=((v-100)*c-(u-140)*s)/24;
    assert.ok(Math.abs(1-Math.hypot(rx,ry))<.0000043);
  }
});

test("Radienkorrektur, Nullradius, identische Endpunkte und aneinanderliegende Flags",()=>{
  const half=parseVector(layer("M0 0 A1 1 0 0 1 40 0"))[0].points;
  assert.ok(Math.abs(half[2].x-20)<1e-10);
  assert.equal(half[2].y,-20);
  const lines=run(layer("M1 2 a0 5 0 01 4 3 a5 5 0 11 0 0 A30 0 32 0 0 8 9"),{action:"toPath"});
  assert.equal(lines.d,"M 1 2 L 5 5 L 8 9");
  const compact=layer("M0 0 a20 20 0 0120 20 20 20 0 01-20 20");
  const long=layer("M0 0 A20 20 0 0 1 20 20 A20 20 0 0 1 0 40");
  assert.equal(run(compact,{action:"toPath"}).d,run(long,{action:"toPath"}).d);
  for(const d of ["M0 0 A20 20 0 2 1 20 20","M1 1 a2 2 0 01","M0 0 A2 2 0 0 -1 30 10"])
    assert.throws(()=>parseVector(layer(d)));
});

test("Kreis mit Radius 2048 bleibt bei 4004 Messpunkten innerhalb von 0.009 Szeneneinheiten",()=>{
  const points=parseVector(run(layer("M-2048 0 A2048 2048 0 0 1 2048 0"),{action:"toPath"}))[0].points;
  assert.equal(points.length,5);
  let max=0;
  for(let i=1;i<points.length;i++)for(let j=0;j<=1000;j++){
    max=Math.max(max,Math.abs(Math.hypot(...cubicAt(points[i-1],points[i],j/1000))-2048));
  }
  assert.ok(max<.009,"Grösste Abweichung "+max);
});

test("Q und T bleiben geometrisch exakt, S reflektiert nur nach C oder S",()=>{
  const [path]=parseVector(run(layer("M0 0 Q30 60 60 0 t60 0 S150 0 180 0 s40 30 60 0"),{action:"toPath"}));
  for(let i=0;i<=100;i++){
    const t=i/100;
    for(let segment=0;segment<2;segment++){
      const [x,y]=cubicAt(path.points[segment],path.points[segment+1],t);
      assert.ok(Math.abs(x-60*(t+segment))<1e-10);
      assert.ok(Math.abs(y-(segment?-1:1)*120*t*(1-t))<1e-10);
    }
  }
  assert.deepEqual(path.points[2].out,{x:120,y:0});
  assert.deepEqual(path.points[3].out,{x:210,y:0});
  assert.equal(path.points[1].mode,"mirror");
  assert.equal(path.points[2].mode,undefined);
  assert.equal(path.points[3].mode,"mirror");
  const grip=run(layer("M0 0 Q30 60 60 0 t60 0"),{action:"toPath"},
    {action:"handle",index:1,side:"out",x:90,y:-35});
  assert.deepEqual(parseVector(grip)[0].points[1].in,{x:30,y:35});
  const afterArc=parseVector(layer("M0 0A20 20 0 0 1 20 20 S25 25 30 20"))[0].points;
  assert.deepEqual(afterArc.at(-2).out,{x:20,y:20});
});

test("Kreispfad bleibt geschlossen und die erzeugten Griffe sind einzeln bearbeitbar",()=>{
  const source=layer("M20 0 a20 20 0 1 1 0 40 a20 20 0 1 1 0 -40 Z");
  const converted=run(source,{action:"toPath"});
  const [path]=parseVector(converted);
  assert.equal(path.closed,true);
  assert.equal(path.points.length,8);
  const edited=run(converted,{action:"handle",index:0,side:"in",x:0,y:1},
    {action:"move",index:0,x:21,y:1});
  assert.deepEqual(parseVector(edited)[0].points[0].in,{x:1,y:2});
  assert.equal(edited.stroke.color,source.stroke.color);
});

test("Fehlerhafte Stapel behalten die unveränderte Eingabe, unbekannte Pfade werden nicht gekürzt",()=>{
  const original=structuredClone(straight);
  for(const op of [{action:"delete",index:10},{action:"move",x:NaN,y:0},{action:"handle",side:"in",x:2,y:3},
    {action:"split",t:1},{action:"clip",source:0},{action:"blend",blend:"unknown"},{action:"xyz"}])
    assert.throws(()=>run(straight,{action:"move",x:80,y:45},op));
  assert.deepEqual(straight,original);
  for(const d of ["M0 0 L4 5 R8 8 0 0 1 10 20","M0 0L1 1 C0 2","M 1 2 L 3 4 Z !","M2 3 L4,"]){
    assert.throws(()=>run(layer(d),{action:"split"}));
  }
});
