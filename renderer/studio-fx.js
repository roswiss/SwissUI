// Studio effects for both the design surface and deterministic offscreen renders.
(() => {
  "use strict";
  const TAU = 2 * Math.PI, rad = Math.PI / 180;
  const clamp = (n, a=0, b=1) => Math.max(a, Math.min(b,n));
  const mod = x => x - Math.floor(x);
  const rng = seed => () => ((seed = (Math.imul(1664525,seed) + 1013904223) >>> 0) / 4294967296);
  const active = new WeakMap();
  function overlay(el, type) {
    const part = document.createElement(type);
    Object.assign(part.style, {position:"absolute", inset:0, width:"100%", height:"100%", borderRadius:"inherit", pointerEvents:"none"});
    el.insertBefore(part, el.querySelector(":scope > :not([data-studio-fx])"));
    part.dataset.studioFx = "";
    return part;
  }
  function material(el, m) {
    const part = overlay(el,"div"), angle = m.light + "deg", w = Math.round(3 + 35*m.roughness);
    const layers = {
      glass:"linear-gradient("+angle+",#ffffff66,transparent 48%,#ffffff12),"+m.color+"40",
      metal:"linear-gradient("+angle+",#101820cc,#ffffffb0 17%,#11162677 "+(48-w/2)+"%,#fff 48%,#fcfdff99 "+(48+w/2)+"%,#0c1428bb 82%,#fff7),"+m.color,
      fabric:"repeating-linear-gradient(45deg,#0002,transparent 2px,#fff2 3px),repeating-linear-gradient(-45deg,#fff2,#0002 2px,transparent 4px),"+m.color,
      plastic:"linear-gradient("+angle+",#fffb,transparent "+(20+w)+"%,#0002 78%,#0006),"+m.color
    };
    const gloss = (1-m.roughness)*.8;
    Object.assign(part.style, {background:layers[m.preset],opacity:m.opacity,
      boxShadow:"inset 0 1px 1px rgba(255,255,255,"+gloss+"), inset 0 -2px 4px #0002"});
    if(m.preset==="glass") el.style.backdropFilter="blur("+(m.blur*m.opacity)+"px) saturate("+(100+40*m.opacity)+"%)";
  }
  function texture(el,p) {
    const tile=document.createElement("canvas");
    const s=clamp(Math.floor(p.spacing),3,160), d=clamp(p.size,1,s);
    const noise=p.pattern==="noise", period=noise?192:s*(p.pattern==="checker"?2:1);
    tile.width=tile.height=period;
    const g=tile.getContext("2d"), mid=s/2;
    g.fillStyle=p.color;
    if(noise) {
      const random=rng(p.seed);
      for(let i=0;i<period*period*3/s;i++) {
        g.globalAlpha=random();
        g.fillRect(Math.floor(random()*period),Math.floor(random()*period),d,d);
      }
    } else if(p.pattern==="dots"){
      g.arc(mid,mid,d/2,0,TAU);g.fill();
    } else if(p.pattern==="checker"){
      g.fillRect(0,0,s,s);g.fillRect(s,s,s,s);
    } else if(p.pattern==="crosses"){
      g.fillRect(.15*s,mid-d/2,.7*s,d);g.fillRect(mid-d/2,.15*s,d,.7*s);
    } else {
      g.fillRect(0,0,s,d);
      if(p.pattern==="grid")g.fillRect(0,0,d,s);
    }
    const wrap=overlay(el,"div");
    wrap.style.overflow="hidden";
    const sheet=document.createElement("div");
    const diag=Math.ceil(Math.hypot(parseFloat(el.style.width),parseFloat(el.style.height)));
    Object.assign(sheet.style,{position:"absolute",left:"50%",top:"50%",width:diag+"px",height:diag+"px",
      backgroundImage:"url("+tile.toDataURL()+")",transform:"translate(-50%,-50%) rotate("+p.angle+"deg)",opacity:p.opacity});
    wrap.appendChild(sheet);
  }
  function particles(g,w,h,p,t) {
    const random=rng(p.seed), time=t*.001*p.speed, mode=p.preset;
    g.fillStyle=p.color;
    for(let i=0;i<Math.min(500,p.count);i++){
      const start=random(), depth=.25+.75*random(), phase=random()*TAU, x=random();
      const cycle=mod(start+time*depth*(mode==="sparks"?.48:.12)), blink=.5+.5*Math.cos(phase+time*(2+depth));
      const size=p.size*depth;
      g.save();
      g.globalAlpha=p.opacity*depth*(mode==="glitter"?blink:Math.min(1,Math.sin(cycle*Math.PI)*4));
      g.translate(w*mod(x+time*p.wind*.09+Math.sin(time+phase)*.015),
        h*(mode==="sparks"?1-cycle:mode==="glitter"?start:cycle));
      g.beginPath();
      if(mode==="leaves"){
        g.rotate(phase+time*2);
        g.moveTo(0,-size);g.quadraticCurveTo(size,0,0,size);g.quadraticCurveTo(-size,0,0,-size);
      } else if(mode==="sparks"){
        g.rotate(p.wind);g.ellipse(0,0,size*.23,size*1.9,0,0,TAU);
      } else if(mode==="glitter"){
        g.rotate(phase+time*.35);
        for(let j=0;j<8;j++){const r=j%2?size*.26:size;g.lineTo(Math.cos(j*Math.PI/4)*r,Math.sin(j*Math.PI/4)*r);}
      } else g.arc(0,0,size*.55,0,TAU);
      g.fill();g.restore();
    }
  }

  // Closed polygon meshes in world coordinates. Z points toward the camera.
  // Precomputed joint palettes keep playback in sync with the Luau renderer.
  function skin(m,faces,t){
    const data=m.mesh, rig=data.rig, clip=rig.clips[m.clip??0];
    let ms=(m.startMs??0)+(m.playing===false?0:t*(m.speed??1));
    if(m.loop!==false&&m.playing!==false)ms%=clip.duration;
    const f=clamp(ms/clip.duration)*(clip.frames.length-1), index=Math.min(clip.frames.length-2,Math.floor(f));
    const a=clip.frames[index],b=clip.frames[index+1],blend=f-index;
    const matrices=a.map((x,i)=>x+(b[i]-x)*blend);
    for(let i=0;i<data.points.length;i++){
      const weights=rig.weights[i];
      if(!weights.length)continue;
      const [x,y,z]=data.points[i],out=faces.points[i];
      out.fill(0);
      for(let j=0;j<weights.length;j+=2){
        let pos=(weights[j]-1)*12;
        for(let axis=0;axis<3;axis++,pos+=4)
          out[axis]+=weights[j+1]*(matrices[pos]*x+matrices[pos+1]*y+matrices[pos+2]*z+matrices[pos+3]);
      }
    }
  }
  function mesh(m){
    const faces=[], body=m.color, trim=m.accent, dark="#18213A", windows="#466786";
    const face=(v,color)=>faces.push({v,color});
    function loft(x,y,z,width,height,depth,c,top=1,shift=0){
      const points=[];
      for(const k of [-1,1])for(const [i,j] of [[-1,-1],[1,-1],[1,1],[-1,1]])
        points.push([x+i*width*(k===1?top:1)/2+(k===1?shift:0),y+k*height/2,z+j*depth/2]);
      for(const ids of [[0,1,2,3],[7,6,5,4],[0,4,5,1],[1,5,6,2],[2,6,7,3],[3,7,4,0]])
        face(ids.map(i=>points[i]),c);
    }
    if(m.model==="custom"&&m.mesh){
      const data=m.mesh;
      faces.points=data.points.map(p=>p.slice());
      const decode=t=>({...t,pixels:Uint8Array.from(atob(t.rgba),c=>c.charCodeAt(0))});
      if(data.texture)faces.texture=decode(data.texture);
      if(data.pbr){
        faces.pbr=Object.fromEntries(Object.entries(data.pbr).map(([key,t])=>[key,decode(t)]));
        faces.texture??={width:1,height:1,pixels:[1,3,5].map(i=>parseInt(body.slice(i,i+2),16)).concat(255)};
      }
      data.faces.forEach((ids,i)=>faces.push({v:ids.map(index=>faces.points[index]),
        uv:faces.texture&&ids.map(index=>data.uv[index]),color:data.colors?.[i]||body}));
    } else if(m.model==="avatar"){
      loft(0,1.25,0,1.04,1,.98,trim);
      loft(0,.1,0,1.42,1.25,.8,body);
      loft(0,1.76,0,1.14,.25,1.08,body);
      loft(0,1.63,.55,1.16,.1,.6,body);
      for(const k of [-1,1]){
        loft(k*.36,-1.13,0,.66,1.2,.72,dark);
        loft(k*.36,-1.68,.07,.68,.25,.92,trim);
        loft(k*1,.18,0,.55,1.05,.77,body);
        loft(k*1,-.48,0,.5,.36,.7,trim);
        loft(k*.18,1.23,.501,.08,.15,.03,dark);
      }
    } else if(m.model==="vehicle"){
      loft(0,-.15,0,4.4,.74,1.9,body,.94);
      loft(-.15,.5,0,2.9,.6,1.74,windows,.62,-.16);
      loft(-.31,.83,0,1.91,.12,1.8,body);
      loft(0,-.57,0,4.36,.15,1.95,dark);
      loft(2.19,-.26,0,.05,.2,.94,dark);
      for(const k of [-1,1]){
        loft(2.142,.01,k*.66,.06,.18,.46,trim);
        loft(-2.14,.01,k*.63,.06,.17,.54,"#FF3333");
        loft(-.4,.5,k*.88,.12,.6,.06,body);
        loft(.5,.34,k*.99,.31,.13,.23,body);
        loft(-.79,.05,k*.978,.29,.07,.04,dark);
        loft(1.66,.229,k*.15,.83,.025,.19,trim);
        loft(0,-.32,k*.96,2,.08,.02,trim);
        for(const x of [-1.42,1.42]){
          const wheel=(r,z)=>Array.from({length:16},(_,i)=>[x+r*Math.cos(i*TAU/16),-.52+r*Math.sin(i*TAU/16),z*k]);
          const outer=wheel(.49,1.09),inner=wheel(.49,.72);
          face(inner,dark);face(outer,dark);
          outer.forEach((v,i)=>{const j=(i+1)%16;face([v,outer[j],inner[j],inner[i]],dark);});
          face(wheel(.31,1.10),"#CFD8EF");face(wheel(.16,1.11),dark);face(wheel(.08,1.12),trim);
        }
      }
    } else {
      const ring=(r,y)=>Array.from({length:8},(_,i)=>[r*Math.cos(i*TAU/8),y,r*Math.sin(i*TAU/8)]);
      const a=ring(1.42,.45),b=ring(.88,1.13);
      face(b,trim);
      a.forEach((v,i)=>{const j=(i+1)%8;face([v,a[j],b[j],b[i]],i%2?body:trim);face([a[j],v,[0,-1.52,0]],body);});
    }
    return faces;
  }
  // Tangent-space shading. UV rows run downwards, OpenGL normal Y runs upwards.
  function materialShader(maps,uv,u,v,n){
    const unit=a=>{const d=Math.hypot(...a)||1;return a.map(k=>k/d)};
    const N=unit(n.map(k=>k*Math.sign(n[2])));
    const ds=uv[1][0]-uv[0][0],dt=uv[1][1]-uv[0][1],es=uv[2][0]-uv[0][0],et=uv[2][1]-uv[0][1];
    const sign=Math.sign(ds*et-dt*es);
    const T=unit(u.map((k,i)=>sign*(k*et-v[i]*dt)));
    const B=unit([N[1]*T[2]-N[2]*T[1],N[2]*T[0]-N[0]*T[2],N[0]*T[1]-N[1]*T[0]]);
    if(B.reduce((a,k,i)=>a+k*sign*(u[i]*es-v[i]*ds),0)<0)for(let j=0;j<3;j++)B[j]*=-1;
    const index=(t,x,y)=>4*(Math.floor(x*t.width)+Math.floor(y*t.height)*t.width);
    const read=(t,x,y,def)=>t?t.pixels[index(t,x,y)]/255:def;
    return (out,i,base,offset,s,r)=>{
      const x=s-Math.floor(s),y=r-Math.floor(r);
      let nx=N[0],ny=N[1],nz=N[2];
      if(maps.normal&&sign){
        const p=maps.normal.pixels,k=index(maps.normal,x,y);
        const a=p[k]/127.5-1,b=p[k+1]/127.5-1,c=p[k+2]/127.5-1;
        nx=T[0]*a+B[0]*b+nx*c;ny=T[1]*a+B[1]*b+ny*c;nz=T[2]*a+B[2]*b+nz*c;
        const d=Math.sqrt(nx*nx+ny*ny+nz*nz)||1;
        nx/=d;ny/=d;nz/=d;
      }
      const rough=read(maps.roughness,x,y,.58),metal=read(maps.metalness,x,y,0);
      const ao=read(maps.ao,x,y,1),glow=read(maps.emissive,x,y,0);
      const nl=Math.max(0,-nx*.45+ny*.78+nz*.44),nv=Math.max(.001,nz);
      const nh=Math.min(1,Math.max(0,-nx*.265+ny*.46+nz*.847));
      const a2=Math.max(.001,rough**4),k=(rough+1)**2/8;
      const distribution=a2/(Math.PI*(nh*nh*(a2-1)+1)**2);
      const spec=distribution*nl/(4*(nv*(1-k)+k)*(nl*(1-k)+k));
      const env=(.72+.28*ny)*(1-.47*rough);
      for(let j=0;j<3;j++){
        const albedo=(base[offset+j]/255)**2.2;
        const f=.04*(1-metal)+albedo*metal;
        const diffuse=albedo*(1-metal)*(.43+.98*nl);
        const linear=ao*(diffuse+f*env*(1+j*.09))+f*spec+1.5*albedo*glow;
        out[i+j]=255*linear**(1/2.2);
      }
    };
  }
  function project(g,w,h,m,faces,yaw,pitch){
    const sy=Math.sin(yaw*rad),cy=Math.cos(yaw*rad),sp=Math.sin(pitch*rad),cp=Math.cos(pitch*rad);
    const scale=m.zoom*(m.model==="vehicle"?Math.min(w/5.7,h/3.75):Math.min(w,h)/(m.model==="item"?3.55:4.5));
    const transform=([x,y,z])=>[x*cy+z*sy, y*cp-(z*cy-x*sy)*sp,y*sp+(z*cy-x*sy)*cp];
    // Depth per pixel keeps intersecting parts (wheel arches, hubs, glass) in front.
    const ratio=Math.min(2,840/Math.max(w,h));
    const W=Math.max(1,Math.round(w*ratio)),H=Math.max(1,Math.round(h*ratio));
    if(!faces.buffer){
      const off=document.createElement("canvas"); off.width=W;off.height=H;
      const ctx=off.getContext("2d"),image=ctx.createImageData(W,H);
      faces.buffer={off,ctx,image,depth:new Float32Array(W*H)};
    }
    const {off,ctx,image,depth}=faces.buffer;
    depth.fill(0);image.data.fill(0);
    function triangle(a,b,c,rgb,uv,light,shader){
      const ax=a[0],ay=a[1],bx=b[0]-ax,by=b[1]-ay,cx=c[0]-ax,cy=c[1]-ay;
      const det=bx*cy-cx*by;
      if(Math.abs(det)<1e-6)return;
      const left=Math.max(0,Math.floor(Math.min(ax,b[0],c[0]))),right=Math.min(W-1,Math.ceil(Math.max(ax,b[0],c[0])));
      const bottom=Math.min(H-1,Math.ceil(Math.max(ay,b[1],c[1])));
      for(let y=Math.max(0,Math.floor(Math.min(ay,b[1],c[1])));y<=bottom;y++){
        for(let x=left;x<=right;x++){
          const u=((x-ax)*cy-(y-ay)*cx)/det, v=((y-ay)*bx-(x-ax)*by)/det;
          if(u < -1e-7 || v < -1e-7 || u+v>1.0000001)continue;
          const i=y*W+x,z=(1-u-v)*a[2]+u*b[2]+v*c[2];
          if(z<depth[i])continue;
          if(uv){
            // Perspective-correct barycentric interpolation of UVs across the triangle.
            const tex=faces.texture,px=tex.pixels;
            const wa=(1-u-v)*a[2]/z,wb=u*b[2]/z,wc=v*c[2]/z;
            const s=wa*uv[0][0]+wb*uv[1][0]+wc*uv[2][0],r=wa*uv[0][1]+wb*uv[1][1]+wc*uv[2][1];
            const offset=4*(Math.floor((s-Math.floor(s))*tex.width)+Math.floor((r-Math.floor(r))*tex.height)*tex.width);
            if(!px[offset+3])continue;
            depth[i]=z;
            if(shader)shader(image.data,4*i,px,offset,s,r);
            else for(let j=0;j<3;j++)image.data[4*i+j]=px[offset+j]*light;
            image.data[4*i+3]=px[offset+3];
            continue;
          }
          depth[i]=z;
          image.data[i*4]=rgb[0];image.data[i*4+1]=rgb[1];image.data[i*4+2]=rgb[2];image.data[i*4+3]=255;
        }
      }
    }
    for(const f of faces){
      const pts=f.v.map(transform),[a,b,c]=pts;
      const u=b.map((n,i)=>n-a[i]),v=c.map((n,i)=>n-a[i]);
      const nx=u[1]*v[2]-u[2]*v[1],ny=u[2]*v[0]-u[0]*v[2],nz=u[0]*v[1]-u[1]*v[0];
      const light=.65+.58*Math.max(0,(-nx*.45+ny*.78+nz*.44)*Math.sign(nz)/Math.hypot(nx,ny,nz));
      const rgb=[1,3,5].map(i=>Math.round(clamp(parseInt(f.color.slice(i,i+2),16)*light,0,255)));
      const projected=pts.map(([x,y,z])=>{
        const k=13/(13-z);
        return [W/2+x*k*scale*ratio,H/2-y*k*scale*ratio,k];
      });
      const shader=faces.pbr&&materialShader(faces.pbr,f.uv,u,v,[nx,ny,nz]);
      for(let i=2;i<projected.length;i++)triangle(projected[0],projected[i-1],projected[i],rgb,f.uv,light,shader);
    }
    ctx.putImageData(image,0,0);g.drawImage(off,0,0,w,h);
  }
  function chart(g,w,h,p,t,index) {
    const progress=p.duration?1-(1-clamp(t/p.duration))**3:1;
    const vals=p.values, n=vals.length;
    const amount=i=>clamp(vals[i]/p.max)*progress;
    const pen=Math.min(p.stroke,w*.4,h*.4);
    g.lineCap=g.lineJoin="round";
    g.lineWidth=pen;
    if(p.type==="progress"||p.type==="ring"){
      for(const track of [true,false]){
        const value=track?1:amount(0);
        g.beginPath();g.strokeStyle=track?p.track:p.color;
        if(!value)continue;
        if(p.type==="ring")g.arc(w/2,h/2,(Math.min(w,h)-pen)/2, -TAU/4,TAU*(value-.25));
        else {g.moveTo(pen/2,h/2);g.lineTo(pen/2+(w-pen)*value,h/2);}
        g.stroke();
      }
    } else if(p.type==="bars") {
      const space=w/n, width=space*.68;
      const bar=(x,height,c)=>{g.beginPath();g.fillStyle=c;g.roundRect(x,h-height,width,height,Math.min(width,height)*.38);g.fill();};
      for(let i=0;i<n;i++){
        bar((i+.16)*space,h,p.track);
        bar((i+.16)*space,h*amount(i),i===index?"white":p.color);
      }
    } else {
      const x=i=>pen/2+i*(w-pen)/(n-1),y=i=>h-pen/2-amount(i)*(h-pen);
      g.beginPath();g.strokeStyle=p.color;
      for(let i=0;i<n;i++)g.lineTo(x(i),y(i));
      g.stroke();g.lineTo(w,h);g.lineTo(0,h);g.closePath();
      const fill=g.createLinearGradient(0,0,0,h);fill.addColorStop(0,p.color+"88");fill.addColorStop(1,p.track+"11");g.fillStyle=fill;g.fill();
      if(index>=0){g.beginPath();g.fillStyle="white";g.arc(x(index),y(index),pen,0,TAU);g.fill();}
    }
    if(index>=0){
      const label=(p.labels[index]?p.labels[index]+"  ":"")+vals[index];
      g.font="bold "+clamp(h*.22,10,16)+"px system-ui";
      const box=Math.min(w,g.measureText(label).width+16), x=clamp(w*(index+.5)/n-box/2,0,w-box);
      g.fillStyle="#09142eee";g.beginPath();g.roundRect(x,0,box,Math.min(h,24),6);g.fill();
      g.fillStyle="white";g.textAlign="center";g.textBaseline="middle";g.fillText(label,x+box/2,Math.min(h,24)/2,Math.max(1,box-6));
    }
  }
  function ease(x,[a,b,c,d]){
    if(x<=0||x>=1)return x;
    const bez=(t,p,q)=>3*t*(1-t)*((1-t)*p+t*q)+t*t*t;
    let lo=0,hi=1;
    for(let j=0;j<16;j++){const m=(lo+hi)/2;if(bez(m,a,c)<x)lo=m;else hi=m;}
    return bez((lo+hi)/2,b,d);
  }
  function pose(el,anim,ms){
    const keys=anim.frames, duration=keys.at(-1).ms;
    let t=clamp(ms,0,duration);
    if(anim.loop && ms!==duration){
      t=ms%duration;
      if(anim.alternate&&Math.floor(ms/duration)%2)t=duration-t;
    }
    let i=1;
    while(i<keys.length-1&&t>keys[i].ms)i++;
    const a=keys[i-1],b=keys[i],r=ease((t-a.ms)/(b.ms-a.ms),anim.curve);
    const get=(k,d=0)=>(a[k]??d)*(1-r)+(b[k]??d)*r;
    el.style.transform="translate("+get("x")+"px,"+get("y")+"px) rotate("+get("rotation")+"deg) scale("+Math.max(0,get("scale",1))+")";
    el.style.opacity=clamp(get("opacity",1));
  }

  // The renderer flattens positions to document space. Wrap the complete subtree once.
  function group(parent,id,box){
    const wrap=document.createElement("div");
    wrap.dataset.fxGroup=id;
    Object.assign(wrap.style,{position:"absolute",width:"0",height:"0",left:"0",top:"0",
      transformOrigin:(box.x+box.w/2)+"px "+(box.y+box.h/2)+"px"});
    parent.appendChild(wrap);
    return wrap;
  }
  function mount(host,settings,opts){
    const prev=active.get(host);
    if(prev)cancelAnimationFrame(prev.raf);
    active.delete(host);
    if(!settings)return;
    const live=opts.fxLive===true, interactive=opts.fxInteractive===true;
    const autoplay=interactive&&!matchMedia("(prefers-reduced-motion: reduce)").matches;
    const state={raf:0,items:[],playing:interactive,views:new Map()};
    active.set(host,state);
    const now=performance.now();
    function add(id,draw,duration,rest=0){
      if(!live){draw(opts.fxTimeMs??rest);return;}
      const old=prev?.playing===interactive&&prev.items.find(it=>it.id===id&&it.duration===duration);
      const start=old?old.start:now;
      state.items.push({id,draw,duration,start,paused:!autoplay,position:rest});
    }
    for(const el of host.querySelectorAll("[data-fx-group]")){
      const id=el.dataset.fxGroup,a=settings[id]?.timeline;
      if(a?.frames?.length>=2)add(id,t=>pose(el,a,t),a.loop?Infinity:a.frames.at(-1).ms,a.loop?0:a.frames.at(-1).ms);
    }
    let budget=16000000;
    for(const el of host.querySelectorAll("[data-rui-id]")){
      const id=el.dataset.ruiId,fx=settings[id];
      if(!fx)continue;
      const w=parseFloat(el.style.width),h=parseFloat(el.style.height);
      if(!(w>0&&h>0))continue;
      if(fx.material)material(el,fx.material);
      if(fx.texture)texture(el,fx.texture);
      for(const kind of ["particles","model","chart"]){
        const p=fx[kind];
        if(!p||budget<1024)continue;
        const c=overlay(el,"canvas");
        c.dataset.studioFx=kind;
        const ratio=Math.min(devicePixelRatio||1.5,Math.sqrt(Math.min(3000000,budget)/(w*h)),4096/w,4096/h);
        c.width=Math.max(1,Math.round(w*ratio));c.height=Math.max(1,Math.round(h*ratio));
        budget-=c.width*c.height;
        const g=c.getContext("2d");
        g.scale(c.width/w,c.height/h);
        let draw, duration=Infinity, rest=0, time=0;
        const redraw=()=>{g.clearRect(0,0,w,h);draw(time);};
        if(kind==="particles")draw=t=>particles(g,w,h,p,t);
        if(kind==="chart"){
          let sel=-1;
          draw=t=>chart(g,w,h,p,t,sel);duration=rest=p.duration;
          if(p.interactive&&interactive){
            c.style.pointerEvents="auto";c.style.cursor="crosshair";
            const highlight=e=>{
              const r=c.getBoundingClientRect(),x=clamp((e.clientX-r.left)/r.width);
              sel=p.type==="bars"?Math.min(p.values.length-1,Math.floor(x*p.values.length)):
                  p.type==="line"?Math.round(x*(p.values.length-1)):0;
              c.setAttribute("aria-label",((p.labels[sel]||"")+" "+p.values[sel]).trim());redraw();
            };
            c.onpointerenter=c.onpointermove=c.onpointerdown=highlight;
            c.onpointerleave=()=>{sel=-1;redraw();};
          }
        }
        if(kind==="model"){
          const faces=mesh(p),view=prev?.views.get(id)??{dx:0,dy:0};
          state.views.set(id,view);
          const clip=p.mesh?.rig?.clips[p.clip??0];
          draw=t=>{
            if(clip)skin(p,faces,t);
            project(g,w,h,p,faces,p.yaw+view.dx+t*.001*p.spin,clamp(p.pitch+view.dy,-85,85));
          };
          if(!p.spin){
            if(!clip||p.playing===false)duration=0;
            else if(p.loop===false)duration=(clip.duration-(p.startMs??0))/(p.speed??1);
          }
          if(p.drag&&interactive){
            Object.assign(c.style,{cursor:"grab",pointerEvents:"auto",touchAction:"none"});
            c.onpointerdown=e=>{if(!c.isConnected)return;c.setPointerCapture(e.pointerId);c.style.cursor="grabbing";};
            c.onpointermove=e=>{
              if(!c.hasPointerCapture(e.pointerId))return;
              view.dx+=e.movementX*.7;view.dy=clamp(view.dy+e.movementY*.5,-85-p.pitch,85-p.pitch);redraw();
            };
            c.onlostpointercapture=()=>{c.style.cursor="grab";};
          }
        }
        add(id,t=>{time=t;redraw();},duration,rest);
      }
    }
    function tick(stamp){
      if(!host.isConnected||active.get(host)!==state)return;
      let running=false;
      for(const it of state.items){
        if(it.finished)continue;
        const t=it.paused?it.position:Math.max(0,stamp-it.start);
        it.draw(t);
        it.finished=it.paused||t>=it.duration;
        if(!it.finished)running=true;
      }
      if(running)state.raf=requestAnimationFrame(tick);
    }
    state.seek=(id,ms,play)=>{
      cancelAnimationFrame(state.raf);
      const stamp=performance.now();
      for(const it of state.items)if(it.id===id){
        it.start=stamp-ms;it.paused=!play;it.position=ms;it.finished=false;
      }
      tick(stamp);
    };
    if(live)tick(now);
  }

  let audio;
  function sound(p,event) {
    if(!p?.[event]||!p.volume||!window.AudioContext)return;
    audio??=new AudioContext();
    if(audio.state==="suspended")audio.resume().catch(()=>{});
    const base={soft:480,arcade:660,bell:860,wood:290}[p.preset];
    const len=event==="hover"?.065:event==="menu"?.23:.12;
    const t=audio.currentTime;
    (event==="menu"?[1,1.5]:[event==="hover"?1.32:1]).forEach((ratio,i)=>{
      const o=audio.createOscillator(),gain=audio.createGain(),start=t+i*.075;
      o.type=p.preset==="arcade"?"square":p.preset==="wood"?"triangle":"sine";
      o.frequency.setValueAtTime(base*ratio,start);
      o.frequency.exponentialRampToValueAtTime(base*ratio*(p.preset==="bell"?1.005:.72),start+len);
      gain.gain.setValueAtTime(.0001,start);
      gain.gain.exponentialRampToValueAtTime(Math.max(.0001,p.volume*(o.type==="square"?.1:.26)),start+.008);
      gain.gain.exponentialRampToValueAtTime(.0001,start+len);
      o.connect(gain).connect(audio.destination);o.start(start);o.stop(start+len+.01);
    });
  }
  window.SwissUIFx={mount,group,sound,seek:(host,id,ms,play)=>active.get(host)?.seek(id,ms,play)};
})();
