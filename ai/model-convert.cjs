// Assimp only receives files explicitly selected in Canvas or provided to MCP.
"use strict";
const fs=require("node:fs");
const assimp=require("../app/node_modules/assimpjs");
const {MeshoptSimplifier}=require("../app/node_modules/meshoptimizer");
const check=(ok,msg)=>{if(!ok)throw Error(msg)};
const {identity,mul,skeleton}=require("./model-rig.cjs");
async function run(){
  const format=process.argv[2],limit=Number(process.argv[3]);
  const a=await assimp(),files=new a.FileList();
  const input=JSON.parse(fs.readFileSync(0,"utf8"));
  for(const f of input.files)files.AddFile(f.name,Buffer.from(f.data,"base64"));
  const result=a.ConvertFileList(files,"assjson");
  check(result.IsSuccess()&&result.FileCount()>0,"Geometrie nicht lesbar. Bei glTF die Puffer einbetten oder GLB verwenden.");
  const bytes=result.GetFile(0).GetContent();
  check(bytes.length<=80*1024*1024,"Modell vor dem Import verkleinern.");
  const doc=JSON.parse(Buffer.from(bytes).toString("utf8"));
  const vertices=[],triangles=[],groups=[],uv=[],maps=[],rig=skeleton(doc);
  let visited=0;
  function walk(node,transform,depth,parent){
    const tree=rig.visit(node,parent);
    check(++visited<=10000&&depth<128,"Zu viele verschachtelte Modellteile.");
    const t=mul(transform,node.transformation||identity);
    for(const index of node.meshes||[]){
      const mesh=doc.meshes[index],v=mesh.vertices,offset=vertices.length/3;
      check(v.length%3===0&&vertices.length+v.length<=4500000,"Zu viele Punkte im Ausgangsmodell.");
      const color=doc.materials?.[mesh.materialindex]?.properties?.find(m=>m.key==="$clr.diffuse")?.value;
      const tint=color&&color.length>=3?("#"+color.slice(0,3).map(x=>Math.round(255*Math.max(0,Math.min(1,x))).toString(16).padStart(2,"0")).join("")):null;
      rig.bind(mesh,offset,t);
      const coord=mesh.texturecoords?.[0], stride=mesh.numuvcomponents?.[0]||2;
      const ref=doc.materials?.[mesh.materialindex]?.properties?.find(p=>p.key==="$tex.file"&&[1,12].includes(p.semantic))?.value;
      for(let j=0;j<v.length;j+=3){
        if(coord){
          const t=stride*j/3;
          uv[offset+j/3]=[coord[t],1-coord[t+1]].map(n=>Math.round(n*1e6)/1e6);
          maps[offset+j/3]=ref||"";
        }
        for(const k of [0,4,8])vertices.push(t[k]*v[j]+t[k+1]*v[j+1]+t[k+2]*v[j+2]+t[k+3]);
        groups.push(tint);
      }
      for(const face of mesh.faces||[]){
        check(face.every(i=>Number.isInteger(i)&&i>=0&&i<v.length/3),"Ungültiger Punktindex.");
        for(let i=2;i<face.length;i++){
          check(triangles.length<4500000,"Zu viele Dreiecke im Ausgangsmodell.");
          triangles.push(offset+face[0],offset+face[i-1],offset+face[i]);
        }
      }
    }
    for(const child of node.children||[])walk(child,t,depth+1,tree);
  }
  walk(doc.rootnode,identity,0);
  check(triangles.length&&vertices.every(Number.isFinite),"Keine gültigen Dreiecke gefunden.");
  const min=[Infinity,Infinity,Infinity],max=min.map(n=>-n);
  vertices.forEach((v,i)=>{const k=i%3;min[k]=Math.min(v,min[k]);max[k]=Math.max(v,max[k]);});
  const span=Math.max(...max.map((v,i)=>v-min[i]));
  check(Number.isFinite(span)&&span>0,"Modell ohne Ausdehnung.");
  const skin=rig.bake(min,3/span);
  const xyz=new Float32Array(vertices.map((v,i)=>3*((v-min[i%3])/span-.5)));
  let ids=new Uint32Array(triangles);
  if(ids.length>Math.min(limit,1000)*3){
    await MeshoptSimplifier.ready;
    // STL and split normals often repeat vertices for every triangle.
    // Weld positions within a material so the simplifier sees adjacent triangles.
    const shared=new Map();
    for(let j=0;j<ids.length;j++){
      const index=ids[j], i=3*index;
      const key=[xyz[i],xyz[i+1],xyz[i+2],groups[index],uv[index],maps[index],skin&&rig.influence(index)].join("/");
      const prev=shared.get(key);
      if(prev===undefined)shared.set(key,index);
      else ids[j]=prev;
    }
    if(ids.length>limit*3)[ids]=MeshoptSimplifier.simplify(ids,xyz,3,limit*3,1,["Sparse"]);
    check(ids.length>0&&ids.length<=limit*3,"Das Modell ist zu komplex. Bitte in der 3D-Anwendung vereinfachen.");
  }
  function collect(ids,preview=false){
    const points=[],faces=[],colors=[],used=new Map();
    function map(i){
      if(!used.has(i)){
        used.set(i,points.length);
        points.push(Array.from(xyz.slice(3*i,3*i+3),x=>Math.round(x*100000)/100000));
      }
      return used.get(i);
    }
    for(let j=0;j<ids.length;j+=3){
      const f=[map(ids[j]),map(ids[j+1]),map(ids[j+2])];
      const [a,b,c]=f.map(i=>points[i]);
      const [x,y,z]=b.map((v,i)=>v-a[i]),[u,v,w]=c.map((v,i)=>v-a[i]);
      if(Math.hypot(y*w-z*v,z*u-x*w,x*v-y*u)<1e-10)continue;
      faces.push(f);colors.push(groups[ids[j]]||"#ffffff");
    }
    check(faces.length,"Keine Flächen mit gültiger Ausdehnung gefunden.");
    const mesh={points,faces};
    if(new Set(colors).size>1)mesh.colors=colors;
    if(!preview){
      const src=Array.from(used.keys());
      if(skin)mesh.rig={...skin,weights:src.map(rig.influence)};
      if(uv.length){
        mesh.uv=src.map(i=>uv[i]||[0,0]);
        mesh.maps=src.map(i=>uv[i]?maps[i]:null);
      }
    }
    return mesh;
  }
  const mesh=collect(ids);
  // Older clients may lack EditableMesh. Keep a small, optional geometric preview.
  if(mesh.faces.length>1000){
    await MeshoptSimplifier.ready;
    const [low]=MeshoptSimplifier.simplify(ids,xyz,3,480,1,["Sparse"]);
    if(low.length>0 && low.length<=3000)mesh.fallback=collect(low,true);
  }
  process.stdout.write(JSON.stringify({mesh,sourceFaces:triangles.length/3}));
}
run().catch(e=>{process.stderr.write(String(e.message).slice(0,260));process.exitCode=1});
