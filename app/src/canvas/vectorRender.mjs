// Gemeinsame Zeichenlogik für den lokalen Editor und den PNG-Renderer.
// Playwright serialisiert die Funktion, daher setzt sie keine externen Bindungen voraus.
export function renderVector({width,height,layers},canvas){
  const surface=canvas??document.createElement("canvas");
  if(surface.width!==width)surface.width=width;
  if(surface.height!==height)surface.height=height;
  const output=surface.getContext("2d");
  output.clearRect(0,0,width,height);
  let ctx=output;
  function shape(v) {
    const [x,y,w,h]=v.box??[0,0,width,height];
    const path=new Path2D();
    switch(v.type){
      case "path": if(!v.d)throw Error("Pfaddaten fehlen");return new Path2D(v.d);
      case "rect":path.roundRect(x,y,w,h,v.radius??0);break;
      case "ellipse":path.ellipse(x+w/2,y+h/2,w/2,h/2,0,0,2*Math.PI);break;
      case "line":path.moveTo(x,y);path.lineTo(x+w,y+h);break;
      case "star": case "polygon":{
        const star=v.type==="star",n=(v.sides??5)*(star?2:1);
        if(!Number.isInteger(n)||n<3||n>512)throw Error("Ungültige Eckenzahl");
        for(let i=0;i<n;i++){
          const angle=2*Math.PI*i/n-Math.PI/2,r=star&&i%2?v.inner??.48:1;
          path.lineTo(x+w/2*(1+r*Math.cos(angle)),y+h/2*(1+r*Math.sin(angle)));
        }
        path.closePath();break;
      }
      default:throw Error("Unbekannte Form "+v.type);
    }
    return path;
  }
  function brush(v){
    if(typeof v==="string")return v;
    const g=v.type==="radial"?ctx.createRadialGradient(...v.points):ctx.createLinearGradient(...v.points);
    v.stops.forEach(([t,c])=>g.addColorStop(t,c));return g;
  }

  function rotate(v){
    if(!v.angle)return;
    const [x,y,w,h]=v.box??[0,0,width,height];
    ctx.translate(x+w/2,y+h/2);
    ctx.rotate(v.angle*Math.PI/180);
    ctx.translate(-x-w/2,-y-h/2);
  }
  const masks=new Set();
  for(const layer of layers){
    if(layer.clipSource==null)continue;
    const mask=layers[layer.clipSource];
    if(!Number.isInteger(layer.clipSource)||!mask||mask.clipSource!=null)
      throw Error("Ungültige oder verschachtelte Vektormaske");
    masks.add(layer.clipSource);
  }
  let buffer;
  for(const [i,b] of layers.entries()){
    if(masks.has(i))continue;
    const path=shape(b);
    const op=({union:"source-over",subtract:"destination-out",intersect:"destination-in",exclude:"xor"})[b.blend]??b.blend??"source-over";
    // Eine Form mit Füllung UND Kontur genau einmal verrechnen. Sonst
    // schneidet die Kontur bei "intersect" die gefüllte Fläche wieder weg.
    const grouped=["union","subtract","intersect","exclude"].includes(b.blend);
    if(grouped){
      if(!buffer){
        buffer=document.createElement("canvas");
        buffer.width=width;buffer.height=height;
      }
      ctx=buffer.getContext("2d");
      ctx.clearRect(0,0,width,height);
    }else ctx=output;
    ctx.save();
    try{
      const clip=b.clipSource==null?b.clip:layers[b.clipSource];
      if(clip){
        rotate(clip);
        ctx.clip(shape(clip),clip.rule??"nonzero");
        ctx.resetTransform();
      }
      rotate(b);
      ctx.globalAlpha=b.opacity??1;
      if(!grouped){
        ctx.globalCompositeOperation=op;
        if(ctx.globalCompositeOperation!==op)throw Error("Ungültiger Mischmodus");
      }
      if(b.shadow){
        ctx.shadowColor=b.shadow.color;ctx.shadowBlur=b.shadow.blur??0;
        ctx.shadowOffsetX=b.shadow.x??0;ctx.shadowOffsetY=b.shadow.y??0;
      }
      if(b.blur)ctx.filter="blur("+Number(b.blur)+"px)";
      if(b.fill!==null && b.type!=="line"){ctx.fillStyle=brush(b.fill??"#ffffff");ctx.fill(path,b.rule??"nonzero");}
      if(b.stroke){
        ctx.lineWidth=b.stroke.width;ctx.lineCap=b.stroke.cap??"round";ctx.lineJoin=b.stroke.join??"round";
        if(b.stroke.dash)ctx.setLineDash(b.stroke.dash);
        ctx.strokeStyle=brush(b.stroke.color);ctx.stroke(path);
      }
    }finally{ctx.restore();}
    if(grouped){
      output.save();
      output.globalCompositeOperation=op;
      output.drawImage(buffer,0,0);
      output.restore();
    }
  }
  if(canvas)return;
  const pixels=output.getImageData(0,0,width,height).data;
  if(!pixels.some((v,i)=>i%4===3&&v>0))throw Error("Leere Grafik. Formen und Masken prüfen.");
  return surface.toDataURL().split(",")[1];
}
