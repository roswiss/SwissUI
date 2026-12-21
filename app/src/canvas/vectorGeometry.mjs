// Reine Geometrie für Browser und MCP. Die SVG-Geometrie bleibt die Renderquelle,
// "network" speichert nur die Verbindungen und das Verhalten der Anfasser.
function check(ok, message) {
  if (!ok) throw Error(message);
}
const coord = n => Number.isFinite(n) && Math.abs(n) <= 1e6;
const copy = ({x, y}) => ({x, y});
const same = (a, b) => a.x === b.x && a.y === b.y;
const mix = (a,b,t) => ({x:a.x+(b.x-a.x)*t, y:a.y+(b.y-a.y)*t});
const length = (a,b) => Math.hypot(a.x-b.x,a.y-b.y);
const modes = ["free","smooth","mirror"];
const wrong = "Pfad nicht vollständig lesbar. Koordinaten und SVG-Befehle prüfen.";

// SVG 2, B.2.4–5. Im Einheitskreis wird die halbe Sehne durch (u,v)
// beschrieben. Die beiden möglichen Mittelpunkte liegen senkrecht dazu.
// https://www.w3.org/TR/SVG2/implnote.html#ArcConversionEndpointToCenter
function arc(points, end, rx, ry, degrees, large, sweep) {
  let start=points.at(-1);
  if(same(start,end))return start;
  if(!rx||!ry){points.push(end);return end;}
  rx=Math.abs(rx); ry=Math.abs(ry);
  const phi=(degrees%360)*Math.PI/180, cos=Math.cos(phi), sin=Math.sin(phi);
  const dx=(start.x-end.x)/2, dy=(start.y-end.y)/2;
  const u=(cos*dx+sin*dy)/rx, v=(cos*dy-sin*dx)/ry;
  const chord=Math.hypot(u,v);
  check(chord>0 && Number.isFinite(chord),wrong);
  const ux=u/chord, uy=v/chord, r=Math.min(1,chord);
  if(chord>1){rx*=chord;ry*=chord;}
  const offset=(large===sweep?-1:1)*Math.sqrt((1-r)*(1+r));
  const mx=offset*uy, my=-offset*ux;
  const cx=(start.x+end.x)/2+cos*rx*mx-sin*ry*my;
  const cy=(start.y+end.y)/2+sin*rx*mx+cos*ry*my;
  const angle=Math.atan2(uy*r-my,ux*r-mx);
  const small=2*Math.asin(r);
  const span=(sweep?1:-1)*(large?2*Math.PI-small:small);
  // Bei einem Radius bis 2048 ergibt ein 45°-Teilstück weniger als
  // 0.009 Szeneneinheiten radiale Abweichung. Grössere Bögen feiner teilen.
  const limit=Math.PI/4/Math.max(1,(Math.max(rx,ry)/2048)**(1/6));
  const count=Math.max(1,Math.ceil(Math.abs(span)/limit-1e-12));
  check(Number.isFinite(count)&&count<=64,"Bogen ausserhalb des editierbaren Koordinatenbereichs");
  const step=span/count, k=4/3*Math.tan(step/4);
  function tangent(p,t,scale) {
    const x=-rx*Math.sin(t), y=ry*Math.cos(t);
    return {x:p.x+scale*(cos*x-sin*y),y:p.y+scale*(sin*x+cos*y)};
  }
  for(let i=0;i<count;i++){
    const from=angle+i*step, to=angle+(i+1)*step;
    const x=rx*Math.cos(to),y=ry*Math.sin(to);
    const next=i===count-1?end:{x:cx+cos*x-sin*y,y:cy+sin*x+cos*y,mode:"smooth"};
    start.out=tangent(start,from,k);
    next.in=tangent(next,to,-k);
    check([start.out,next,next.in].every(p=>coord(p.x)&&coord(p.y)),wrong);
    points.push(next);
    start=next;
  }
  return end;
}

function read(svg) {
  check(typeof svg === "string" && svg.length <= 524288, wrong);
  const value = /[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/y;
  let offset=0, command="", previous="", path, lastQuadratic, p={x:0,y:0};
  const paths=[];
  const skip=()=>{ while(offset<svg.length && /\s/.test(svg[offset])) offset++; };
  function separator() {
    skip();
    if(svg[offset]===","){
      offset++; skip();
      check(offset<svg.length && /[+\-.\d]/.test(svg[offset]), wrong);
    }
  }
  function number() {
    value.lastIndex=offset;
    const token=value.exec(svg);
    check(token && coord(+token[0]), wrong);
    offset=value.lastIndex;
    separator();
    return +token[0];
  }
  function flag() {
    // SVG erlaubt direkt aufeinanderfolgende Flags, z.B. "0 0110 30".
    const bit=svg[offset++];
    check(bit==="0"||bit==="1","Bogen-Flags müssen 0 oder 1 sein");
    separator();
    return bit==="1";
  }
  skip();
  while(offset<svg.length){
    if (/[a-z]/i.test(svg[offset])) { command=svg[offset++]; skip(); }
    const kind=command.toUpperCase(), rel=command!==kind;
    check(command && "MLHVCSQTAZ".includes(kind) && (kind==="M" || path), wrong);
    const x=()=>number()+(rel?p.x:0), y=()=>number()+(rel?p.y:0);
    const pair=()=>({x:x(),y:y()});
    if(kind==="M"){
      p=pair();
      path={points:[p],closed:false};
      paths.push(path);
      command=rel?"l":"L";
    } else if(kind==="Z"){
      const first=path.points[0];
      if(path.points.length>2 && same(p,first)){
        first.in=p.in;
        path.points.pop();
      }
      path.closed=true;
      p=first;
      path=undefined;
      command="";
    } else if(kind==="A"){
      const rx=number(),ry=number(),rotation=number(),large=flag(),sweep=flag();
      p=arc(path.points,pair(),rx,ry,rotation,large,sweep);
    } else {
      let end;
      if(kind==="C" || kind==="S"){
        const reflected=kind==="S"&&(previous==="C"||previous==="S");
        const a=kind==="C"?pair():reflected?mix(p.in,p,2):copy(p);
        if(reflected)p.mode="mirror";
        const b=pair();
        end=pair(); p.out=a; end.in=b;
      } else if(kind==="Q" || kind==="T"){
        const reflected=kind==="T"&&(previous==="Q"||previous==="T");
        const q=kind==="Q"?pair():reflected?mix(lastQuadratic,p,2):copy(p);
        if(reflected)p.mode="mirror";
        end=pair(); p.out=mix(p,q,2/3); end.in=mix(end,q,2/3); lastQuadratic=q;
      } else {
        end=kind==="H"?{x:x(),y:p.y}:kind==="V"?{x:p.x,y:y()}:pair();
      }
      path.points.push(end);
      p=end;
    }
    check(coord(p.x)&&coord(p.y), wrong);
    previous=kind;
  }
  check(paths.length && paths.every(s=>s.points.length>=2),wrong);
  return paths;
}

function resolve(paths, ref) {
  const [part,index]=ref;
  const p=Number.isInteger(part) && Number.isInteger(index) && paths[part]?.points[index];
  check(p,"Unbekannter Teilpfad oder Punkt");
  return p;
}
export function parseVector(layer) {
  check(layer.type==="path","Pfad auswählen");
  const paths=read(layer.d);
  for(const group of layer.network?.joins??[]){
    check(Array.isArray(group) && group.length>=2, "Ungültige Knotenverbindung");
    const first=resolve(paths,group[0]);
    const link=Symbol();
    for (const ref of group) {
      const node=resolve(paths,ref);
      check(!node.link && same(node,first),"Verknüpfte Knoten müssen an derselben Position liegen");
      node.link=link;
    }
  }
  for(const ref of layer.network?.modes??[]){
    check(modes.includes(ref[2]),"Unbekannter Griffmodus");
    resolve(paths,ref).mode=ref[2];
  }
  return paths;
}

function write(layer,paths) {
  const groups=new Map(), settings=[], commands=[];
  const xy=p=>{
    check(coord(p.x)&&coord(p.y),"Koordinate ausserhalb des zulässigen Bereichs");
    return p.x+" "+p.y;
  };
  function edge(a,b,close=false) {
    if(a.out||b.in)commands.push("C",xy(a.out??a),xy(b.in??b),xy(b));
    // Der Parser fasst einen expliziten Rückweg vor Z mit dem Startpunkt zusammen.
    // Auch bei verschweissten Enden bleibt so der letzte Knoten adressierbar.
    else if(!close || same(a,b))commands.push("L",xy(b));
  }
  paths.forEach(({points,closed},k)=>{
    points.forEach((p,i)=>{
      if(i===0)commands.push("M",xy(p));
      else edge(points[i-1],p);
      if(p.link){
        if(!groups.has(p.link))groups.set(p.link,[]);
        groups.get(p.link).push([k,i]);
      }
      if(p.mode && p.mode!=="free")settings.push([k,i,p.mode]);
    });
    if(closed) {edge(points.at(-1),points[0],true);commands.push("Z");}
  });
  layer.d=commands.join(" ");
  const joins=[...groups.values()].filter(refs=>refs.length>1);
  if(joins.length||settings.length)layer.network={joins,modes:settings};
  else delete layer.network;
}

function relocate(paths,node,to){
  check(coord(to.x)&&coord(to.y),"Koordinate x/y fehlt");
  const dx=to.x-node.x,dy=to.y-node.y;
  for(const path of paths)for(const p of path.points) if(p===node||(node.link&&p.link===node.link)){
    for(const grip of [p.in,p.out])if(grip){grip.x+=dx;grip.y+=dy;}
    p.x=to.x;p.y=to.y;
  }
}
function reverse(path){
  path.points.reverse();
  for(const p of path.points)[p.in,p.out]=[p.out,p.in];
}
function split(path,index,t){
  check(Number.isFinite(t)&&t>0&&t<1,"Teilung t muss zwischen 0 und 1 liegen");
  const a=path.points[index], b=path.points[index+1]??(path.closed?path.points[0]:null);
  check(b,"Kein nachfolgendes Segment");
  let mid;
  if(!a.out&&!b.in)mid=mix(a,b,t);
  else {
    // de Casteljau erhält die Kurve exakt, auch am Übergang zum ersten Punkt.
    const p=mix(a,a.out??a,t),q=mix(a.out??a,b.in??b,t),r=mix(b.in??b,b,t);
    const left=mix(p,q,t),right=mix(q,r,t);
    mid={...mix(left,right,t),in:left,out:right,mode:"smooth"};
    a.out=p; b.in=r;
    if(a.mode==="mirror")a.mode="smooth";
    if(b.mode==="mirror")b.mode="smooth";
  }
  path.points.splice(index+1,0,mid);
}

function linked(p) {
  p.link??=Symbol();
  return {...copy(p),link:p.link};
}
// War der gelöschte Punkt eine reine Teilung derselben kubischen Kurve,
// können die äusseren Griffe aus den Tangentenlängen zurückgerechnet werden.
function restoreSplit(a,mid,b){
  if(!a?.out||!mid.in||!mid.out||!b?.in)return;
  const left=length(mid,mid.in), right=length(mid,mid.out);
  if(left<1e-9||right<1e-9)return;
  const t=left/(left+right);
  const start={...a,out:mix(a,a.out,1/t)},end={...b,in:mix(b,b.in,1/(1-t))};
  const points=[{...start},{...end}];
  split({points},0,t);
  if([length(points[1],mid),length(points[1].in,mid.in),length(points[1].out,mid.out)].every(d=>d<1e-7)){
    a.out=start.out;
    b.in=end.in;
  }
}
function connect(paths,path,p,other,q) {
  check(p!==q,"Zwei unterschiedliche Punkte wählen");
  const first=path.points[0]===p, last=path.points.at(-1)===p;
  const start=other.points[0]===q,end=other.points.at(-1)===q;
  if(!path.closed&&!other.closed&&(first||last)&&(start||end)){
    if(path===other){
      check(path.points.length>2,"Zum Schliessen werden drei Punkte benötigt");
      path.closed=true;
      if(same(p,q)){
        const tip=path.points.pop();
        const origin=path.points[0];
        origin.in=tip.in;
        combineLinks(paths,origin,tip);
      }
    }else{
      if(first)reverse(path);
      if(end)reverse(other);
      if(same(p,q)){
        p.out=q.out;
        combineLinks(paths,p,q);
        other.points.shift();
      }
      path.points=path.points.concat(other.points);
      paths.splice(paths.indexOf(other),1);
    }
  }else{
    check(!same(p,q),"Für Punkte an derselben Position Verschweissen wählen");
    paths.push({points:[linked(p),linked(q)],closed:false});
  }
}

function combineLinks(paths,p,q){
  const id=p.link??Symbol(),before=q.link;
  if(before)for(const a of paths)for(const b of a.points)if(b.link===before)b.link=id;
  p.link=q.link=id;
}

function cut(paths,path,i){
  const nodes=path.points;
  check(path.closed || (i>0&&i<nodes.length-1),"Einen inneren Knoten zum Trennen wählen");
  const p=nodes[i],first={...copy(p),out:p.out};
  delete p.out;
  delete p.mode;
  if(path.closed){
    path.points=[first,...nodes.slice(i+1),...nodes.slice(0,i+1)];
    path.closed=false;
  }else{
    const points=[first,...nodes.splice(i+1)];
    paths.splice(paths.indexOf(path)+1,0,{points,closed:false});
  }
}

function handle(p,side,position,otherExists){
  check(side==="in"||side==="out","Anfasser in oder out wählen");
  check(coord(position.x)&&coord(position.y),"Anfasser braucht x/y");
  const opposite=side==="in"?"out":"in";
  p[side]=copy(position);
  if(!otherExists||!p.mode||p.mode==="free")return;
  const distance=length(p,position);
  if(p.mode==="mirror")p[opposite]=mix(position,p,2);
  else if(distance>0)p[opposite]=mix(p,position,-length(p,p[opposite]??position)/distance);
}

function changeGeometry(layer,op){
  const paths=parseVector(layer);
  const k=op.path??0, i=op.index??0;
  const p=resolve(paths,[k,i]), path=paths[k], points=path.points;
  const prev=points[i-1]??(path.closed?points.at(-1):null);
  const next=points[i+1]??(path.closed?points[0]:null);
  switch(op.action){
    case "move": relocate(paths,p,op); break;
    case "handle":
      check(op.side==="in"?prev:next,"Kein Segment für diesen Anfasser");
      handle(p,op.side,op,op.side==="in"?next:prev);
      break;
    case "mode": {
      check(modes.includes(op.mode),"Griffmodus muss free, smooth oder mirror sein");
      p.mode=op.mode;
      if(p.mode==="free")break;
      const a=prev??p,b=next??p,d=length(a,b);
      check(d>0,"Keine eindeutige Tangente");
      const left=length(a,p)/3,right=length(b,p)/3;
      const span=(left+right)/2;
      const offset=r=>({x:p.x+(b.x-a.x)*r/d,y:p.y+(b.y-a.y)*r/d});
      if(prev)p.in=offset(p.mode==="mirror"&&next?-span:-left);
      if(next)p.out=offset(p.mode==="mirror"&&prev?span:right);
      break;
    }
    case "curve":
      check(next,"Kein nachfolgendes Segment");
      p.out=op.c1?copy(op.c1):p.out??mix(p,next,1/3);
      next.in=op.c2?copy(op.c2):next.in??mix(p,next,2/3);
      if(op.c1)p.mode="free";
      if(op.c2)next.mode="free";
      break;
    case "line":
      check(next,"Kein nachfolgendes Segment");
      delete p.out; delete next.in; delete p.mode; delete next.mode;
      break;
    case "split":split(path,i,op.t??.5);break;
    case "delete":
      check(points.length>(path.closed?3:2),"Zu wenige Punkte im Teilpfad");
      restoreSplit(prev,p,next);
      points.splice(i,1);
      if(!path.closed){delete points[0].in;delete points.at(-1).out;}
      break;
    case "append":
      check(!path.closed,"Zuerst den Teilpfad öffnen");
      points.push(copy(op));break;
    case "close":
      check(typeof op.closed==="boolean","closed als Wahrheitswert erwartet");
      check(!op.closed||points.length>=3,"Zum Schliessen werden drei Punkte benötigt");
      path.closed=op.closed;
      if(!path.closed){delete points[0].in;delete points.at(-1).out;}
      break;
    case "reverse":reverse(path);break;
    case "cut":cut(paths,path,i);break;
    case "removePath":
      check(paths.length>1,"Letzter Teilpfad darf nicht gelöscht werden");
      paths.splice(k,1);break;
    case "subpath":paths.push(...read(op.d));break;
    case "branch":
      check(!same(p,op),"Abzweigung braucht einen zweiten Punkt");
      paths.push({points:[linked(p),copy(op)],closed:false});break;
    case "unlink":delete p.link;break;
    case "connect": case "weld":{
      const q=resolve(paths,[op.targetPath??k,op.targetIndex]);
      if(op.action==="connect")connect(paths,path,p,paths[op.targetPath??k],q);
      else {
        check(p!==q,"Anderen Zielpunkt wählen");
        relocate(paths,q,p);
        combineLinks(paths,p,q);
      }
      break;
    }
    default:throw Error("Unbekannte Vektoraktion");
  }
  write(layer,paths);
}

// Grundformen in editierbare Pfade umwandeln. Bei Ellipsen und Ecken
// bilden vier kubische Bögen die Kreisabschnitte mit einer Abweichung <0.03% ab.
function outline(layer,scene) {
  const [x,y,w,h]=layer.box??[0,0,scene.width,scene.height];
  const right=x+w,bottom=y+h;
  const points=[];
  const add=(x,y)=>points.push({x,y});
  if(layer.type==="star"||layer.type==="polygon"){
    const star=layer.type==="star";
    const n=(layer.sides??5)*(star?2:1);
    check(Number.isInteger(n)&&n>=3&&n<=512,"Ungültige Eckenzahl");
    for(let i=0;i<n;i++){
      const angle=2*Math.PI*i/n-Math.PI/2, r=star&&i%2?layer.inner??.48:1;
      add(x+w/2*(1+r*Math.cos(angle)),y+h/2*(1+r*Math.sin(angle)));
    }
  }else if(layer.type==="line"){add(x,y);add(right,bottom);}
  else if(layer.type==="ellipse"||layer.type==="rect"){
    const r=layer.radius??0;
    check(coord(r)&&r>=0&&w>0&&h>0,"Nur einheitliche Eckenradien und positive Seitenlängen werden umgewandelt");
    const rx=layer.type==="ellipse"?w/2:Math.min(r,w/2,h/2);
    const ry=layer.type==="ellipse"?h/2:rx;
    const k=4*(Math.SQRT2-1)/3;
    if(!rx){add(x,y);add(right,y);add(right,bottom);add(x,bottom);}
    else{
      const corners=[
        [right-rx,y,rx,0,right,y+ry,0,-ry],
        [right,bottom-ry,0,ry,right-rx,bottom,rx,0],
        [x+rx,bottom,-rx,0,x,bottom-ry,0,ry],
        [x,y+ry,0,-ry,x+rx,y,-rx,0]
      ];
      for(const [ax,ay,dx,dy,bx,by,ex,ey] of corners){
        const prev=points.at(-1);
        if(!prev||length(prev,{x:ax,y:ay})>1e-9)add(ax,ay);
        points.at(-1).out={x:ax+k*dx,y:ay+k*dy};
        if(length(points[0],{x:bx,y:by})<1e-9)points[0].in={x:bx+k*ex,y:by+k*ey};
        else points.push({x:bx,y:by,in:{x:bx+k*ex,y:by+k*ey}});
      }
    }
  }else throw Error("Nur Grundformen sind umwandelbar");
  const closed=layer.type!=="line";
  if(!closed)layer.fill=null;
  layer.type="path";
  delete layer.radius; delete layer.inner; delete layer.sides;
  write(layer,[{points,closed}]);
}

// Die Bearbeitung eines bestehenden Dokuments arbeitet nur auf Kopien.
// Ein ungültiger Schritt verwirft den ganzen Stapel.
export function editScene(scene, edits) {
  check(scene && Array.isArray(scene.layers) && scene.layers.length, "Vektorszene fehlt");
  check(Array.isArray(edits)&&edits.length>=1&&edits.length<=128,"1 bis 128 Vektoränderungen erwartet");
  const layers=scene.layers.slice();
  for(const op of edits){
    check(op && typeof op.action==="string","Aktion fehlt");
    const index=op.layer??0;
    check(Number.isInteger(index)&&layers[index],"Unbekannte Vektorebene");
    const layer={...layers[index]};
    layers[index]=layer;
    switch(op.action){
      case "toPath":
        if(layer.type==="path")write(layer,parseVector(layer));
        else outline(layer,scene);
        break;
      case "blend":
        check(["union","subtract","intersect","exclude","source-over"].includes(op.blend),"Unbekannte boolesche Verknüpfung");
        layer.blend=op.blend;
        break;
      case "rule":
        check(["nonzero","evenodd"].includes(op.rule),"Unbekannte Füllregel");
        layer.rule=op.rule;
        break;
      case "clip":{
        if(op.source===null){delete layer.clipSource;delete layer.clip;break;}
        check(Number.isInteger(op.source)&&op.source!==index&&layers[op.source],"Andere Ebene für die Maske wählen");
        check(layers[op.source].clipSource==null&&!layers.some(v=>v.clipSource===index),
          "Masken dürfen nicht ineinander verschachtelt werden");
        layer.clipSource=op.source;
        delete layer.clip;
        break;
      }
      case "addLayer":
        check(layers.length<128&&["path","star","polygon","line","rect","ellipse"].includes(op.shape?.type),
          "Ungültige Form oder Ebenenlimit erreicht");
        check(op.shape.clipSource==null,"Maske erst nach dem Einfügen setzen");
        layers.push({...op.shape});break;
      case "removeLayer":{
        check(layers.length>1,"Letzte Ebene darf nicht gelöscht werden");
        check(!layers.some(v=>v.clipSource===index),"Zuerst Maskenverknüpfung lösen");
        layers.splice(index,1);
        for(let i=0;i<layers.length;i++)if(layers[i].clipSource>index)
          layers[i]={...layers[i],clipSource:layers[i].clipSource-1};
        break;
      }
      default:changeGeometry(layer,op);
    }
  }
  return {...scene,layers};
}

// Dem nächstgelegenen Segment die Parameterposition zuordnen. Lokales
// Verfeinern verhindert sichtbare Sprünge beim Doppelklick auf Bézierkurven.
export function nearestSegment(paths, point) {
  let best;
  for(const [path,{points,closed}] of paths.entries()){
    for(let index=0;index<points.length-(closed?0:1);index++){
      const a=points[index],b=points[(index+1)%points.length];
      const curve=a.out||b.in;
      function distance(t){
        if(!curve)return length(mix(a,b,t),point);
        const u=1-t,c=a.out??a,d=b.in??b;
        return Math.hypot(...["x","y"].map(k=>a[k]*u**3+3*c[k]*u*u*t+3*d[k]*u*t*t+b[k]*t**3-point[k]));
      }
      const count=curve?32:1;
      let nearest=0;
      for(let j=1;j<=count;j++)if(distance(j/count)<distance(nearest))nearest=j/count;
      let lo=Math.max(0,nearest-1/count),hi=Math.min(1,nearest+1/count);
      for(let j=0;j<24;j++){
        const left=(2*lo+hi)/3,right=(lo+2*hi)/3;
        if(distance(left)<distance(right))hi=right;
        else lo=left;
      }
      const t=(lo+hi)/2, d=distance(t);
      if(!best||d<best.distance)best={path,index,t,distance:d};
    }
  }
  return best;
}
