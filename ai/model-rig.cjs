// Assimp scene -> compact skinning palettes shared by Canvas and Luau.
// Matrices are row-major, points use column vectors. Bake the hierarchy once,
// not the vertex positions. A clip thus scales with bones, not mesh size.
"use strict";
const identity=[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1];
const mul=(a,b)=>a.map((_,i)=>[0,1,2,3].reduce((s,j)=>s+a[(i&12)+j]*b[(j<<2)+(i%4)],0));
function inverse(m){
  const a=m.slice(),out=identity.slice();
  for(let i=0;i<4;i++){
    let k=i;
    for(let j=i+1;j<4;j++)if(Math.abs(a[4*j+i])>Math.abs(a[4*k+i]))k=j;
    if(Math.abs(a[4*k+i])<1e-12)throw Error("Nicht invertierbare Bindepose.");
    for(const t of [a,out])for(let j=0;j<4;j++)[t[4*k+j],t[4*i+j]]=[t[4*i+j],t[4*k+j]];
    const pivot=a[5*i];
    for(const t of [a,out])for(let j=0;j<4;j++)t[4*i+j]/=pivot;
    for(let r=0;r<4;r++)if(r!==i){
      const c=a[4*r+i];
      for(const t of [a,out])for(let j=0;j<4;j++)t[4*r+j]-=c*t[4*i+j];
    }
  }
  return out;
}
function sample(keys,time,quat=false){
  if(!keys?.length)throw Error("Unvollständiger Animationskanal.");
  let lo=0,hi=keys.length-1;
  if(time<=keys[lo][0])return keys[lo][1];
  if(time>=keys[hi][0])return keys[hi][1];
  while(hi-lo>1){const i=(hi+lo)>>1;if(keys[i][0]<=time)lo=i;else hi=i;}
  const [t,a]=keys[lo],[end,b]=keys[hi],amount=(time-t)/(end-t);
  let l=1-amount,r=amount;
  if(quat){
    const dot=a.reduce((s,v,i)=>s+v*b[i],0),theta=Math.acos(Math.min(1,Math.abs(dot)));
    if(theta>1e-5){l=Math.sin(l*theta)/Math.sin(theta);r=Math.sin(r*theta)/Math.sin(theta);}
    if(dot<0)r=-r;
  }
  return a.map((v,i)=>l*v+r*b[i]);
}
function transform(channel,time){
  const [w,x,y,z]=sample(channel.rotationkeys,time,true);
  const [a,b,c]=sample(channel.scalingkeys,time);
  const [u,v,t]=sample(channel.positionkeys,time);
  return [(1-2*y*y-2*z*z)*a,2*(x*y-z*w)*b,2*(x*z+y*w)*c,u,
    2*(x*y+z*w)*a,(1-2*x*x-2*z*z)*b,2*(y*z-x*w)*c,v,
    2*(x*z-y*w)*a,2*(y*z+x*w)*b,(1-2*x*x-2*y*y)*c,t,0,0,0,1];
}
function skeleton(doc){
  const bones=[],weights=[],nodes=new Map();
  const animated=(doc.animations||[]).filter(a=>a.duration>0&&a.channels?.length);
  function visit(node,parent){const ref={name:node.name,parent,transformation:node.transformation};nodes.set(node.name,ref);return ref;}
  function bind(mesh,offset,world){
    if(!animated.length||!mesh.bones?.length)return;
    const inv=inverse(world);
    for(const bone of mesh.bones){
      const bind=mul(bone.offsetmatrix,inv);
      let i=bones.findIndex(b=>b.name===bone.name&&b.bind.every((v,j)=>Math.abs(v-bind[j])<1e-6));
      if(i<0)i=bones.push({name:bone.name,bind})-1;
      if(bones.length>160)throw Error("Maximal 160 Gelenke je Modell.");
      for(const [id,w] of bone.weights){
        if(!Number.isInteger(id)||id<0||id>=mesh.vertices.length/3)throw Error("Ungültiger Gewichtsindex.");
        if(w>0)(weights[offset+id]??=[]).push([i+1,w]);
      }
    }
  }
  function bake(min,scale){
    if(!bones.length)return null;
    if(animated.length>32)throw Error("Maximal 32 Clips je Modell.");
    const norm=identity.slice();
    for(let i=0;i<3;i++){norm[5*i]=scale;norm[4*i+3]=-min[i]*scale-1.5;}
    const invert=inverse(norm);
    const base=bones.map(b=>mul(b.bind,invert));
    const count=Math.min(600,Math.floor(15000/(bones.length*animated.length))-1);
    const clips=animated.map((clip,ci)=>{
      const channels=new Map(clip.channels.map(c=>[c.name,c]));
      const duration=Math.max(1,Math.round(1000*clip.duration/(clip.tickspersecond||25)));
      if(duration>120000)throw Error("Clips auf maximal 120 Sekunden kürzen.");
      const frames=[],steps=Math.max(1,Math.min(count,Math.ceil(duration*.03)));
      for(let i=0;i<=steps;i++){
        const memo=new Map(),time=clip.duration*i/steps;
        function pose(node){
          if(!node)return norm;
          if(memo.has(node))return memo.get(node);
          const channel=channels.get(node.name);
          const matrix=mul(pose(node.parent),channel?transform(channel,time):node.transformation||identity);
          memo.set(node,matrix);
          return matrix;
        }
        const values=[];
        for(let j=0;j<bones.length;j++){
          const ref=nodes.get(bones[j].name);
          if(!ref)throw Error("Gelenk fehlt in der Hierarchie.");
          const mat=mul(pose(ref),base[j]);
          for(let k=0;k<12;k++)values.push(Math.round(mat[k]*1e5)/1e5);
        }
        frames.push(values);
      }
      return {name:(clip.name||"Clip "+(ci+1)).slice(0,100),duration,frames};
    });
    // Keep the bind hierarchy for export to local Roblox Pose transforms.
    // Geometry and inverse binds were normalised above, so remove the uniform
    // mesh scale from the orientation basis while retaining the pivot position.
    const parents=bones.map(b=>{
      for(let ref=nodes.get(b.name)?.parent;ref;ref=ref.parent){
        const index=bones.findIndex(other=>other.name===ref.name);
        if(index>=0)return index+1;
      }
      return 0;
    });
    const bind=bones.map(b=>{
      const matrix=mul(norm,inverse(b.bind)).slice(0,12);
      for(let c=0;c<3;c++){
        const len=Math.hypot(matrix[c],matrix[c+4],matrix[c+8]);
        for(let row=0;row<3;row++) matrix[4*row+c]/=len;
      }
      return matrix.map(v=>Math.round(v*1e6)/1e6);
    });
    return {bones:bones.map(b=>b.name.slice(0,120)),parents,bind,clips};
  }
  function influence(i){
    const list=weights[i]?.sort((a,b)=>b[1]-a[1]).slice(0,4)||[];
    const total=list.reduce((s,p)=>s+p[1],0);
    return list.flatMap(([j,w])=>[j,Math.round(w/total*1e6)/1e6]);
  }
  return {visit,bind,bake,influence};
}
module.exports={identity,mul,skeleton};
