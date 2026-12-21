import { drawMock } from "./export";
import { isAsset, isSurface, isText, type Design, type Item } from "./layout";
import type { Slice, Source } from "./model";
import { channels, clamp, palette } from "./pixels";

function hex(rgb:number[]){
  return "#"+rgb.map(v=>clamp(Math.round(v),0,255).toString(16).padStart(2,"0")).join("");
}

// Je zwei innere Streifen messen, damit die Kontur die Endfarben nicht verfälscht.
export function gradient(p:Source,b:Item,axis:"x"|"y") {
  const ends=[.14,.86].map(pos=>{
    const values=[[],[],[]] as number[][];
    for(let j=2;j<=8;j++){
      const x=b.x+Math.floor(b.w*(axis==="x"?pos:j/10));
      const y=b.y+Math.floor(b.h*(axis==="y"?pos:j/10));
      for(let c=0;c<3;c++)values[c].push(p.data[(y*p.width+x)*4+c]);
    }
    return values.map(v=>v.sort((l,r)=>l-r)[3]);
  });
  const extrapolate=(i:number)=>hex(ends[i].map((c,k)=>c+(c-ends[1-i][k])*.14/.72));
  return {color:extrapolate(0),gradient:{axis,end:extrapolate(1)}};
}

function measure(source:Source,d:Design,items:Slice[]){
  const {width:w,height:h}=source;
  const img=drawMock(source,items,{...d,items},{w,h}).getContext("2d")!.getImageData(0,0,w,h).data;
  const bg=channels(d.background);
  let loss=0,count=0;
  for(let i=0;i<img.length;i+=4){
    const alpha=source.data[i+3]/255;
    let delta=0;
    for(let j=0;j<3;j++)delta+=Math.abs(Math.round(source.data[i+j]*alpha+bg[j]*(1-alpha))-img[i+j]);
    if(delta)count++;
    loss+=delta;
  }
  return {loss,count};
}

export async function fit(source:Source,parts:Slice[],design:Design){
  const d={...design,adaptive:false};
  const before=measure(source,d,parts);
  const improved=parts.slice();
  for(const [i,b] of parts.entries()){
    if(isAsset(b) || b.locked || b.w*b.h>900000 || b.w<3 || b.h<3) continue;
    if(i%4===0) await new Promise(resolve=>setTimeout(resolve,0));
    const bg=improved.find(p=>p.id===b.parent)?.color??d.background;
    const local={...d,rest:false,width:b.w,height:b.h,background:bg};
    const hidden=parts.filter(p=>p.parent===b.id);
    const samples:number[]=[];
    const stride=Math.max(1,Math.floor(Math.sqrt(b.w*b.h/5000)));
    for(let y=0;y<b.h;y+=stride)for(let x=0;x<b.w;x+=stride){
      if(hidden.some(p=>x+b.x>=p.x && x+b.x<p.x+p.w && y+b.y>=p.y && y+b.y<p.y+p.h))continue;
      samples.push(4*(y*b.w+x),4*((y+b.y)*source.width+x+b.x));
    }
    if(!samples.length) continue;
    let best=b,score=Infinity;
    function tryStyle(style:Partial<Slice>){
      const option={...best,...style};
      const trial={...option,x:0,y:0,parent:undefined};
      const data=drawMock(source,[trial],{...local,items:[trial]},{w:b.w,h:b.h})
        .getContext("2d")!.getImageData(0,0,b.w,b.h).data;
      let error=0;
      for(let k=0;k<samples.length;k+=2)for(let c=0;c<3;c++)
        error+=Math.abs(data[samples[k]+c]-source.data[samples[k+1]+c]);
      if(error<score){score=error;best=option;}
    }
    tryStyle({});
    if(isSurface(b)){
      const fill=palette(source,b)[0];
      if(fill)tryStyle({color:fill,gradient:undefined});
      if(b.kind!=="label"){
        tryStyle(gradient(source,b,"x"));
        tryStyle(gradient(source,b,"y"));
      }
      const edge=palette(source,b,true)[0];
      if(edge)for(const width of [1,2,3])tryStyle({outline:{width,color:edge}});
      for(const r of [0,.08,.16,.28,.5])tryStyle({radius:Math.min(100,Math.round(Math.min(b.w,b.h)*r))});
    }
    if(isText(b)){
      const base=b.fontSize??16;
      for(const fontSize of [base-3,base-1,base,base+1,base+3])if(fontSize>=8 && fontSize<=96)tryStyle({fontSize});
      for(const family of ["system-ui","Arial"] as const)
        for(const weight of [400,600,800] as const)tryStyle({weight,family});
    }
    if(score<Infinity)improved[i]=best;
  }
  // Erst das gesamte Rendering einschliesslich Überlagerungen entscheidet.
  const after=measure(source,d,improved);
  const accept=after.loss<before.loss && after.count<=before.count;
  return {before,after:accept?after:before,items:accept?improved:parts,accept};
}
