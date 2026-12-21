import { bound, type Pixels } from "./pixels.ts";
import type { Box } from "./layout.ts";
import { defaults, detect } from "./detect.ts";
import { iou } from "./scene.ts";

export type SymbolMark = {
  motif?:"friends"|"shop"; box: Box; cx:number; cy:number; color:number[]; detail:Float32Array; smooth:Float32Array; spread:number;
};
const mid=(a:Box,b:Box)=>Math.hypot(a.x+a.w/2-b.x-b.w/2,a.y+a.h/2-b.y-b.h/2);
const size=(a:Box)=>Math.max(a.w,a.h);

type Piece=Box & {fill:number};
// Helle Teilformen gehören oft zusammen. Ein Kreis allein ist noch
// keine Lupe und ein Korb ohne die beiden Räder ist schwer erkennbar.
function compositeSymbols(p:Pixels,parts:Piece[]){
  const groups:(Box & {motif:"friends"|"shop"})[]=[];
  const cx=(b:Box)=>b.x+b.w/2;
  const near=(a:number,b:number,f:number)=>Math.abs(a/b-1)<f;
  for(const a of parts) {
    if(a.w<15 || a.h<12)continue;
    const neighbours=parts.filter(b=>b!==a && b.y>=a.y-a.h*.22 &&
      b.y<a.y+a.h*1.6 && Math.abs(cx(a)-cx(b))<a.w*1.1);
    const join=(motif:"friends"|"shop",...rest:Piece[])=>{
      const shapes=[a,...rest];
      const x=Math.min(...shapes.map(b=>b.x)),y=Math.min(...shapes.map(b=>b.y));
      const w=Math.max(...shapes.map(b=>b.x+b.w))-x,h=Math.max(...shapes.map(b=>b.y+b.h))-y;
      const side=Math.max(w,h)*1.2;
      groups.push({...bound({x:x+(w-side)/2,y:y+(h-side)/2,w:side,h:side},p),motif});
    };
    if(a.w>a.h && a.w<a.h*1.7 && a.fill>.38){
      const wheels=neighbours.filter(b=>b.fill>.54 && near(b.h,b.w,.25) && b.w>a.w*.11 &&
        b.w<a.w*.29 && b.y>=a.y+a.h*.96 && b.y<a.y+a.h*1.22 && Math.abs(cx(a)-cx(b))<a.w*.51);
      if(wheels.length===2 && near(wheels[0].w,wheels[1].w,.24) &&
        Math.abs(wheels[0].y-wheels[1].y)<wheels[0].h*.38 &&
        near(Math.abs(cx(wheels[1])-cx(wheels[0])),a.w*.51,.32))join("shop",...wheels);
    }
    if(!near(a.w,a.h,.17) || a.fill<.27 || a.fill>.88)continue;
    const shoulders=neighbours.find(b=>near(b.w,a.w*1.55,.22) && near(b.h,a.h*.86,.3) &&
      Math.abs(cx(a)-cx(b))<a.w*.16 && near(b.y-a.y,a.h*1.12,.16));
    if(!shoulders)continue;
    const sides=neighbours.filter(b=>Math.abs(cx(a)-cx(b))>a.w*.67 && near(b.w,a.w*.52,.34) &&
      near(b.h,a.h*.76,.23) && Math.abs(a.y+a.h/2-b.y-b.h/2)<a.h*.24);
    const outline=neighbours.find(b=>b.fill<.42 && near(b.h,a.h*1.9,.18) &&
      near(b.w,a.w*.71,.29) && Math.abs(cx(b)-cx(a))>a.w*.7 && Math.abs(a.y-b.y)<a.h*.2);
    if(sides.length===2 && (cx(sides[0])-cx(a))*(cx(sides[1])-cx(a))<0)
      join("friends",shoulders,...sides);
    else if(outline && a.fill<.57)join("friends",shoulders,outline);
  }
  return groups;
}

// Extra Helligkeitsstufen trennen auch helle Tasten auf lebhaften Hintergründen.
// Ein gemeinsamer Stapel begrenzt den Speicherbedarf auf fünf Byte je Messpunkt.
function components(p:Pixels) {
  const step=Math.max(1,Math.ceil(Math.max(p.width,p.height)/2200));
  const w=Math.ceil(p.width/step),h=Math.ceil(p.height/step),len=w*h;
  const mask=new Uint8Array(len),queue=new Int32Array(len);
  const parts:Piece[]=[];
  const spots:Box[]=[],crosses:Box[]=[],pluses:Box[]=[];
  const min=Math.max(14,Math.round(Math.min(p.width,p.height)*.018));
  const max=Math.min(256,Math.min(p.width,p.height)*.32);
  const visit=(k:number)=>{
    if (mask[k]) {queue[tail++]=k;mask[k]=0;}
  };
  let tail=0;
  for (let pass=0;pass<6;pass++) {
    for(let y=0,k=0;y<h;y++) for(let x=0;x<w;x++,k++) {
      const offset=4*step*(p.width*y+x);
      const r=p.data[offset],g=p.data[offset+1],b=p.data[offset+2];
      if(p.data[offset+3]<96)continue;
      const light=Math.max(r,g,b);
      if(pass===0?light>156:pass===1?light<40:pass===2?Math.min(r,g,b)>182:
        pass===3?light>94:pass===4?Math.min(r,g,b)>132:light<108)mask[k]=1;
    }
    for(let k=0;k<len;k++){
      if (!mask[k])continue;
      tail=0;visit(k);
      let l=w,t=h,r=0,b=0;
      for(let i=0;i<tail;i++){
        const v=queue[i],x=v%w,y=(v-x)/w;
        if(x<l)l=x;if(y<t)t=y;if(x>r)r=x;if(y>b)b=y;
        if(x)visit(v-1);if(x<w-1)visit(v+1);if(y)visit(v-w);if(y<h-1)visit(v+w);
      }
      const bw=r-l+1,bh=b-t+1,fill=tail/(bw*bh);
      if(pass===2 && parts.length<1200 && Math.min(bw,bh)*step>=6 && Math.max(bw,bh)*step<145 && fill>.19)
        parts.push({x:l*step,y:t*step,w:bw*step,h:bh*step,fill});
      if(fill<.19 || bw<bh*.6 || bh<bw*.6 || Math.max(bw,bh)*step>max)continue;
      const a=bound({x:l*step,y:t*step,w:bw*step,h:bh*step},p);
      if((pass===2 || pass===4) && a.x>p.width*.52 && a.y<p.height*.44 && bw*step>=7 && bh*step>=8 &&
        fill<.76 && bw>bh*.66 && bw<bh*1.2) {
        // Ein X belegt alle vier Diagonalarme und lässt die Seitenmitten frei.
        let along=0;const ends=[0,0,0,0];
        for(let j=0;j<tail;j++){
          const px=queue[j]%w;
          const x=(px-l+.5)/bw-.5,y=((queue[j]-px)/w-t+.5)/bh-.5;
          if(Math.abs(Math.abs(x)-Math.abs(y))<.215)along++;
          if(Math.abs(x)>.2 && Math.abs(y)>.2)ends[+(x>0)+2*+(y>0)]++;
        }
        if(along>tail*.84 && ends.every(n=>n>tail*.052))crosses.push(a);
      }
      if(pass===2 && bw>=9 && bh>=9 && bw>=bh*.8 && bh>=bw*.8 && fill<.64 && fill>.23) {
        let onAxis=0;
        const ends=[0,0,0,0];
        for(let j=0;j<tail;j++) {
          const px=queue[j]%w;
          const x=(px-l+.5)/bw-.5,y=((queue[j]-px)/w-t+.5)/bh-.5;
          if(Math.min(Math.abs(x),Math.abs(y))<.145)onAxis++;
          if(Math.abs(x)>.27)ends[+(x>0)]++;
          if(Math.abs(y)>.27)ends[2+ +(y>0)]++;
        }
        if(onAxis>=tail*.92 && ends.every(n=>n>=tail*.065))pluses.push(a);
      }
      if(Math.min(bw,bh)*step>=min && fill>.35 && spots.length<720)spots.push(a);
    }
  }
  return {spots,crosses,pluses,compound:compositeSymbols(p,parts)};
}

const side=18;
export function describe(p:Pixels,b:Box):SymbolMark|undefined {
  // Unabhängige Normierung des inneren Motivs verhindert, dass ein gleicher
  // runder Rahmen stärker gewichtet wird als das eigentliche Piktogramm.
  const detail=new Float32Array(side*side),smooth=new Float32Array(side*side),color=[0,0,0];
  let lum=0,squares=0;
  for(let y=0,k=0;y<side;y++)for(let x=0;x<side;x++,k++){
    // Flächen mitteln, damit ein dünner Strich beim Verkleinern nicht
    // zwischen den Messpunkten verschwindet.
    for(let sub=0;sub<5;sub++) {
      let value=0;
      const u=b.x+(.06+(x+(sub===4?.5:.25+.5*(sub&1)))*.88/side)*b.w-.5;
      const v=b.y+(.06+(y+(sub===4?.5:.25+.5*(sub>>1)))*.88/side)*b.h-.5;
      const px=Math.floor(u),py=Math.floor(v),dx=u-px,dy=v-py;
      const i=(py*p.width+px)*4,j=i+p.width*4;
      for(let c=0;c<3;c++) {
        const a=((p.data[i+c]*(1-dx)+p.data[i+4+c]*dx)*(1-dy)+(p.data[j+c]*(1-dx)+p.data[j+4+c]*dx)*dy);
        if(sub===4)color[c]+=a;
        value+=a*(c===1?.5:.25);
      }
      if(sub===4){
        detail[k]=value;
        lum+=value;squares+=value*value;
      } else smooth[k]+=value/4;
    }
  }
  const n=side*side;
  const spread=Math.sqrt(Math.max(0,squares/n-(lum/n)**2));
  if(spread<7)return;
  return {detail,smooth,box:b,cx:(b.x+b.w/2)/p.width,cy:(b.y+b.h/2)/p.height,spread,color:color.map(c=>c/n)};
}

export function symbolSimilarity(a:SymbolMark,b:SymbolMark) {
  if (Math.max(...a.color.map((v,i)=>Math.abs(v-b.color[i])))>56 ||
      Math.min(a.spread,b.spread)<Math.max(a.spread,b.spread)*.4) return 0;
  const score=correlation(a.detail,b.detail);
  // Dünne Konturen bei abweichender Auflösung zusätzlich mit geglätteten
  // Messwerten prüfen. Eindeutige oder ganz fremde Motive sind schon geklärt.
  return score>.58 && score<.9 ? Math.max(score,correlation(a.smooth,b.smooth)) : score;
}

function correlation(a:Float32Array,b:Float32Array) {
  // Verschiebungen um einen Messpunkt und leicht andere Innenabstände zulassen.
  // Korrelationen nur innerhalb des Kerns messen, ohne transparente Ecken.
  let best=0;
  for (const scale of [1,.88,1.14,.79,1.26]) {
    for(let dy=-1;dy<=1;dy++)for(let dx=-1;dx<=1;dx++) {
      let x=0,y=0,xx=0,xy=0,yy=0,n=0;
      for(let j=3;j<15;j++)for(let i=3;i<15;i++){
        const v=a[j*side+i];
        const px=(i-8.5)*scale+8.5+dx,py=(j-8.5)*scale+8.5+dy;
        const l=Math.floor(px),t=Math.floor(py),p=t*side+l,fx=px-l,fy=py-t;
        const u=scale===1?b[p]:(b[p]*(1-fx)+b[p+1]*fx)*(1-fy)+
          (b[p+side]*(1-fx)+b[p+side+1]*fx)*fy;
        n++;x+=v;y+=u;xx+=v*v;yy+=u*u;xy+=v*u;
      }
      const den=Math.sqrt(Math.max(0,(n*xx-x*x)*(n*yy-y*y)));
      if(den>n*n*36)best=Math.max(best,(n*xy-x*y)/den);
    }
    if(best>.975 || (scale===1 && best<.48))break;
  }
  return best;
}

function outerShell(p:Pixels,mark:Box,round=false) {
  const cx=mark.x+mark.w/2,cy=mark.y+mark.h/2, s=size(mark);
  const max=Math.min(2.6*s,72,cx-4,cy-4,p.width-cx-4,p.height-cy-4);
  const sample=(x:number,y:number)=>{
    const k=4*(Math.floor(y)*p.width+Math.floor(x));
    return .25*(p.data[k]+2*p.data[k+1]+p.data[k+2]);
  };
  let best=round?3:10,radius=0;
  for(let r=Math.ceil((round?1.1:.74)*s);r<=max;r++) {
    const edges:number[]=[];
    for (const sign of [-1,1])for(const vertical of [true,false]){
      let diff=0;
      for(let j=-3;j<=3;j++){
        const angle=j*.17;
        const light=(d:number)=>{
          const a=round?(r+d)*Math.sin(angle):r*angle;
          const distance=sign*(r+d)*(round?Math.cos(angle):1);
          return vertical?sample(cx+distance,cy+a):sample(cx+a,cy+distance);
        };
        diff+=round ? (light(0)+light(1)-light(-3)-light(-2))/14 :
          (light(2)+light(3)-light(-2)-light(-3))/14;
      }
      edges.push(diff);
    }
    const strength=Math.max(Math.min(...edges),-Math.max(...edges));
    if(strength>best){best=strength;radius=r;}
  }
  if(radius) return bound({x:cx-radius,y:cy-radius,w:radius*2,h:radius*2},p);
}

export function findSymbols(p:Pixels,geometry:Box[],lines:(Box & {text:string})[]) {
  const {spots,crosses,pluses,compound}=components(p);
  const min=Math.min(22,Math.max(16,Math.min(p.width,p.height)*.018));
  const boxes:Box[]=[];
  const add=(b:Box)=>{
    if(Math.min(b.w,b.h)<min || size(b)>Math.min(300,Math.min(p.width,p.height)*.36) ||
      b.w<b.h*.68 || b.h<b.w*.68 || boxes.some(a=>iou(a,b)>.78))return;
    boxes.push(b);
  };
  geometry.forEach(add);
  detect(p,{...defaults,mode:"panels",threshold:5,min:Math.floor(min)}).forEach(add);
  spots.forEach(add);
  detect(p,{...defaults,threshold:9,min:16}).forEach(add);
  detect(p,{...defaults,mode:"panels",threshold:3,min:Math.floor(min)}).forEach(add);
  const insideText=(b:Box)=>lines.some(l=>l.text.replace(/[^\p{L}\d]/gu,"").length>1 && !/^([0o])\1{2,}$/i.test(l.text) &&
    ((l.x<b.x+b.w/2 && l.x+l.w>b.x+b.w/2 && l.y<b.y+b.h/2 && l.y+l.h>b.y+b.h/2 && b.h<l.h*1.65) || (
    l.x+l.w*.5>b.x && l.x+l.w*.5<b.x+b.w && l.y+l.h*.5>b.y && l.y+l.h*.5<b.y+b.h)));
  // Kleine, sehr helle Zeichen in einer schwach abgegrenzten Taste:
  // auf vier Radien nach einem gemeinsamen, stabilen Farbsprung suchen.
  for(const b of spots) if(size(b)<min*1.8 && b.w/b.h>.77 && b.w/b.h<1.3){
    const shell=outerShell(p,b);
    if(shell) add(shell);
  }
  // Ein Plus sitzt oft als kleines Zeichen in einer schwach konturierten
  // runden Schaltfläche. Die vier Bögen müssen dieselbe Kante zeigen.
  for(const plus of pluses){
    const shell=outerShell(p,plus,true);
    if(shell)add(shell);
  }
  const closes:Box[]=[];
  // OCR liefert oft nur das X und nicht die tatsächliche Tastenfläche.
  for (const l of lines) if (/^[xX×✕]$/.test(l.text) && l.x>p.width*.55 && l.y<p.height*.42) {
    const box=boxes.filter(a=>mid(a,l)<size(a)*.16 && size(a)>=size(l)*1.2 && size(a)<=size(l)*5.5 && !insideText(a))
      .sort((a,b)=>Math.abs(size(a)/size(l)-2.5)-Math.abs(size(b)/size(l)-2.5))[0];
    if (box) closes.push(box);
  }
  for(const cross of crosses){
    const shell=boxes.filter(a=>size(a)>=size(cross)*1.22 && size(a)<=size(cross)*5.5 &&
      mid(a,cross)<size(a)*.15 && !insideText(a))
      .sort((a,b)=>Math.abs(size(a)/size(cross)-2.2)-Math.abs(size(b)/size(cross)-2.2))[0];
    const surround=shell ?? outerShell(p,cross);
    if(!surround && (cross.x<p.width*.6 || size(cross)<min*.6))continue;
    const m=size(cross)*1.55;
    const b=surround ?? bound({x:cross.x+(cross.w-m)/2,y:cross.y+(cross.h-m)/2,w:m,h:m},p);
    if(!insideText(b) && !closes.some(a=>iou(a,b)>.25))closes.push(b);
  }
  closes.sort((a,b)=>(b.x/p.width-b.y/p.height)-(a.x/p.width-a.y/p.height));
  const marks:SymbolMark[]=[];
  for(const b of compound){
    if(insideText(b) || marks.some(m=>iou(b,m.box)>.55))continue;
    const group=describe(p,b);
    if(group)marks.push({...group,motif:b.motif});
  }
  // Grosse Hüllen zuerst prüfen, damit Unterformen keine zweite Taste bilden.
  const quality=(a:Box)=>size(a)*(a.y===0 || a.x===0 ? .55 : 1);
  for(const b of boxes.sort((a,b)=>quality(b)-quality(a))) {
    if (compound.some(a=>mid(a,b)<a.w*.35) || insideText(b) || closes.some(a=>mid(a,b)<size(a)*.5))continue;
    const mark=describe(p,b);
    if(mark && mark.spread>=8)marks.push(mark);
    if(marks.length>=160) break;
  }
  return {marks,closes:closes.slice(0,1)};
}
